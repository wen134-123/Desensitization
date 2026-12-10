#!/usr/bin/env python3
"""在打包机上领取发版任务：替换候选模型 -> 打包 App/DMG -> 上传清单。

用法：
  export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .venv-build/bin/python tools/release_worker.py --once
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def request_json(url: str, token: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = None
    headers = {"X-BidRedact-Training-Token": token, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def bump_version(version: str) -> None:
    webapp = ROOT / "webapp.py"
    text = webapp.read_text(encoding="utf-8")
    webapp.write_text(
        re.sub(r'APP_VERSION\s*=\s*"[^"]+"', f'APP_VERSION = "{version}"', text, count=1),
        encoding="utf-8",
    )
    spec = ROOT / "bidredact.spec"
    spec_text = spec.read_text(encoding="utf-8")
    spec_text = re.sub(r'"CFBundleShortVersionString":\s*"[^"]+"',
                       f'"CFBundleShortVersionString": "{version}"', spec_text)
    spec_text = re.sub(r'"CFBundleVersion":\s*"[^"]+"',
                       f'"CFBundleVersion": "{version}"', spec_text)
    spec.write_text(spec_text, encoding="utf-8")


def install_model(model_output: str, backup_dir: Path) -> None:
    source = Path(model_output).expanduser()
    if not source.is_absolute():
        source = ROOT / source
    if not source.is_dir():
        raise RuntimeError(f"候选模型目录不存在：{source}")
    target = ROOT / "models" / "ner"
    if target.exists():
        shutil.copytree(target, backup_dir)
    target.mkdir(parents=True, exist_ok=True)
    for name in ("model.onnx", "tokenizer.json", "labels.json", "model_meta.json"):
        candidate = source / name
        if not candidate.is_file():
            raise RuntimeError(f"候选模型缺少文件：{candidate}")
        shutil.copy2(candidate, target / name)


def build_app(version: str) -> Path:
    python = ROOT / ".venv-build" / "bin" / "python"
    pyinstaller = ROOT / ".venv-build" / "bin" / "pyinstaller"
    env = dict(os.environ)
    env.setdefault("PYINSTALLER_CONFIG_DIR", "/private/tmp/pyinstaller-cache")
    subprocess.run(
        [str(pyinstaller), "--noconfirm", "--clean", "bidredact.spec"],
        cwd=ROOT, env=env, check=True,
    )
    app_path = ROOT / "dist" / "BidRedact.app"
    if not app_path.is_dir():
        raise RuntimeError("打包未生成 dist/BidRedact.app")
    dmg_path = ROOT / "dist" / f"BidRedact-{version}.dmg"
    dmg_path.unlink(missing_ok=True)
    subprocess.run([
        "hdiutil", "create", "-volname", "遂新脱敏",
        "-srcfolder", str(app_path), "-ov", "-format", "UDZO", str(dmg_path),
    ], check=True)
    return dmg_path


def upload_release(base_url: str, token: str, release: dict, package: Path) -> None:
    version = str(release["version"])
    command = [
        "curl", "-fSs", "-X", "POST",
        f"{base_url}/api/v1/training/releases/{release['release_no']}/publish",
        "-H", f"X-BidRedact-Training-Token: {token}",
        "-F", f"file=@{package}",
        "-F", f"version={version}",
        "-F", f"notes={release.get('notes') or '识别模型更新'}",
        "-F", f"sha256={release['sha256']}",
        "-F", f"size={package.stat().st_size}",
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-2000:] or "上传失败")
    print(result.stdout, flush=True)


def fail(base_url: str, token: str, release_no: str, note: str) -> None:
    request_json(
        f"{base_url}/api/v1/training/releases/{release_no}/fail",
        token,
        method="POST",
        payload={"note": note[-2000:]},
    )


def run_release(base_url: str, token: str, release: dict) -> None:
    release_no = str(release["release_no"])
    version = str(release["version"])
    backup_dir = ROOT / "models" / f"ner-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    webapp_original = (ROOT / "webapp.py").read_text(encoding="utf-8")
    spec_original = (ROOT / "bidredact.spec").read_text(encoding="utf-8")
    model_installed = False
    try:
        print(f"[{release_no}] 替换候选模型并打包 {version}", flush=True)
        install_model(str(release.get("model_output") or ""), backup_dir)
        model_installed = True
        bump_version(version)
        package = build_app(version)
        import hashlib
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        release["sha256"] = digest
        print(f"[{release_no}] 上传 {package.name} ({package.stat().st_size} bytes)", flush=True)
        upload_release(base_url, token, release, package)
        print(f"[{release_no}] 发版完成：{version}", flush=True)
    except Exception as exc:
        (ROOT / "webapp.py").write_text(webapp_original, encoding="utf-8")
        (ROOT / "bidredact.spec").write_text(spec_original, encoding="utf-8")
        if model_installed and backup_dir.is_dir():
            target = ROOT / "models" / "ner"
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(backup_dir, target)
        fail(base_url, token, release_no, str(exc))
        print(f"[{release_no}] 发版失败：{exc}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="领取并执行后台发版任务")
    parser.add_argument("--base-url", default=os.environ.get("BIDREACT_TRAINING_URL", "https://39.107.254.246"))
    parser.add_argument("--token", default=os.environ.get("BIDREACT_TRAINING_TOKEN", ""))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    token = args.token.strip()
    if not token:
        raise SystemExit("请设置 BIDREACT_TRAINING_TOKEN（服务端 .env 里的 TRAINING_WORKER_TOKEN）")

    while True:
        try:
            result = request_json(f"{base_url}/api/v1/training/releases/next", token)
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"领取发版任务失败：HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"连接发版服务失败：{exc}", flush=True)
            if args.once:
                raise SystemExit(1) from exc
            time.sleep(args.interval)
            continue

        release = result.get("job")
        if not release:
            if args.once:
                print("当前没有待发版任务。", flush=True)
                return
            time.sleep(args.interval)
            continue
        run_release(base_url, token, release)
        if args.once:
            return


if __name__ == "__main__":
    main()
