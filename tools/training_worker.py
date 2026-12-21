#!/usr/bin/env python3
"""在训练机上领取后台训练任务并执行，形成审核 -> 训练 -> 门禁闭环。

用法：
  export BIDREACT_TRAINING_URL='https://你的域名'
  export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .venv-build/bin/python tools/training_worker.py

训练完成后会：
  1. 只使用本任务快照训练，避免历史样本重复累加；
  2. 自动运行发布门禁，结果回传后台；
  3. 上传候选模型压缩包，发版机可从服务端下载。
"""
from __future__ import annotations

import argparse
import codecs
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOB_FEEDBACK_ROOT = ROOT / "datasets" / "ner" / "raw_feedback" / "imported" / "jobs"
MODEL_FILES = ("model.onnx", "tokenizer.json", "labels.json", "model_meta.json")
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


def request_json(url: str, token: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = None
    headers = {"X-BidRedact-Training-Token": token, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def report(base_url: str, token: str, job_no: str, **fields) -> None:
    payload = {
        "status": fields.get("status", "completed"),
        "note": str(fields.get("note") or "")[-2000:],
        "model_output": str(fields.get("model_output") or "")[:500],
        "metrics": str(fields.get("metrics") or "")[:2000],
        "sample_count": fields.get("sample_count"),
        "gate_status": fields.get("gate_status", "skipped"),
        "gate_report": str(fields.get("gate_report") or "")[:2000],
    }
    request_json(f"{base_url}/api/v1/training/jobs/{job_no}/status", token, method="POST", payload=payload)


def report_progress(base_url: str, token: str, job_no: str, progress: float, note: str) -> None:
    """上报训练进度百分比（保留一位小数）；上报失败不影响训练主流程。"""
    try:
        request_json(
            f"{base_url}/api/v1/training/jobs/{job_no}/progress",
            token,
            method="POST",
            payload={"progress": max(0.0, min(100.0, round(float(progress), 1))), "note": note[:200]},
        )
    except Exception as exc:
        print(f"[{job_no}] 进度上报失败：{exc}", flush=True)


# 真实进度停滞超过该秒数，才用心跳兜底爬升，避免心跳抢跑把真实进度（和提示文案）顶掉
PROGRESS_STALL_SECONDS = 25.0


class ProgressMeter:
    """统一维护训练进度。

    设计原则：真实进度（来自训练批次日志）始终优先，只有当真实进度停滞
    超过 PROGRESS_STALL_SECONDS（例如 epoch 边界、ONNX 导出、门禁、上传
    等批次日志停顿的阶段）时，心跳才小幅兜底爬升。这样既不会长时间停在同
    一个百分比，也不会出现心跳抢跑到 86% 后把真实进度和提示文案全部冻住
    的假死现象。
    """

    def __init__(self, base_url: str, token: str, job_no: str) -> None:
        self._base_url = base_url
        self._token = token
        self._job_no = job_no
        self._lock = threading.Lock()
        # 真实进度：来自训练/门禁/上传的实际 report，单调不减
        self._real_value = 0.0
        self._real_note = ""
        self._real_ts = 0.0
        # 心跳兜底值：仅在真实进度停滞时累积
        self._pulse_value = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _displayed(self) -> tuple[float, str]:
        return max(self._real_value, self._pulse_value), self._real_note

    def report(self, value: float, note: str | None = None) -> None:
        with self._lock:
            # 真实进度单调不减；提示文案永远取最新（即便数值相同），避免停在旧文案
            if value >= self._real_value:
                self._real_value = value
            if note:
                self._real_note = note
            self._real_ts = time.monotonic()
            snapshot = self._displayed()
        report_progress(self._base_url, self._token, self._job_no, snapshot[0], snapshot[1])

    def _pulse_loop(self, ceiling: float, step: float, interval: float) -> None:
        while not self._stop.wait(interval):
            with self._lock:
                # 真实进度仍在推进则不抢跑
                if time.monotonic() - self._real_ts < PROGRESS_STALL_SECONDS:
                    continue
                target = min(ceiling, max(self._pulse_value, self._real_value) + step)
                if target <= self._pulse_value:
                    continue
                self._pulse_value = round(target, 1)
                snapshot = self._displayed()
            report_progress(self._base_url, self._token, self._job_no, snapshot[0], snapshot[1])

    def pulse(self, ceiling: float, step: float = 0.1, interval: float = 2.0):
        """返回上下文管理器：在其生命周期内每 interval 秒把进度推进 step，上限 ceiling。"""

        class _Pulse:
            def __enter__(inner_self):
                meter._start_pulse(ceiling, step, interval)
                return inner_self

            def __exit__(inner_self, *exc_info):
                meter._stop_pulse()
                return False

        meter = self
        return _Pulse()

    def _start_pulse(self, ceiling: float, step: float, interval: float) -> None:
        self._stop_pulse()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._pulse_loop, args=(ceiling, step, interval), daemon=True)
        self._thread.start()

    def _stop_pulse(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
EPOCH_RE = re.compile(r"Epoch\s+(\d+)\s*/\s*(\d+)")
RATIO_RE = re.compile(r"(?<![\d:.])(\d{1,7})\s*/\s*(\d{1,7})(?![\d:.])")
# 训练循环只占 1%~85%，导出/门禁/上传各留一段可见区间，避免长时间停在 99%
TRAIN_PROGRESS_SPAN = 84.0


def run_training_streaming(command: list[str], meter: ProgressMeter, epochs: int) -> tuple[int, str]:
    """流式读取训练输出，把 hanlp 的批次进度换算成 1%~85% 的连续百分比上报。"""
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
        env=env,
    )
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    log_lines: list[str] = []
    pending = ""
    state = {"epoch": 1, "epoch_total": max(1, epochs)}

    def handle(text: str, record: bool) -> None:
        clean = ANSI_RE.sub("", text).strip()
        if not clean:
            return
        if record:
            log_lines.append(clean)
            if len(log_lines) > 4000:
                del log_lines[:2000]
        matched = EPOCH_RE.search(clean)
        if matched:
            state["epoch"] = max(1, int(matched.group(1)))
            state["epoch_total"] = max(state["epoch"], int(matched.group(2)))
            return
        matched = RATIO_RE.search(clean)
        if not matched:
            return
        current, total = int(matched.group(1)), int(matched.group(2))
        if total <= 0 or current > total:
            return
        epoch = state["epoch"]
        epoch_total = state["epoch_total"]
        fraction = (epoch - 1 + current / total) / epoch_total
        value = 1.0 + TRAIN_PROGRESS_SPAN * fraction
        meter.report(value, f"训练中（Epoch {epoch}/{epoch_total}，{current}/{total}）")

    while True:
        raw = os.read(process.stdout.fileno(), 4096) if process.stdout else b""
        if not raw:
            break
        pending += decoder.decode(raw)
        parts = re.split(r"[\r\n]+", pending)
        pending = parts.pop()
        for line in parts:
            handle(line, True)
        if pending:
            handle(pending, False)
    pending += decoder.decode(b"", final=True)
    if pending:
        handle(pending, True)
    return process.wait(), "\n".join(log_lines)


def prune_job_dirs(keep: int = 20) -> None:
    """只保留最近的任务快照，避免无限堆积。"""
    if not JOB_FEEDBACK_ROOT.exists():
        return
    dirs = sorted((path for path in JOB_FEEDBACK_ROOT.iterdir() if path.is_dir()),
                  key=lambda path: path.stat().st_mtime, reverse=True)
    for path in dirs[keep:]:
        shutil.rmtree(path, ignore_errors=True)


def run_gate(candidate: Path, app_version: str) -> tuple[str, str]:
    """对候选模型跑发布门禁，返回 (passed/failed, 摘要)。
    训练 worker 默认放行回归固定集各 1 条 FP/FN——训练是迭代过程，小退化可接受；
    正式发版（release_worker）会用零容忍阈值再跑一次门禁。"""
    report_path = candidate / "gate_report.json"
    # 全链路串类硬门禁：规则层 30 类 + NER 三类都由 regression_pipeline.jsonl 覆盖。
    # 需要临时放宽时设 BIDREACT_GATE_PIPELINE=warn，属于审计事件，必须留下日志。
    soft = os.environ.get("BIDREACT_GATE_PIPELINE", "").strip().lower() == "warn"
    command = [
        str(sys.executable), str(ROOT / "tools" / "release_gate.py"),
        "--model", str(candidate),
        "--app-version", app_version or "unknown",
        "--output", str(report_path),
        "--markdown", str(candidate / "GATE.md"),
        "--max-regression-fp", "1",
        "--max-regression-fn", "1",
        "--max-pipeline-fp", "0",
        "--max-pipeline-fn", "0",
        "--max-pipeline-type-confusions", "0",
    ]
    if soft:
        print("[gate] 审计：全链路串类硬门禁临时关闭（BIDREACT_GATE_PIPELINE=warn）", flush=True)
    else:
        command.append("--enforce-pipeline")
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=3600)
    output = (completed.stdout or "").strip().splitlines()
    summary = output[-1] if output else ""
    if completed.returncode == 0:
        return "passed", summary
    detail = (completed.stderr or "")[-1500:] or summary
    return "failed", detail


