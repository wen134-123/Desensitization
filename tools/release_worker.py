#!/usr/bin/env python3
"""在打包机上领取发版任务：替换候选模型 -> 打包 App/DMG -> 上传清单。

用法：
  export BIDREACT_TRAINING_URL='https://你的域名'
  export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .venv-build/bin/python tools/release_worker.py

训练与打包可以分机：本机找不到 model_output 时，会从服务端下载模型产物。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_ROOT = ROOT / "models" / "_artifacts"
BACKUP_ROOT = ROOT / "models"
KEEP_BACKUPS = 3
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


def download_artifact(base_url: str, token: str, job_no: str) -> Path:
    ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
    zip_path = ARTIFACT_ROOT / f"{job_no}.zip"
    request = urllib.request.Request(
        f"{base_url}/api/v1/training/jobs/{job_no}/artifact",
        headers={"X-BidRedact-Training-Token": token},
    )
    with urllib.request.urlopen(request, timeout=300) as response, zip_path.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    target = ARTIFACT_ROOT / job_no
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(target)
    missing = [name for name in MODEL_FILES if not (target / name).is_file()]
    if missing:
        raise RuntimeError(f"模型产物缺少文件：{', '.join(missing)}")
    return target


def resolve_model_source(base_url: str, token: str, release: dict) -> Path:
    """优先使用训练机回传的模型产物，其次使用本机 model_output 路径。"""
    job_no = str(release.get("job_no") or "")
    try:
        return download_artifact(base_url, token, job_no)
    except Exception as exc:
        local = Path(str(release.get("model_output") or "")).expanduser()
        if str(local) and local.is_dir() and all((local / name).is_file() for name in MODEL_FILES):
            return local
        raise RuntimeError(f"无法获取候选模型：{exc}") from exc


def bump_version(version: str) -> tuple[str, str]:
    webapp = ROOT / "webapp.py"
    spec = ROOT / "bidredact.spec"
    webapp_original = webapp.read_text(encoding="utf-8")
    spec_original = spec.read_text(encoding="utf-8")
    webapp.write_text(
        re.sub(r'APP_VERSION\s*=\s*"[^"]+"', f'APP_VERSION = "{version}"', webapp_original, count=1),
        encoding="utf-8",
    )
    spec_text = re.sub(r'"CFBundleShortVersionString":\s*"[^"]+"',
                       f'"CFBundleShortVersionString": "{version}"', spec_original)
    spec_text = re.sub(r'"CFBundleVersion":\s*"[^"]+"',
                       f'"CFBundleVersion": "{version}"', spec_text)
    spec.write_text(spec_text, encoding="utf-8")
    return webapp_original, spec_original


def restore_version(webapp_original: str, spec_original: str) -> None:
    (ROOT / "webapp.py").write_text(webapp_original, encoding="utf-8")
    (ROOT / "bidredact.spec").write_text(spec_original, encoding="utf-8")


def install_model(source: Path, backup_dir: Path) -> None:
    target = ROOT / "models" / "ner"
    if target.exists():
        shutil.copytree(target, backup_dir)
    target.mkdir(parents=True, exist_ok=True)
    for name in MODEL_FILES:
        candidate = source / name
        if not candidate.is_file():
            raise RuntimeError(f"候选模型缺少文件：{candidate}")
        shutil.copy2(candidate, target / name)


def prune_backups() -> None:
    backups = sorted(BACKUP_ROOT.glob("ner-backup-*"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in backups[KEEP_BACKUPS:]:
        shutil.rmtree(path, ignore_errors=True)


def build_app(version: str) -> Path:
    pyinstaller = ROOT / ".venv-build" / "bin" / "pyinstaller"
    env = dict(os.environ)
    env.setdefault("PYINSTALLER_CONFIG_DIR", "/private/tmp/pyinstaller-cache")
    subprocess.run([str(pyinstaller), "--noconfirm", "--clean", "bidredact.spec"],
                   cwd=ROOT, env=env, check=True)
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
    command = [
        "curl", "-fSs", "-X", "POST",
        f"{base_url}/api/v1/training/releases/{release['release_no']}/publish",
        "-H", f"X-BidRedact-Training-Token: {token}",
        "-F", f"file=@{package}",
        "-F", f"version={release['version']}",
        "-F", f"notes={release.get('notes') or '识别模型更新'}",
        "-F", f"sha256={release['sha256']}",
        "-F", f"size={package.stat().st_size}",
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-2000:] or "上传失败")
    print(result.stdout, flush=True)


def fail_release(base_url: str, token: str, release_no: str, note: str) -> None:
    try:
        request_json(f"{base_url}/api/v1/training/releases/{release_no}/fail", token,
                     method="POST", payload={"note": note[-2000:]})
    except Exception as exc:
        print(f"[{release_no}] 上报失败状态出错：{exc}", flush=True)


def run_release(base_url: str, token: str, release: dict) -> None:
    release_no = str(release["release_no"])
    version = str(release["version"])
    backup_dir = BACKUP_ROOT / f"ner-backup-{release_no}"
    webapp_original = spec_original = ""
    model_installed = False
    try:
        print(f"[{release_no}] 获取候选模型并打包 {version}", flush=True)
        source = resolve_model_source(base_url, token, release)
        install_model(source, backup_dir)
        model_installed = True
        webapp_original, spec_original = bump_version(version)
        package = build_app(version)
        release["sha256"] = hashlib.sha256(package.read_bytes()).hexdigest()
        print(f"[{release_no}] 上传 {package.name} ({package.stat().st_size} bytes)", flush=True)
        upload_release(base_url, token, release, package)
        # 发布成功后恢复源码版本号，避免工作区长期处于脏状态
        restore_version(webapp_original, spec_original)
        print(f"[{release_no}] 发版完成：{version}", flush=True)
    except Exception as exc:
        if webapp_original and spec_original:
            restore_version(webapp_original, spec_original)
        if model_installed and backup_dir.is_dir():
            target = ROOT / "models" / "ner"
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(backup_dir, target)
        fail_release(base_url, token, release_no, str(exc))
        print(f"[{release_no}] 发版失败：{exc}", flush=True)
    finally:
        prune_backups()
        shutil.rmtree(ARTIFACT_ROOT / str(release.get("job_no") or ""), ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="领取并执行后台发版任务")
    parser.add_argument("--base-url", default=os.environ.get("BIDREACT_TRAINING_URL", ""))
    parser.add_argument("--token", default=os.environ.get("BIDREACT_TRAINING_TOKEN", ""))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()

    base_url = args.base_url.strip().rstrip("/")
    token = args.token.strip()
    if not base_url:
        raise SystemExit("请设置 BIDREACT_TRAINING_URL（例如 https://你的域名）")
    if not token:
        raise SystemExit("请设置 BIDREACT_TRAINING_TOKEN（服务端 .env 里的 TRAINING_WORKER_TOKEN）")

    while True:
        try:
            result = request_json(f"{base_url}/api/v1/training/releases/next", token)
        except urllib.error.HTTPError as exc:
            print(f"领取发版任务失败：HTTP {exc.code}", flush=True)
            if exc.code not in RETRYABLE_STATUS:
                raise SystemExit(1) from exc
            time.sleep(args.interval)
            continue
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
