#!/usr/bin/env python3
"""训练产物快速预览：不打包，直接用训练出来的候选模型启动浏览器版客户端。

用法：
  .venv-build/bin/python tools/preview_model.py              # 最新候选模型，端口 8766
  .venv-build/bin/python tools/preview_model.py --job TR-20261215-320322
  .venv-build/bin/python tools/preview_model.py --port 8767 --no-browser

说明：
  - 通过 BIDREACT_NER_MODEL_DIR 临时指定模型目录，不改动 models/ner 下的正式模型；
  - 默认端口 8766，避免和日常在跑的 8765 冲突；
  - 独立进程启动，退出后不影响其它实例。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_FILES = ("model.onnx", "tokenizer.json", "labels.json", "model_meta.json")


def is_model_dir(path: Path) -> bool:
    return path.is_dir() and all((path / name).is_file() for name in MODEL_FILES)


def pick_model(job: str | None) -> Path:
    if job:
        name = job if job.startswith("ner-candidate-") else f"ner-candidate-{job}"
        target = ROOT / "models" / name
        if not is_model_dir(target):
            raise SystemExit(f"找不到可用模型目录：{target}")
        return target
    candidates = [d for d in ROOT.glob("models/ner-candidate-*") if is_model_dir(d)]
    if not candidates:
        raise SystemExit("models/ 下没有可用候选模型，请先完成一次训练")
    return max(candidates, key=lambda d: d.stat().st_mtime)


def main() -> None:
    parser = argparse.ArgumentParser(description="用训练产物启动浏览器版客户端做验证")
    parser.add_argument("--job", help="指定训练任务号，默认取最新的候选模型")
    parser.add_argument("--port", type=int, default=8766, help="监听端口，默认 8766")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    model_dir = pick_model(args.job)
    try:
        meta = json.loads((model_dir / "model_meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    print(f"模型目录：{model_dir}")
    print(f"模型版本：{meta.get('version') or '未知'}    训练样本：{meta.get('samples') or '未知'}")
    print(f"访问地址：http://127.0.0.1:{args.port}\n")

    env = dict(os.environ, BIDREACT_NER_MODEL_DIR=str(model_dir))
    command = [sys.executable, str(ROOT / "webapp.py"), "--port", str(args.port)]
    if args.no_browser:
        command.append("--no-browser")
    try:
        raise SystemExit(subprocess.call(command, env=env))
    except KeyboardInterrupt:
        raise SystemExit(0)


if __name__ == "__main__":
    main()