def upload_artifact(base_url: str, token: str, job_no: str, candidate: Path) -> str:
    zip_path = candidate / f"{job_no}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in MODEL_FILES:
            archive.write(candidate / name, name)
    command = [
        "curl", "-fSs", "-X", "POST",
        f"{base_url}/api/v1/training/jobs/{job_no}/artifact",
        "-H", f"X-BidRedact-Training-Token: {token}",
        "-F", f"file=@{zip_path}",
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-1000:] or "上传模型产物失败")
    return completed.stdout.strip()


def cleanup_training_data(candidate: Path, job_no: str) -> None:
    """训练完成后清理训练数据：样本快照、数据集导出、训练中间态全部删除，只保留可发版的模型文件。"""
    for name in ("dataset", "hanlp"):
        shutil.rmtree(candidate / name, ignore_errors=True)
    (candidate / f"{job_no}.zip").unlink(missing_ok=True)


def current_app_version() -> str:
    """读取源码里的 APP_VERSION，用于写入 model_meta.json。"""
    env_version = os.environ.get("BIDREACT_APP_VERSION", "").strip()
    if env_version:
        return env_version
    text = (ROOT / "webapp.py").read_text(encoding="utf-8")
    match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else ""


def find_reference_model(exclude_job_no: str) -> Path | None:
    """找本机最新完整的候选模型目录（有 model.onnx，排除当前 job）。"""
    candidates = []
    for d in ROOT.glob("models/ner-candidate-*"):
        if not d.is_dir():
            continue
        if d.name == f"ner-candidate-{exclude_job_no}":
            continue
        if not (d / "model.onnx").exists():
            continue
        candidates.append((d.stat().st_mtime, d))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def preflight_check(job_no: str) -> dict:
    """训练前预检：用基线模型跑回归集 + holdout 关键三类。
    返回 {status: ok/warn/block, note: str, baseline: dict}。
    - block: 不值得跑（基线自己回归集 FP≥3，说明回归集陈旧或模型基线崩了）
    - warn: 可继续但基线已接近门槛，训练大概率过不了
    - ok: 一切正常
    找不到基线模型时自动降级为 warn，不阻塞训练。"""
    ref = find_reference_model(job_no)
    if ref is None:
        return {"status": "warn", "note": "预检跳过：本机无参考模型"}
    try:
        from release_gate import evaluate_cases, evaluate_ner
    except Exception as exc:
        return {"status": "warn", "note": f"预检跳过：无法加载 release_gate ({exc})"}

    cases_path = ROOT / "datasets" / "ner" / "regression_cases.jsonl"
    holdout_path = ROOT / "datasets" / "ner" / "holdout.jsonl"
    cases = evaluate_cases(ref, cases_path, max_fp=99, max_fn=99)
    ner = evaluate_ner(ref, holdout_path)
    metrics = ner.get("metrics", {})
    person_f1 = metrics.get("PERSON", {}).get("f1", 0)
    company_f1 = metrics.get("COMPANY", {}).get("f1", 0)
    address_f1 = metrics.get("ADDRESS", {}).get("f1", 0)

    fp = len(cases["false_positives"])
    fn = len(cases["false_negatives"])
    note = (f"预检基线 {ref.name}：回归 FP={fp} FN={fn}；"
            f"holdout P={person_f1:.3f} C={company_f1:.3f} A={address_f1:.3f}")

    if fp >= 3:
        return {"status": "block", "note": f"{note} — 回归集基线 FP≥3，不值得跑",
                "baseline": cases}
    if company_f1 < 0.90 or person_f1 < 0.85:
        return {"status": "warn", "note": f"{note} — 基线接近门槛，训练可能过不了门禁",
                "baseline": cases}
    return {"status": "ok", "note": note, "baseline": cases}


