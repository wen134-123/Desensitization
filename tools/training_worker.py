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
import json
import os
import re
import shutil
import subprocess
import sys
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


def prune_job_dirs(keep: int = 20) -> None:
    """只保留最近的任务快照，避免无限堆积。"""
    if not JOB_FEEDBACK_ROOT.exists():
        return
    dirs = sorted((path for path in JOB_FEEDBACK_ROOT.iterdir() if path.is_dir()),
                  key=lambda path: path.stat().st_mtime, reverse=True)
    for path in dirs[keep:]:
        shutil.rmtree(path, ignore_errors=True)


def run_gate(candidate: Path, app_version: str) -> tuple[str, str]:
    """对候选模型跑发布门禁，返回 (passed/failed, 摘要)。"""
    report_path = candidate / "gate_report.json"
    command = [
        str(sys.executable), str(ROOT / "tools" / "release_gate.py"),
        "--model", str(candidate),
        "--app-version", app_version or "unknown",
        "--output", str(report_path),
        "--markdown", str(candidate / "GATE.md"),
    ]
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


def current_app_version() -> str:
    """读取源码里的 APP_VERSION，用于写入 model_meta.json。"""
    env_version = os.environ.get("BIDREACT_APP_VERSION", "").strip()
    if env_version:
        return env_version
    text = (ROOT / "webapp.py").read_text(encoding="utf-8")
    match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else ""


def run_job(base_url: str, token: str, job: dict, samples: list[dict], epochs: int) -> None:
    job_no = str(job["job_no"])
    app_version = current_app_version()
    job_dir = JOB_FEEDBACK_ROOT / job_no
    job_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = job_dir / "feedback.jsonl"
    with dataset_path.open("w", encoding="utf-8") as stream:
        for sample in samples:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")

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
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    log = (completed.stdout or "") + (completed.stderr or "")
    print(log, flush=True)
    if completed.returncode != 0:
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

    gate_status, gate_summary = run_gate(candidate, app_version)
    print(f"[{job_no}] 发布门禁：{gate_status} {gate_summary[:200]}", flush=True)

    artifact_note = ""
    try:
        artifact_note = upload_artifact(base_url, token, job_no, candidate)
    except Exception as exc:  # 上传失败不阻断训练结果，发版时会回退到本地路径
        artifact_note = f"模型产物上传失败：{exc}"

    shutil.rmtree(job_dir, ignore_errors=True)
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
                       note="任务没有可训练样本（可能全部为仅哈希模式）", gate_status="skipped")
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
