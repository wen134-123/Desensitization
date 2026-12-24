#!/usr/bin/env python3
"""候选模型浏览器预览 worker。

后台训练完成后点「浏览器预览」会创建一个预览任务；本脚本领取任务后：
  1. 从服务端下载该训练任务的候选模型产物
  2. 以候选模型目录启动一个独立的本地客户端（默认 8767 端口）
  3. 自动打开浏览器，供你在真实页面上验证识别效果
可以反复点击预览，每次都会用最新的候选模型重启预览实例。

用法：
  export BIDREACT_TRAINING_URL='https://你的域名'
  export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .venv-build/bin/python tools/preview_worker.py
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import release_worker as rw  # noqa: E402  复用下载/请求逻辑

PREVIEW_PORT = int(os.environ.get("BIDREACT_PREVIEW_PORT", "8767"))
PREVIEW_LOG = ROOT / "models" / "_artifacts" / "preview.log"
PREVIEW_PID = ROOT / "models" / "_artifacts" / "preview.pid"


def _stop_previous() -> None:
    """结束上一次预览进程，保证「以最新一次为准」。"""
    if not PREVIEW_PID.is_file():
        return
    try:
        pid = int(PREVIEW_PID.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        PREVIEW_PID.unlink(missing_ok=True)
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                           capture_output=True, check=False)
        else:
            os.kill(pid, 15)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    PREVIEW_PID.unlink(missing_ok=True)
    time.sleep(1.0)


def _wait_ready(url: str, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as response:
                if response.status == 200:
                    return True
        except Exception:
            time.sleep(0.4)
    return False


def _start_preview(model_dir: Path) -> subprocess.Popen:
    PREVIEW_LOG.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["BIDREACT_NER_MODEL_DIR"] = str(model_dir)
    env["REDACT_DEV"] = "1"
    env.pop("REDACT_NER_BACKEND", None)
    command = [sys.executable, str(ROOT / "webapp.py"), "--port", str(PREVIEW_PORT)]
    log = PREVIEW_LOG.open("ab")
    kwargs = {"cwd": ROOT, "env": env, "stdout": log, "stderr": subprocess.STDOUT}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kwargs["start_new_session"] = True
    process = subprocess.Popen(command, **kwargs)
    PREVIEW_PID.write_text(str(process.pid), encoding="utf-8")
    return process


def handle_preview(base_url: str, token: str, task: dict) -> None:
    task_no = str(task["task_no"])
    job_no = str(task["job_no"])
    try:
        rw.request_json(f"{base_url}/api/v1/training/previews/{task_no}/status", token,
                        method="POST", payload={"status": "running", "note": "下载候选模型…"})
        model_dir = rw.download_artifact(base_url, token, job_no)
        _stop_previous()
        print(f"[{task_no}] 启动预览客户端，模型目录 {model_dir}", flush=True)
        process = _start_preview(model_dir)
        url = f"http://127.0.0.1:{PREVIEW_PORT}"
        if not _wait_ready(url):
            process.terminate()
            raise RuntimeError(f"预览客户端启动失败，请查看日志 {PREVIEW_LOG}")
        rw.request_json(f"{base_url}/api/v1/training/previews/{task_no}/status", token, method="POST",
                        payload={"status": "completed", "port": PREVIEW_PORT, "note": f"预览就绪 {url}"})
        print(f"[{task_no}] 预览就绪：{url}", flush=True)
        try:
            webbrowser.open(url)
        except Exception:
            pass
    except Exception as exc:
        print(f"[{task_no}] 预览失败：{exc}", flush=True)
        try:
            rw.request_json(f"{base_url}/api/v1/training/previews/{task_no}/status", token,
                            method="POST", payload={"status": "failed", "note": str(exc)[:800]})
        except Exception as report_exc:
            print(f"[{task_no}] 上报失败状态出错：{report_exc}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="领取并执行候选模型浏览器预览任务")
    parser.add_argument("--base-url", default=os.environ.get("BIDREACT_TRAINING_URL", ""))
    parser.add_argument("--token", default=os.environ.get("BIDREACT_TRAINING_TOKEN", ""))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=5)
    args = parser.parse_args()

    base_url = args.base_url.strip().rstrip("/")
    token = args.token.strip()
    if not base_url:
        raise SystemExit("请设置 BIDREACT_TRAINING_URL（例如 https://你的域名）")
    if not token:
        raise SystemExit("请设置 BIDREACT_TRAINING_TOKEN（服务端 .env 里的 TRAINING_WORKER_TOKEN）")

    print(f"预览 worker 已启动：{base_url}，端口 {PREVIEW_PORT}", flush=True)
    while True:
        try:
            result = rw.request_json(f"{base_url}/api/v1/training/previews/next", token)
        except urllib.error.HTTPError as exc:
            print(f"领取预览任务失败：HTTP {exc.code} {exc.read()[:200]!r}", flush=True)
            if exc.code not in rw.RETRYABLE_STATUS:
                raise SystemExit(1) from exc
            time.sleep(args.interval)
            continue
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"连接预览服务失败：{exc}", flush=True)
            if args.once:
                raise SystemExit(1) from exc
            time.sleep(args.interval)
            continue

        task = result.get("task")
        if not task:
            if args.once:
                print("当前没有待预览任务。", flush=True)
                return
            time.sleep(args.interval)
            continue
        handle_preview(base_url, token, task)
        if args.once:
            return


if __name__ == "__main__":
    main()