def run_job(base_url: str, token: str, job: dict, samples: list[dict], epochs: int) -> None:
    job_no = str(job["job_no"])
    app_version = current_app_version()
    job_dir = JOB_FEEDBACK_ROOT / job_no
    job_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = job_dir / "feedback.jsonl"
    with dataset_path.open("w", encoding="utf-8") as stream:
        for sample in samples:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")
    meter = ProgressMeter(base_url, token, job_no)
    meter.report(0.5, f"准备训练数据（{len(samples)} 条样本）")

    # 训练前预检（30 秒内），预检是警告式的，不阻塞——只有 block 级才跳过训练
    preflight = preflight_check(job_no)
    print(f"[{job_no}] 预检 [{preflight['status']}] {preflight['note']}", flush=True)
    if preflight["status"] == "block":
        meter.report(0.6, f"预检拦截：{preflight['note']}")
        report(base_url, token, job_no,
               status="failed",
               note=f"预检拦截：{preflight['note']}",
               gate_status="skipped")
        meter.report(100.0, "已拦截，无需训练")
        shutil.rmtree(job_dir, ignore_errors=True)
        return
    if preflight["status"] == "warn":
        meter.report(0.6, f"预检警告：{preflight['note']}")

    candidate = ROOT / "models" / f"ner-candidate-{job_no}"
    command = [
        str(ROOT / ".venv-build" / "bin" / "python"),
        str(ROOT / "tools" / "train_ner_from_feedback.py"),
        "--epochs", str(epochs),
        "--output", str(candidate),
        "--feedback-dir", str(job_dir),
        "--model-version", f"v-{job_no}",
        "--app-version", app_version,
    ]
    print(f"[{job_no}] 开始训练：{len(samples)} 条样本，输出 {candidate}", flush=True)
    meter.report(1.0, "开始训练，正在加载模型…")
    # 训练尾部会导出 ONNX，批次日志停止但进程仍在跑，用心跳保证进度继续爬升
    with meter.pulse(86.0, step=0.1, interval=2.0):
        returncode, log = run_training_streaming(command, meter, epochs)
    print(log, flush=True)
    if returncode != 0:
        shutil.rmtree(job_dir, ignore_errors=True)
        report(base_url, token, job_no, status="failed", note=log[-2000:],
               model_output=str(candidate), gate_status="skipped")
        return

    trained = len(samples)
    for line in log.splitlines():
        if line.startswith("samples="):
            try:
                trained = int(line.split("=", 1)[1].split()[0])
            except (IndexError, ValueError):
                pass
    missing = [name for name in MODEL_FILES if not (candidate / name).is_file()]
    if missing:
        shutil.rmtree(job_dir, ignore_errors=True)
        report(base_url, token, job_no, status="failed",
               note=f"候选模型缺少文件：{', '.join(missing)}",
               model_output=str(candidate), gate_status="skipped")
        return

    meter.report(88.0, "候选模型已导出，执行发布门禁…")
    with meter.pulse(95.0, step=0.2, interval=2.0):
        gate_status, gate_summary = run_gate(candidate, app_version)
    print(f"[{job_no}] 发布门禁：{gate_status} {gate_summary[:200]}", flush=True)
    meter.report(96.0, f"发布门禁：{gate_status}")

    artifact_note = ""
    artifact_ok = False
    try:
        meter.report(97.0, "上传模型产物…")
        with meter.pulse(99.4, step=0.1, interval=2.0):
            artifact_note = upload_artifact(base_url, token, job_no, candidate)
        artifact_ok = True
    except Exception as exc:  # 上传失败不阻断训练结果，发版时会回退到本地路径
        artifact_note = f"模型产物上传失败：{exc}"

    shutil.rmtree(job_dir, ignore_errors=True)
    if artifact_ok:
        cleanup_training_data(candidate, job_no)
    meter.report(99.9, "训练完成，回传结果…")
    report(
        base_url, token, job_no,
        status="completed" if gate_status == "passed" else "failed",
        note=(f"训练完成，样本 {trained} 条；门禁 {gate_status}"
              + (f"；{artifact_note}" if artifact_note else "")),
        model_output=str(candidate),
        metrics=gate_summary,
        sample_count=trained,
        gate_status=gate_status,
        gate_report=gate_summary,
    )
    prune_job_dirs()
    print(f"[{job_no}] 结束：门禁 {gate_status}，产物 {candidate}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="领取并执行后台训练任务")
    parser.add_argument("--base-url", default=os.environ.get("BIDREACT_TRAINING_URL", ""))
    parser.add_argument("--token", default=os.environ.get("BIDREACT_TRAINING_TOKEN", ""))
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--once", action="store_true", help="只领取一个任务后退出")
    parser.add_argument("--interval", type=int, default=30, help="轮询间隔秒数")
    args = parser.parse_args()

    base_url = args.base_url.strip().rstrip("/")
    token = args.token.strip()
    if not base_url:
        raise SystemExit("请设置 BIDREACT_TRAINING_URL（例如 https://你的域名）")
    if not token:
        raise SystemExit("请设置 BIDREACT_TRAINING_TOKEN（服务端 .env 里的 TRAINING_WORKER_TOKEN）")

    while True:
        try:
            result = request_json(f"{base_url}/api/v1/training/jobs/next", token)
        except urllib.error.HTTPError as exc:
            detail = exc.read(300).decode("utf-8", "replace")
            print(f"领取任务失败：HTTP {exc.code} {detail}", flush=True)
            if exc.code not in RETRYABLE_STATUS or args.once:
                if exc.code not in RETRYABLE_STATUS:
                    raise SystemExit(1) from exc
                return
            time.sleep(args.interval)
            continue
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"连接训练服务失败：{exc}", flush=True)
            if args.once:
                raise SystemExit(1) from exc
            time.sleep(args.interval)
            continue

        job = result.get("job")
        if not job:
            if args.once:
                print("当前没有待训练任务。", flush=True)
                return
            time.sleep(args.interval)
            continue

        samples = result.get("samples") or []
        if not samples:
            try:
                report(base_url, token, str(job["job_no"]), status="failed",
                       note="任务没有可训练样本（样本池为空或样本已被删除，且无有效的仅短/完整上下文反馈）", gate_status="skipped")
            except Exception as exc:
                print(f"上报失败：{exc}", flush=True)
            if args.once:
                return
            continue

        try:
            run_job(base_url, token, job, samples, args.epochs)
        except Exception as exc:
            print(f"[{job.get('job_no')}] 任务异常：{exc}", flush=True)
            try:
                report(base_url, token, str(job["job_no"]), status="failed",
                       note=f"训练进程异常：{exc}", gate_status="skipped")
            except Exception as report_error:
                print(f"上报失败：{report_error}", flush=True)
        if args.once:
            return


if __name__ == "__main__":
    main()
