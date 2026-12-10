#!/usr/bin/env python3
"""在训练机上领取后台训练任务并执行，形成审核 -> 训练闭环。

用法：
  export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .venv-build/bin/python tools/training_worker.py --once

默认地址 https://39.107.254.246；本机测试可用 --base-url http://127.0.0.1:8000。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEEDBACK_DIR = ROOT / "datasets" / "ner" / "raw_feedback" / "imported" / "jobs"


def request_json(url: str, token: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = None
    headers = {"X-BidRedact-Training-Token": token, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def report(base_url: str, token: str, job_no: str, status: str, note: str,
           model_output: str = "", metrics: str = "") -> None:
    request_json(
        f"{base_url}/api/v1/training/jobs/{job_no}/status",
        token,
        method="POST",
        payload={
            "status": status,
            "note": note[-2000:],
            "model_output": model_output[:500],
            "metrics": metrics[:2000],
        },
    )


def run_job(base_url: str, token: str, job: dict, samples: list[dict], epochs: int) -> None:
    job_no = str(job["job_no"])
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    dataset_path = FEEDBACK_DIR / f"{job_no}.jsonl"
    with dataset_path.open("w", encoding="utf-8") as stream:
        for sample in samples:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")

    output_dir = ROOT / "models" / f"ner-candidate-{job_no}"
    command = [
        str(ROOT / ".venv-build" / "bin" / "python"),
        str(ROOT / "tools" / "train_ner_from_feedback.py"),
        "--epochs", str(epochs),
        "--output", str(output_dir),
    ]
    print(f"[{job_no}] 开始训练：{len(samples)} 条样本，输出 {output_dir}", flush=True)
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    log = (completed.stdout or "") + (completed.stderr or "")
    print(log, flush=True)
    if completed.returncode != 0:
        report(base_url, token, job_no, "failed", note=log[-2000:], model_output=str(output_dir))
        return
    metrics = ""
    for line in log.splitlines():
        if line.startswith(("samples=", "span_labels=", "candidate_model=")):
            metrics += line + "\n"
    report(
        base_url, token, job_no, "completed",
        note=f"训练完成，样本 {len(samples)} 条",
        model_output=str(output_dir),
        metrics=metrics,
    )
    print(f"[{job_no}] 训练完成，模型目录：{output_dir}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="领取并执行后台训练任务")
    parser.add_argument("--base-url", default=os.environ.get("BIDREACT_TRAINING_URL", "https://39.107.254.246"))
    parser.add_argument("--token", default=os.environ.get("BIDREACT_TRAINING_TOKEN", ""))
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--once", action="store_true", help="只领取一个任务后退出")
    parser.add_argument("--interval", type=int, default=30, help="轮询间隔秒数")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    token = args.token.strip()
    if not token:
        raise SystemExit("请设置 BIDREACT_TRAINING_TOKEN（服务端 .env 里的 TRAINING_WORKER_TOKEN）")

    while True:
        try:
            result = request_json(f"{base_url}/api/v1/training/jobs/next", token)
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"领取任务失败：HTTP {exc.code} {exc.read(300).decode('utf-8', 'replace')}") from exc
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
            report(base_url, token, str(job["job_no"]), "failed", "任务没有可训练样本")
            if args.once:
                return
            continue

        run_job(base_url, token, job, samples, args.epochs)
        if args.once:
            return


if __name__ == "__main__":
    main()
