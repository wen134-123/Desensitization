#!/usr/bin/env python3
"""在打包机上领取发版任务：替换候选模型 -> 打包安装包 -> 上传清单。

用法（Mac）：
  export BIDREACT_TRAINING_URL='https://你的域名'
  export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .venv-build/bin/python tools/release_worker.py --platform macos

用法（Windows，PowerShell）：
  $env:BIDREACT_TRAINING_URL='https://你的域名'
  $env:BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
  .\\.venv-build\\Scripts\\python.exe tools\\release_worker.py --platform windows

训练与打包可以分机：本机找不到 model_output 时，会从服务端下载模型产物。
每个平台只领取自己平台的任务，同一版本号两平台各出一份安装包。
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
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


def report_progress(base_url: str, token: str, release_no: str, progress: float, note: str) -> None:
    """上报发版进度百分比（保留一位小数）；上报失败不影响发版主流程。"""
    try:
        request_json(
            f"{base_url}/api/v1/training/releases/{release_no}/progress",
            token,
            method="POST",
            payload={"progress": max(0.0, min(100.0, round(float(progress), 1))), "note": note[:200]},
        )
    except Exception as exc:
        print(f"[{release_no}] 进度上报失败：{exc}", flush=True)


class ReleaseProgress:
    """发版进度：只升不降；下载/上传按字节推进，打包等阻塞阶段用小步心跳持续爬升。"""

    def __init__(self, base_url: str, token: str, release_no: str) -> None:
        self._base_url = base_url
        self._token = token
        self._release_no = release_no
        self._lock = threading.Lock()
        self._value = 0.0
        self._note = ""
        self._ceiling = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def report(self, value: float, note: str | None = None) -> None:
        with self._lock:
            if value < self._value:
                return
            self._value = value
            if note:
                self._note = note
            snapshot = (self._value, self._note)
        report_progress(self._base_url, self._token, self._release_no, snapshot[0], snapshot[1])

    def begin(self, ceiling: float, step: float = 0.2, interval: float = 2.0) -> None:
        """启动心跳线程：每 interval 秒推进 step，直到 ceiling（可由 raise_ceiling 抬高）。"""
        with self._lock:
            self._ceiling = max(self._ceiling, ceiling)
        if self._thread is not None:
            return

        def loop() -> None:
            while not self._stop.wait(interval):
                with self._lock:
                    if self._value + step > self._ceiling:
                        continue
                    self._value = round(self._value + step, 1)
                    snapshot = (self._value, self._note)
                report_progress(self._base_url, self._token, self._release_no, snapshot[0], snapshot[1])

        self._stop = threading.Event()
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def raise_ceiling(self, ceiling: float) -> None:
        with self._lock:
            self._ceiling = max(self._ceiling, ceiling)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


# PyInstaller 关键阶段 -> 进度百分比，用于发版进度条
BUILD_MARKERS = (
    ("Initializing module dependency graph", 12.0, "分析依赖"),
    ("Analyzing", 20.0, "分析模块"),
    ("Building PYZ", 42.0, "编译字节码"),
    ("Building PKG", 55.0, "打包资源"),
    ("Building EXE", 66.0, "生成可执行文件"),
    ("Building COLLECT", 76.0, "汇总依赖"),
    ("Copying bootloader", 84.0, "写入启动器"),
)


def download_artifact(base_url: str, token: str, job_no: str, meter: ReleaseProgress | None = None) -> Path:
    ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
    zip_path = ARTIFACT_ROOT / f"{job_no}.zip"
    request = urllib.request.Request(
        f"{base_url}/api/v1/training/jobs/{job_no}/artifact",
        headers={"X-BidRedact-Training-Token": token},
    )
    with urllib.request.urlopen(request, timeout=300) as response, zip_path.open("wb") as stream:
        total = int(response.headers.get("Content-Length") or 0)
        written = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            stream.write(chunk)
            written += len(chunk)
            if meter and total:
                meter.report(5.0 + 3.0 * written / total,
                             f"下载候选模型（{written * 100 // total}%）")
    target = ARTIFACT_ROOT / job_no
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(target)
    missing = [name for name in MODEL_FILES if not (target / name).is_file()]
    if missing:
        raise RuntimeError(f"模型产物缺少文件：{', '.join(missing)}")
    return target


def resolve_model_source(base_url: str, token: str, release: dict,
                         meter: ReleaseProgress | None = None) -> Path:
    """优先使用训练机回传的模型产物，其次使用本机 model_output 路径。"""
    job_no = str(release.get("job_no") or "")
    try:
        return download_artifact(base_url, token, job_no, meter)
    except Exception as exc:
        local = Path(str(release.get("model_output") or "")).expanduser()
        if str(local) and local.is_dir() and all((local / name).is_file() for name in MODEL_FILES):
            return local
        raise RuntimeError(f"无法获取候选模型：{exc}") from exc


def bump_version(version: str, platform: str) -> tuple[str, str]:
    """把版本号写进源码后再打包，打包结束由 restore_version 还原。

    macOS 版本号在 bidredact.spec 的 Info.plist 里；Windows 的 exe 版本号
    由 Inno Setup /DMyAppVersion 注入，无需改 spec。
    """
    webapp = ROOT / "webapp.py"
    webapp_original = webapp.read_text(encoding="utf-8")
    webapp.write_text(
        re.sub(r'APP_VERSION\s*=\s*"[^"]+"', f'APP_VERSION = "{version}"', webapp_original, count=1),
        encoding="utf-8",
    )
    spec_original = ""
    if platform == "macos":
        spec = ROOT / "bidredact.spec"
        spec_original = spec.read_text(encoding="utf-8")
        spec_text = re.sub(r'"CFBundleShortVersionString":\s*"[^"]+"',
                           f'"CFBundleShortVersionString": "{version}"', spec_original)
        spec_text = re.sub(r'"CFBundleVersion":\s*"[^"]+"',
                           f'"CFBundleVersion": "{version}"', spec_text)
        spec.write_text(spec_text, encoding="utf-8")
    return webapp_original, spec_original


def restore_version(webapp_original: str, spec_original: str) -> None:
    (ROOT / "webapp.py").write_text(webapp_original, encoding="utf-8")
    if spec_original:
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


def _run_pyinstaller(spec_name: str, meter: ReleaseProgress | None, label: str) -> None:
    """跑 PyInstaller 并解析关键阶段输出，驱动发版进度条。"""
    if os.name == "nt":
        python = ROOT / ".venv-build" / "Scripts" / "python.exe"
        command = [str(python if python.is_file() else sys.executable), "-m", "PyInstaller",
                   "--noconfirm", "--clean", spec_name]
    else:
        pyinstaller = ROOT / ".venv-build" / "bin" / "pyinstaller"
        command = [str(pyinstaller), "--noconfirm", "--clean", spec_name]
    env = dict(os.environ)
    if os.name != "nt":
        env.setdefault("PYINSTALLER_CONFIG_DIR", "/private/tmp/pyinstaller-cache")
    process = subprocess.Popen(
        command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
    )
    stage = {"value": 10.0}
    for line in process.stdout or []:
        print(line, end="", flush=True)
        for marker, percent, note in BUILD_MARKERS:
            if marker in line and percent > stage["value"]:
                stage["value"] = percent
                if meter:
                    meter.report(percent, f"{label}（{note}）")
                    # 每个阶段结束后给心跳留一点余量，避免两个阶段之间长时间不动
                    meter.raise_ceiling(min(87.0, percent + 6.0))
                break
    if process.wait() != 0:
        raise RuntimeError(f"PyInstaller 打包失败（{spec_name}）")


def build_macos_package(version: str, meter: ReleaseProgress | None = None) -> Path:
    """打包 .app 并生成 DMG。"""
    _run_pyinstaller("bidredact.spec", meter, "打包中")
    app_path = ROOT / "dist" / "BidRedact.app"
    if not app_path.is_dir():
        raise RuntimeError("打包未生成 dist/BidRedact.app")
    if meter:
        meter.report(88.0, "生成 DMG 安装包…")
        meter.raise_ceiling(93.0)
    dmg_path = ROOT / "dist" / f"BidRedact-{version}.dmg"
    dmg_path.unlink(missing_ok=True)
    subprocess.run([
        "hdiutil", "create", "-volname", "遂新脱敏",
        "-srcfolder", str(app_path), "-ov", "-format", "UDZO", str(dmg_path),
    ], check=True)
    return dmg_path


def find_iscc() -> Path | None:
    """定位 Inno Setup 编译器：优先 PATH，其次默认安装目录。"""
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found:
        return Path(found)
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    ]
    return next((path for path in candidates if path.is_file()), None)


def build_windows_package(version: str, meter: ReleaseProgress | None = None) -> Path:
    """打包 exe 目录并用 Inno Setup 生成 Setup 安装包。"""
    _run_pyinstaller("bidredact-windows.spec", meter, "打包中")
    exe_path = ROOT / "dist" / "BidRedact" / "BidRedact.exe"
    if not exe_path.is_file():
        raise RuntimeError("打包未生成 dist/BidRedact/BidRedact.exe")
    iscc = find_iscc()
    if iscc is None:
        raise RuntimeError("未找到 ISCC.exe，请先安装 Inno Setup 6")
    if meter:
        meter.report(88.0, "生成 Setup 安装包…")
        meter.raise_ceiling(93.0)
    command = [str(iscc), f"/DMyAppVersion={version}"]
    language_file = iscc.parent / "Languages" / "ChineseSimplified.isl"
    if language_file.is_file():
        command.append(f"/DChineseLang={language_file}")
    command.append(str(ROOT / "windows" / "BidRedact.iss"))
    subprocess.run(command, cwd=ROOT, check=True)
    installer = ROOT / "dist" / f"BidRedact-Setup-{version}.exe"
    if not installer.is_file():
        raise RuntimeError(f"安装包未生成：{installer}")
    return installer


def build_package(version: str, platform: str, meter: ReleaseProgress | None = None) -> Path:
    if platform == "windows":
        return build_windows_package(version, meter)
    return build_macos_package(version, meter)


def upload_release(base_url: str, token: str, release: dict, package: Path, platform: str,
                   meter: ReleaseProgress | None = None) -> None:
    """以流式 multipart 上传安装包，并按已发送字节上报 96%~99.5% 的真实进度。"""
    parsed = urllib.parse.urlsplit(base_url)
    path = f"{parsed.path.rstrip('/')}/api/v1/training/releases/{release['release_no']}/publish"
    boundary = uuid.uuid4().hex
    fields = {
        "version": release["version"],
        "platform": platform,
        "notes": release.get("notes") or "识别模型更新",
        "sha256": release["sha256"],
        "size": str(package.stat().st_size),
    }
    preamble = b""
    for name, value in fields.items():
        preamble += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                     f"{value}\r\n").encode("utf-8")
    preamble += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                 f"filename=\"{package.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                 ).encode("utf-8")
    epilogue = f"\r\n--{boundary}--\r\n".encode("utf-8")
    total = len(preamble) + package.stat().st_size + len(epilogue)
    connection_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    connection = connection_cls(parsed.hostname, parsed.port, timeout=1800)
    try:
        connection.putrequest("POST", path)
        connection.putheader("X-BidRedact-Training-Token", token)
        connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        connection.putheader("Content-Length", str(total))
        connection.endheaders()
        connection.send(preamble)
        sent = len(preamble)
        with package.open("rb") as stream:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                connection.send(chunk)
                sent += len(chunk)
                if meter:
                    meter.report(96.0 + 3.5 * sent / total,
                                 f"上传安装包（{sent * 100 // total}%）")
        connection.send(epilogue)
        response = connection.getresponse()
        body = response.read().decode("utf-8", "replace")
        if response.status >= 400:
            raise RuntimeError(f"上传失败：HTTP {response.status} {body[:1000]}")
        print(body, flush=True)
    finally:
        connection.close()


def fail_release(base_url: str, token: str, release_no: str, note: str) -> None:
    try:
        request_json(f"{base_url}/api/v1/training/releases/{release_no}/fail", token,
                     method="POST", payload={"note": note[-2000:]})
    except Exception as exc:
        print(f"[{release_no}] 上报失败状态出错：{exc}", flush=True)


def run_release_gate(model_dir: Path, release_no: str) -> str:
    """发版前零容忍门禁：规则层 30 类 + NER 三类 + 回归固定集。

    与训练 worker 的区别：训练期允许回归固定集各 1 条 FP/FN，发版期不允许。
    需要临时放宽时设 BIDREACT_GATE_PIPELINE=warn；这是审计事件，报告里会留
    enforced=false，且终端必须打印告警，不允许静默放行。
    """
    soft = os.environ.get("BIDREACT_GATE_PIPELINE", "").strip().lower() == "warn"
    command = [
        sys.executable, str(ROOT / "tools" / "release_gate.py"),
        "--model", str(model_dir),
        "--output", str(model_dir / "gate_report.json"),
        "--markdown", str(model_dir / "GATE.md"),
        "--max-regression-fp", "0",
        "--max-regression-fn", "0",
        "--max-pipeline-fp", "0",
        "--max-pipeline-fn", "0",
        "--max-pipeline-type-confusions", "0",
    ]
    if soft:
        print(f"[{release_no}] 审计：全链路串类硬门禁临时关闭"
              f"（BIDREACT_GATE_PIPELINE=warn），报告记录 enforced=false", flush=True)
    else:
        command.append("--enforce-pipeline")
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=3600)
    summary = (done.stdout or "").strip().splitlines()
    summary = summary[-1] if summary else ""
    if done.returncode != 0:
        detail = (done.stderr or "")[-1500:] or summary
        raise RuntimeError(f"发版门禁未通过：{detail}")
    return summary


def run_release(base_url: str, token: str, release: dict) -> None:
    release_no = str(release["release_no"])
    version = str(release["version"])
    platform = str(release.get("platform") or default_platform())
    backup_dir = BACKUP_ROOT / f"ner-backup-{release_no}"
    webapp_original = spec_original = ""
    model_installed = False
    meter = ReleaseProgress(base_url, token, release_no)
    try:
        print(f"[{release_no}] 获取候选模型并打包 {version}（{platform}）", flush=True)
        meter.report(5.0, "下载候选模型…")
        source = resolve_model_source(base_url, token, release, meter)
        meter.report(8.5, "安装候选模型…")
        install_model(source, backup_dir)
        model_installed = True
        meter.report(9.0, "运行发版门禁（规则层 30 类 + NER 三类）…")
        gate_summary = run_release_gate(ROOT / "models" / "ner", release_no)
        print(f"[{release_no}] 门禁通过：{gate_summary}", flush=True)
        meter.report(10.0, "更新版本号，准备打包…")
        webapp_original, spec_original = bump_version(version, platform)
        meter.begin(22.0, step=0.2, interval=2.0)
        package = build_package(version, platform, meter)
        meter.report(94.0, "计算安装包校验值…")
        release["sha256"] = hashlib.sha256(package.read_bytes()).hexdigest()
        print(f"[{release_no}] 上传 {package.name} ({package.stat().st_size} bytes)", flush=True)
        meter.report(96.0, f"上传安装包 {package.name}…")
        meter.raise_ceiling(99.5)
        upload_release(base_url, token, release, package, platform, meter)
        # 发布成功后服务端会把进度置为 100%，这里不再补报以免 409 噪声
        restore_version(webapp_original, spec_original)
        print(f"[{release_no}] 发版完成：{version}（{platform}）", flush=True)
    except Exception as exc:
        if webapp_original:
            restore_version(webapp_original, spec_original)
        if model_installed and backup_dir.is_dir():
            target = ROOT / "models" / "ner"
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(backup_dir, target)
        fail_release(base_url, token, release_no, str(exc))
        print(f"[{release_no}] 发版失败：{exc}", flush=True)
    finally:
        meter.stop()
        prune_backups()
        job_no = str(release.get("job_no") or "")
        shutil.rmtree(ARTIFACT_ROOT / job_no, ignore_errors=True)
        # 清理下载的候选模型压缩包，避免发版机残留训练数据
        if job_no:
            (ARTIFACT_ROOT / f"{job_no}.zip").unlink(missing_ok=True)


def run_upload_prebuilt(base_url: str, token: str, release: dict, package: Path) -> bool:
    """安装包已在别处构建好（例如 GitHub Actions）时：跳过下载/门禁/打包，直接上传。"""
    release_no = str(release["release_no"])
    platform = str(release.get("platform") or default_platform())
    meter = ReleaseProgress(base_url, token, release_no)
    try:
        if not package.is_file():
            raise RuntimeError(f"安装包不存在：{package}")
        print(f"[{release_no}] 使用已有构建产物 {package.name}", flush=True)
        meter.report(10.0, "使用已有构建产物…")
        release["sha256"] = hashlib.sha256(package.read_bytes()).hexdigest()
        meter.report(96.0, f"上传安装包 {package.name}…")
        meter.raise_ceiling(99.5)
        upload_release(base_url, token, release, package, platform, meter)
        print(f"[{release_no}] 发版完成：{release['version']}（{platform}）", flush=True)
        return True
    except Exception as exc:
        fail_release(base_url, token, release_no, str(exc))
        print(f"[{release_no}] 发版失败：{exc}", flush=True)
        return False
    finally:
        meter.stop()


def default_platform() -> str:
    if sys.platform == "darwin":
        return "macos"
    if os.name == "nt":
        return "windows"
    return "macos"


def main() -> None:
    parser = argparse.ArgumentParser(description="领取并执行后台发版任务")
    parser.add_argument("--base-url", default=os.environ.get("BIDREACT_TRAINING_URL", ""))
    parser.add_argument("--token", default=os.environ.get("BIDREACT_TRAINING_TOKEN", ""))
    parser.add_argument("--platform", choices=("macos", "windows"), default=default_platform())
    parser.add_argument("--package", default="",
                        help="直接上传已构建好的安装包（跳过门禁与打包），供 CI 使用")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()

    base_url = args.base_url.strip().rstrip("/")
    token = args.token.strip()
    if not base_url:
        raise SystemExit("请设置 BIDREACT_TRAINING_URL（例如 https://你的域名）")
    if not token:
        raise SystemExit("请设置 BIDREACT_TRAINING_TOKEN（服务端 .env 里的 TRAINING_WORKER_TOKEN）")
    platform = args.platform
    print(f"发版机平台：{platform}，只领取该平台的发版任务", flush=True)

    while True:
        try:
            result = request_json(
                f"{base_url}/api/v1/training/releases/next?platform={platform}", token,
            )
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
        if args.package:
            if not run_upload_prebuilt(base_url, token, release, Path(args.package)):
                raise SystemExit(1)
        else:
            run_release(base_url, token, release)
        if args.once:
            return

if __name__ == "__main__":
    main()
