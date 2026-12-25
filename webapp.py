# -*- coding: utf-8 -*-
"""
遂新脱敏 · 本地 Web 服务

设计约束：
  - 只监听 127.0.0.1，不对外网开放
  - 不调用任何外部接口，文档与映射只落在本机 workspace/jobs
  - 静态资源全部本地，不使用 CDN

启动：
    python webapp.py
    python webapp.py --port 8765 --no-browser
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
import zipfile
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import licensing
import ner_filters
import redactor

APP_VERSION = "1.0.64"
FROZEN = bool(getattr(sys, "frozen", False))
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
WEB_DIR = (BASE_DIR / "desktop-ui") if FROZEN else (BASE_DIR / "apps" / "desktop-ui")
JOBS_DIR = (licensing.user_data_dir() / "workspace" / "jobs") if FROZEN else (BASE_DIR / "workspace" / "jobs")
NER_FEEDBACK_DIR = (
    (licensing.user_data_dir() / "datasets" / "ner" / "raw_feedback") if FROZEN
    else (BASE_DIR / "datasets" / "ner" / "raw_feedback")
)
FEEDBACK_CONFIG_FILE = "feedback_config.json"
UPDATE_CONFIG_FILE = "update_config.json"
# 本地静态资源禁用缓存：改完前端后浏览器刷新即生效，避免命中旧 app.js/style.css
NO_STORE = {"Cache-Control": "no-store, must-revalidate"}
MAX_UPLOAD = 800 * 1024 * 1024
JOB_TTL = 24 * 3600
ALLOWED_DOCS = {".docx", ".txt", ".md", ".markdown"}
# .doc 需先转成 .docx 才能识别，还原时仍只接受 .docx / .txt / .md
ALLOWED_UPLOADS = ALLOWED_DOCS | {".doc"}
ALLOWED_MAPS = {".json", ".enc", ".maskmap"}

app = FastAPI(title="遂新脱敏", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

# 客户端 → 服务端的外连一律直连，不继承系统代理：
# 本机代理软件退出后，进程内残留的代理快照会让所有请求被拒绝（Errno 61），
# 导致检查更新、公告、反馈上报整条链路失效。
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------
def _cleanup_jobs() -> None:
    if not JOBS_DIR.exists():
        return
    now = time.time()
    for child in JOBS_DIR.iterdir():
        try:
            if child.is_dir() and now - child.stat().st_mtime > JOB_TTL:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


def _new_job() -> tuple[str, Path]:
    _cleanup_jobs()
    job_id = uuid.uuid4().hex
    path = JOBS_DIR / job_id
    path.mkdir(parents=True, exist_ok=True)
    return job_id, path


def _job_path(job_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id or ""):
        raise HTTPException(404, "任务不存在")
    path = JOBS_DIR / job_id
    if not path.is_dir():
        raise HTTPException(404, "任务不存在或已过期")
    return path


def _manifest_path(job_id: str) -> Path:
    return _job_path(job_id) / "job.json"


def _load_manifest(job_id: str) -> dict:
    path = _manifest_path(job_id)
    if not path.exists():
        raise HTTPException(404, "任务不存在或已过期")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_manifest(job_id: str, data: dict) -> None:
    data["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _manifest_path(job_id).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _require_license() -> None:
    """所有文档处理入口统一授权校验；源码开发模式自动放行"""
    status = licensing.get_status()
    if not status.valid:
        raise HTTPException(403, status.message or "软件未激活，请先输入激活码")


def _safe_name(name: str, default: str = "文档") -> str:
    name = Path(name or "").name
    name = re.sub(r"[^\w\u4e00-\u9fa5.-]+", "_", name).strip("._")
    return name[:120] or default


def _safe_stem(name: str) -> str:
    stem = Path(_safe_name(name)).stem
    stem = re.sub(r"[^\w\u4e00-\u9fa5.-]+", "_", stem).strip("._") or "文档"
    return stem[:80]


def _feedback_config() -> tuple[dict, Path | None]:
    """加载可选的复核片段反馈配置；用户目录配置优先于随包配置。"""
    paths = [
        licensing.user_data_dir() / FEEDBACK_CONFIG_FILE,
        BASE_DIR / FEEDBACK_CONFIG_FILE,
    ]
    for path in paths:
        if not path.is_file():
            continue
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(config, dict):
                return config, path
        except (OSError, ValueError):
            continue
    return {}, None


def _effective_feedback_config(config: dict) -> dict:
    auth_header = str(config.get("auth_header") or "X-BidRedact-Feedback-Token")
    token_env = str(config.get("auth_token_env") or "REDACT_FEEDBACK_TOKEN")
    token = str(config.get("auth_token") or os.environ.get(token_env) or "")
    return {
        "upload_url": str(config.get("upload_url") or os.environ.get("REDACT_FEEDBACK_URL") or "").strip(),
        "auth_header": auth_header,
        "auth_token": token,
        "timeout_seconds": max(3, min(30, int(config.get("timeout_seconds") or 12))),
        "max_records": max(10, min(5000, int(config.get("max_records") or 2000))),
        "max_payload_bytes": max(65536, min(4 * 1024 * 1024, int(config.get("max_payload_bytes") or 2 * 1024 * 1024))),
    }


def _update_config() -> tuple[dict, Path | None]:
    paths = [
        licensing.user_data_dir() / UPDATE_CONFIG_FILE,
        BASE_DIR / UPDATE_CONFIG_FILE,
    ]
    for path in paths:
        if not path.is_file():
            continue
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(config, dict):
                return config, path
        except (OSError, ValueError):
            continue
    return {}, None


def _version_tuple(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", str(value or ""))
    return tuple(int(number) for number in numbers) if numbers else (0,)


def _plain_http_hosts() -> set[str]:
    """放行内置授权服务器的 HTTP 地址；域名 HTTPS 就绪后无需改代码。"""
    hosts = {"127.0.0.1", "::1", "localhost"}
    server = licensing.bundled_server()
    host = (urlsplit(server).hostname or "").lower() if server else ""
    if host:
        hosts.add(host)
    return hosts


def _secure_endpoint(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == "https" or (parsed.hostname or "").lower() in _plain_http_hosts()


def _secure_feedback_endpoint(url: str) -> bool:
    """反馈含用户片段，除本机调试外必须走 HTTPS。"""
    parsed = urlsplit(url)
    return parsed.scheme == "https" or (parsed.hostname or "").lower() in {"127.0.0.1", "::1", "localhost"}


async def _save_upload(upload: UploadFile, dest: Path, allowed: set[str]) -> int:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"不支持的文件格式：{suffix or '未知'}")
    size = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with dest.open("wb") as fh:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, f"文件超过 {MAX_UPLOAD // 1024 // 1024}MB 限制")
                fh.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "文件为空")
    return size


SOFFICE_CANDIDATES = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
    "/usr/local/bin/soffice",
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
)
# Word 与 WPS 的 COM 接口一致，按顺序尝试
WORD_PROG_IDS = ("Word.Application", "KWps.Application")


def _file_head(path: Path, size: int = 8) -> bytes:
    try:
        with path.open("rb") as fh:
            return fh.read(size)
    except OSError:
        return b""


def _convert_with_textutil(src: Path, target: Path) -> None:
    proc = subprocess.run(
        ["textutil", "-convert", "docx", "-output", str(target), str(src)],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0 or not target.exists():
        raise RuntimeError((proc.stderr or "textutil 转换失败").strip())


def _convert_with_soffice(src: Path, target: Path) -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        soffice = next((p for p in SOFFICE_CANDIDATES if Path(p).is_file()), None)
    if not soffice:
        raise RuntimeError("未找到 LibreOffice")
    out_dir = target.parent
    proc = subprocess.run(
        [soffice, "--headless", "--norestore", "--convert-to", "docx",
         "--outdir", str(out_dir), str(src)],
        capture_output=True, text=True, timeout=180,
    )
    produced = out_dir / f"{src.stem}.docx"
    if proc.returncode != 0 or not produced.exists():
        raise RuntimeError((proc.stderr or proc.stdout or "LibreOffice 转换失败").strip())
    if produced != target:
        produced.replace(target)


def _convert_with_word(src: Path, target: Path) -> None:
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore

    pythoncom.CoInitialize()
    app = None
    try:
        last_error: Exception | None = None
        for prog_id in WORD_PROG_IDS:
            try:
                app = win32com.client.DispatchEx(prog_id)
                break
            except Exception as exc:  # 未安装该组件
                last_error = exc
        if app is None:
            raise RuntimeError(f"未找到 Word / WPS：{last_error}")
        app.Visible = False
        app.DisplayAlerts = 0
        doc = app.Documents.Open(str(src), ReadOnly=True, AddToRecentFiles=False)
        try:
            doc.SaveAs(str(target), FileFormat=12)  # wdFormatXMLDocument
        finally:
            doc.Close(False)
    finally:
        if app is not None:
            app.Quit()
        pythoncom.CoUninitialize()


def _convert_legacy_doc(src: Path) -> Path:
    """把 .doc 转成同目录 .docx，返回可被引擎直接识别的路径。

    兼容扩展名写成 .doc 但内容其实是 docx / RTF / HTML 的文件：
    内容本身是 docx 时直接改名复制，其余走系统转换器
    （macOS textutil / Windows Word·WPS / 全平台 LibreOffice）。
    """
    target = src.with_suffix(".docx")
    if target.exists():
        return target
    if _file_head(src)[:4] == b"PK\x03\x04":
        shutil.copyfile(src, target)
        return target
    if platform.system() == "Darwin":
        steps = [_convert_with_textutil, _convert_with_soffice]
    elif platform.system() == "Windows":
        steps = [_convert_with_word, _convert_with_soffice]
    else:
        steps = [_convert_with_soffice]
    errors: list[str] = []
    for step in steps:
        try:
            step(src, target)
            if target.exists():
                return target
        except Exception as exc:
            errors.append(str(exc))
    target.unlink(missing_ok=True)
    detail = "；".join(e for e in errors if e) or "未知原因"
    raise HTTPException(
        400,
        f"无法转换 .doc 文件，请在 Word / WPS 中另存为 .docx 后重试（{detail}）",
    )


def _file_info(job_id: str, kind: str, path: Path, display_name: str) -> dict:
    return {
        "kind": kind,
        "name": display_name,
        "size": path.stat().st_size if path.exists() else 0,
        "url": f"/api/download/{job_id}/{kind}",
    }


def _analysis_payload(job_id: str, manifest: dict, analysis: redactor.Analysis) -> dict:
    cats: dict[str, dict] = {}
    for finding in analysis.findings:
        cat = finding["category"]
        item = cats.setdefault(cat, {
            "key": cat,
            "cn": finding["category_cn"],
            "entities": 0,
            "occurrences": 0,
            "high_confidence": 0,
            "medium_confidence": 0,
        })
        item["entities"] += 1
        item["occurrences"] += finding["count"]
        if finding.get("confidence") == "high":
            item["high_confidence"] += finding["count"]
        else:
            item["medium_confidence"] += finding["count"]
    return {
        "job_id": job_id,
        "file": {
            "name": manifest["filename"],
            "size": manifest["size"],
            "kind": manifest["kind"],
        },
        "stats": analysis.stats,
        "occurrences": analysis.occurrences,
        "entities": len(analysis.findings),
        "findings": analysis.findings,
        "categories": sorted(cats.values(), key=lambda c: c["occurrences"], reverse=True),
        "smart": manifest.get("use_smart", False),
        "smart_available": redactor.smart_available(),
        "custom_words": manifest.get("custom_words", ""),
    }


# ---------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------
class RedactRequest(BaseModel):
    job_id: str
    mode: str = Field(default="placeholder")
    strategies: dict[str, str] = Field(default_factory=dict)
    excluded: list[str] = Field(default_factory=list)
    password: str = Field(default="", max_length=128)
    strength: str = Field(default="balanced")
    external_release: bool = Field(default=False)


class PreviewRequest(BaseModel):
    job_id: str
    mode: str = Field(default="placeholder")
    strategies: dict[str, str] = Field(default_factory=dict)
    excluded: list[str] = Field(default_factory=list)
    strength: str = Field(default="balanced")
    external_release: bool = Field(default=False)


class ActivateRequest(BaseModel):
    code: str = Field(min_length=8, max_length=64)
    server_url: str = Field(default="", max_length=200)


class ReanalyzeRequest(BaseModel):
    job_id: str
    use_smart: bool = True
    custom_words: str = Field(default="", max_length=100_000)


class NERFeedbackSpan(BaseModel):
    category: str
    entity: str
    decision: str = Field(default="accept")
    context: str = Field(default="", max_length=500)
    occurrence_id: str = Field(default="", max_length=200)


class NERFeedbackRequest(BaseModel):
    job_id: str = Field(min_length=32, max_length=32)
    domain: str = Field(default="bidding_finance")
    records: list[NERFeedbackSpan] = Field(default_factory=list)


class NERFeedbackUploadRequest(BaseModel):
    domain: str = Field(default="bidding_finance")
    records: list[NERFeedbackSpan] = Field(default_factory=list)
    consent: bool = False
    context_mode: str = Field(default="short")


def _validate_license_server(server_url: str) -> None:
    if not server_url:
        return
    parsed = urlsplit(server_url)
    host = (parsed.hostname or "").lower()
    local_hosts = {"127.0.0.1", "::1", "localhost"}
    if parsed.scheme not in {"http", "https"}:
        raise HTTPException(400, "授权服务器地址必须以 http:// 或 https:// 开头")
    if parsed.scheme != "https" and host not in local_hosts:
        bundled = licensing.bundled_server()
        if not bundled or server_url.rstrip("/") != bundled.rstrip("/"):
            raise HTTPException(400, "外部授权服务器必须使用 HTTPS")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HTTPException(400, "授权服务器地址不能包含凭据、查询参数或片段")


# ---------------------------------------------------------------------
# 页面与健康检查
# ---------------------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html", headers=NO_STORE)


@app.get("/style.css")
async def style_asset():
    return FileResponse(WEB_DIR / "style.css", media_type="text/css; charset=utf-8",
                        headers=NO_STORE)


@app.get("/app.js")
async def script_asset():
    return FileResponse(WEB_DIR / "app.js", media_type="text/javascript; charset=utf-8",
                        headers=NO_STORE)


@app.get("/logo.png")
async def logo_asset():
    return FileResponse(WEB_DIR / "logo.png", media_type="image/png")


@app.get("/favicon.ico")
async def favicon_asset():
    return FileResponse(WEB_DIR / "favicon.ico", media_type="image/x-icon")


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "version": APP_VERSION,
        "smart": redactor.smart_available(),
        "ner": redactor.ner_info(),
        "max_mb": MAX_UPLOAD // 1024 // 1024,
        "local_only": True,
        "license": licensing.get_status().to_dict(),
    }


@app.get("/api/license/status")
async def license_status():
    return licensing.get_status().to_dict()


@app.post("/api/license/sync")
async def license_sync():
    refreshed = await run_in_threadpool(licensing.sync_now, APP_VERSION)
    return (refreshed or licensing.get_status()).to_dict()


@app.post("/api/license/activate")
async def license_activate(req: ActivateRequest):
    _validate_license_server(req.server_url)
    ok, message = await run_in_threadpool(
        licensing.activate, req.code, req.server_url, app_version=APP_VERSION)
    if not ok:
        raise HTTPException(400, message)
    status = licensing.get_status()
    if not status.valid:
        raise HTTPException(400, status.message or "激活后校验失败")
    result = status.to_dict()
    result["activation_message"] = message
    return result


@app.on_event("startup")
def _license_startup():
    _cleanup_jobs()
    def _cleanup_loop() -> None:
        while True:
            time.sleep(3600)
            _cleanup_jobs()

    threading.Thread(target=_cleanup_loop, daemon=True).start()
    threading.Thread(
        target=licensing.heartbeat_if_due,
        kwargs={"app_version": APP_VERSION},
        daemon=True,
    ).start()


@app.middleware("http")
async def _security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; img-src 'self' data:; connect-src 'self'"
    )
    return response


# ---------------------------------------------------------------------
# 分析：识别 + 供人工复核
# ---------------------------------------------------------------------
@app.post("/api/analyze")
async def analyze(
    file: UploadFile = File(...),
    use_smart: bool = Form(True),
    custom_words: str = Form(""),
):
    _require_license()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_UPLOADS:
        raise HTTPException(400, "当前支持 .doc / .docx / .txt / .md 文件")
    job_id, job_dir = _new_job()
    display_name = _safe_name(file.filename, f"文档{suffix}")
    src = job_dir / display_name
    size = await _save_upload(file, src, ALLOWED_UPLOADS)
    try:
        if suffix == ".doc":
            # .doc 先转成 .docx，后续识别 / 预览 / 导出 / 还原全部按 docx 处理
            src = await run_in_threadpool(_convert_legacy_doc, src)
        analysis = await run_in_threadpool(
            redactor.analyze_document,
            src,
            custom_words=custom_words,
            use_smart=use_smart,
        )
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(400, f"识别失败：{exc}") from exc

    manifest = {
        "id": job_id,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "filename": display_name,
        "kind": suffix.lstrip("."),
        "size": size,
        "use_smart": bool(use_smart and redactor.smart_available()),
        "custom_words": custom_words,
        "source": src.name,
        "outputs": {},
    }
    _save_manifest(job_id, manifest)
    return _analysis_payload(job_id, manifest, analysis)


@app.post("/api/reanalyze")
async def reanalyze(req: ReanalyzeRequest):
    _require_license()
    manifest = _load_manifest(req.job_id)
    job_dir = _job_path(req.job_id)
    src = job_dir / manifest["source"]
    if not src.exists():
        raise HTTPException(404, "源文件已丢失，请重新上传")
    use_smart = bool(req.use_smart and redactor.smart_available())
    try:
        analysis = await run_in_threadpool(
            redactor.analyze_document,
            src,
            custom_words=req.custom_words,
            use_smart=use_smart,
        )
    except Exception as exc:
        raise HTTPException(400, f"识别失败：{exc}") from exc

    manifest["use_smart"] = use_smart
    manifest["custom_words"] = req.custom_words
    manifest.pop("outputs", None)
    _save_manifest(req.job_id, manifest)
    return _analysis_payload(req.job_id, manifest, analysis)


# ---------------------------------------------------------------------
# 对比预览：按当前策略生成原文/脱敏文对照，不落盘
# ---------------------------------------------------------------------
@app.post("/api/preview")
async def preview(req: PreviewRequest):
    _require_license()
    manifest = _load_manifest(req.job_id)
    job_dir = _job_path(req.job_id)
    src = job_dir / manifest["source"]
    if not src.exists():
        raise HTTPException(404, "源文件已丢失，请重新上传")
    if req.mode not in {"placeholder", "realistic"}:
        raise HTTPException(400, "未知的替换方式")
    try:
        result = await run_in_threadpool(
            redactor.build_preview_document,
            src,
            mode=req.mode,
            strategies=req.strategies,
            excluded=req.excluded,
            custom_words=manifest.get("custom_words", ""),
            use_smart=manifest.get("use_smart", True),
            strength=req.strength,
            external_release=req.external_release,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    result["job_id"] = req.job_id
    return result


# ---------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------
@app.post("/api/redact")
async def redact(req: RedactRequest):
    _require_license()
    job_dir = _job_path(req.job_id)
    manifest = _load_manifest(req.job_id)
    src = job_dir / manifest["source"]
    if not src.exists():
        raise HTTPException(404, "源文件已丢失，请重新上传")
    if req.mode not in {"placeholder", "realistic"}:
        raise HTTPException(400, "未知的替换方式")

    out_dir = job_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = await run_in_threadpool(
            redactor.redact_document,
            src,
            out_dir,
            mode=req.mode,
            strategies=req.strategies,
            excluded=req.excluded,
            password=req.password or None,
            custom_words=manifest.get("custom_words", ""),
            use_smart=manifest.get("use_smart", True),
            strength=req.strength,
            external_release=req.external_release,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    outputs = result["outputs"]
    files = [
        _file_info(req.job_id, "redacted", outputs["redacted"], outputs["redacted"].name),
        _file_info(req.job_id, "mapping", outputs["mapping"], outputs["mapping"].name),
        _file_info(req.job_id, "report", outputs["report"], outputs["report"].name),
    ]
    manifest["outputs"] = {
        "redacted": outputs["redacted"].name,
        "mapping": outputs["mapping"].name,
        "report": outputs["report"].name,
        "mapping_encrypted": result["mapping_encrypted"],
    }
    _save_manifest(req.job_id, manifest)

    reversible = sum(1 for i in result["items"] if i["reversible"])
    export_record = {
        "job_id": req.job_id,
        "filename": manifest["filename"],
        "size": manifest["size"],
        "strength": req.strength,
        "strength_cn": {"strict": "严格合规档", "balanced": "平衡档", "readable": "可读对账档"}.get(req.strength, req.strength),
        "entities": len(result["items"]),
        "occurrences": result["occurrences"],
        "reversible_entities": reversible,
        "irreversible_entities": len(result["items"]) - reversible,
        "elapsed": result["elapsed"],
        "mapping_encrypted": result["mapping_encrypted"],
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "outputs": manifest.get("outputs", {}),
    }
    _add_export_history(export_record)

    return {
        "job_id": req.job_id,
        "stats": result["stats"],
        "entities": len(result["items"]),
        "reversible_entities": reversible,
        "irreversible_entities": len(result["items"]) - reversible,
        "occurrences": result["occurrences"],
        "warnings": result["warnings"],
        "images": result.get("images", 0),
        "elapsed": result["elapsed"],
        "mapping_encrypted": result["mapping_encrypted"],
        "files": files,
    }


# ---------------------------------------------------------------------
# NER 数据飞轮：本地人工复核反馈
# ---------------------------------------------------------------------
FEEDBACK_DOMAINS = {
    "bidding_finance", "legal", "finance_audit", "trade_cross_border",
    "medical_health", "hr_organization", "intellectual_property", "government_it",
}
FEEDBACK_CATEGORIES = {
    "COMPANY", "PERSON", "PHONE", "IDCARD", "BANK", "EMAIL", "ADDRESS",
    "AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST", "FINANCE_METRIC",
    "REG_CAPITAL", "AMOUNT_DEPOSIT", "MATERIAL_SPEC", "GOV_UNIT",
    "PUBLIC_PLACE", "CODE", "CREDITCODE", "IDENTITY", "CONTACT", "ORGCODE",
    "DOCNO", "FINANCE", "CERT", "PROJECTNAME", "VEHICLE", "DATE", "BRAND",
    "BANK_BRANCH",
}
FEEDBACK_DECISIONS = {"accept", "reject"}
FEEDBACK_CONTEXT_MODES = {"hash", "result", "short", "full"}
FEEDBACK_HIGH_RISK_DOMAINS = {
    "legal", "finance_audit", "trade_cross_border", "medical_health",
}
FEEDBACK_SHORT_CONTEXT_RADIUS = 60


def _validate_feedback(domain: str, records: list[NERFeedbackSpan], require_records: bool = True) -> None:
    if domain not in FEEDBACK_DOMAINS:
        raise HTTPException(400, "无效的领域类型")
    if require_records and not records:
        raise HTTPException(400, "暂无可导出的 NER 复核反馈")


def _feedback_item(record: NERFeedbackSpan, domain: str, doc_type: str,
                   doc_hash: str, index: int, timestamp: str) -> dict | None:
    category = (record.category or "").upper()
    entity = (record.entity or "").strip()
    decision = (record.decision or "").lower()
    context = (record.context or "").strip()
    if category not in FEEDBACK_CATEGORIES or not entity or decision not in FEEDBACK_DECISIONS:
        return None

    marker = context.find("⟦")
    marker_end = context.find("⟧", marker + 1) if marker >= 0 else -1
    if marker >= 0 and marker_end > marker:
        span_start = marker
        span_end = marker_end - 1
        plain_context = context[:marker] + entity + context[marker_end + 1:]
    else:
        span_start = context.find(entity)
        span_end = span_start + len(entity) if span_start >= 0 else -1
        plain_context = context

    if span_start < 0 or span_end <= span_start or plain_context[span_start:span_end] != entity:
        return None
    return {
        "id": f"{datetime.now().strftime('%Y%m%d')}-{doc_hash[:8]}-{index:04d}",
        "version": "v1",
        "domain": domain,
        "doc_type": doc_type,
        "source": "human_review",
        "review_status": "confirmed",
        "text": plain_context,
        "marked_context": context,
        "context_before": span_start,
        "context_after": max(0, len(plain_context) - span_end),
        "spans": [] if decision == "reject" else [{
            "start": span_start,
            "end": span_end,
            "label": category,
            "entity": entity,
            "decision": decision,
            "reason": "人工复核确认",
        }],
        "hard_negative_reason": "人工判定为非实体" if decision == "reject" else None,
        "risk_level": "high" if decision == "reject" else "normal",
        "model_hit": {"occurrence_id": record.occurrence_id, "status": decision},
        "created_at": timestamp,
    }


def _feedback_upload_item(record: NERFeedbackSpan, context_mode: str) -> dict | None:
    """按用户选择的云端隐私粒度构造上传记录；本地导出仍保留完整复核片段。"""
    category = (record.category or "").upper()
    entity = (record.entity or "").strip()
    decision = (record.decision or "").lower()
    context = (record.context or "").strip()
    if category not in FEEDBACK_CATEGORIES or not entity or decision not in FEEDBACK_DECISIONS:
        return None

    if context_mode == "hash":
        hash_source = f"{category}\0{entity}\0{record.occurrence_id}".encode("utf-8")
        return {
            "category": category,
            "entity": "hash:" + hashlib.sha256(hash_source).hexdigest(),
            "decision": decision,
            "context": "",
            "occurrence_id": record.occurrence_id,
        }

    marker = context.find("⟦")
    marker_end = context.find("⟧", marker + 1) if marker >= 0 else -1
    if marker >= 0 and marker_end > marker:
        span_start = marker
        span_end = marker_end - 1
        plain_context = context[:marker] + entity + context[marker_end + 1:]
    else:
        span_start = context.find(entity)
        span_end = span_start + len(entity) if span_start >= 0 else -1
        plain_context = context

    if context_mode == "result":
        return {
            "category": category,
            "entity": entity,
            "decision": decision,
            "context": "",
            "occurrence_id": record.occurrence_id,
        }

    if span_start < 0 or span_end <= span_start or plain_context[span_start:span_end] != entity:
        return None

    if context_mode == "short":
        window_start = max(0, span_start - FEEDBACK_SHORT_CONTEXT_RADIUS)
        window_end = min(len(plain_context), span_end + FEEDBACK_SHORT_CONTEXT_RADIUS)
        plain_context = plain_context[window_start:window_end]
    else:
        window_start = 0

    # 标记位置必须直接用已算好的 span_start（short 模式减去窗口起点）：
    # 用 find 重新定位会把重复实体标到第一次出现处，服务端就会学到错位置的碎片。
    marked_start = span_start - window_start
    marked_end = marked_start + len(entity)
    if marked_start < 0 or plain_context[marked_start:marked_end] != entity:
        print(f"警告：反馈标记位置与实体不一致，已跳过：{entity!r}", file=sys.stderr)
        return None
    marked_context = plain_context[:marked_start] + "⟦" + entity + "⟧" + plain_context[marked_end:]
    return {
        "category": category,
        "entity": entity,
        "decision": decision,
        "context": marked_context,
        "occurrence_id": record.occurrence_id,
    }


@app.get("/api/ner/feedback/config")
async def feedback_config():
    config = _effective_feedback_config(_feedback_config()[0])
    upload_url = config["upload_url"]
    host = urlsplit(upload_url).hostname if upload_url else ""
    secure = bool(upload_url) and _secure_feedback_endpoint(upload_url)
    return {
        "configured": bool(upload_url) and secure,
        "secure": secure,
        "endpoint_host": host,
        "max_records": config["max_records"],
        "context_modes": sorted(FEEDBACK_CONTEXT_MODES),
        "high_risk_domains": sorted(FEEDBACK_HIGH_RISK_DOMAINS),
        "reason": "" if not upload_url else ("" if secure else "反馈含用户片段，云端地址必须使用 HTTPS"),
    }


@app.post("/api/ner/feedback/export")
async def export_ner_feedback(req: NERFeedbackRequest):
    """把人工复核结果追加到本地 NER 反馈数据集（JSONL）。"""
    _require_license()
    _job_path(req.job_id)
    _validate_feedback(req.domain, req.records)
    manifest = _load_manifest(req.job_id)
    doc_hash = hashlib.sha256(
        f"{req.job_id}:{manifest.get('filename', '')}".encode("utf-8")).hexdigest()
    date_dir = NER_FEEDBACK_DIR / datetime.now().strftime("%Y-%m-%d")
    date_dir.mkdir(parents=True, exist_ok=True)
    output_path = date_dir / f"feedback-{doc_hash[:16]}.jsonl"
    timestamp = datetime.now().isoformat(timespec="seconds")
    items: list[dict] = []
    skipped = 0

    for index, record in enumerate(req.records, start=1):
        item = _feedback_item(record, req.domain, manifest.get("kind", "unknown"), doc_hash, index, timestamp)
        if item is None:
            skipped += 1
        else:
            items.append(item)

    if not items:
        raise HTTPException(400, "没有有效的反馈片段；请检查类别、实体与上下文是否匹配")
    try:
        with output_path.open("a", encoding="utf-8") as output:
            for item in items:
                output.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError as exc:
        raise HTTPException(500, f"反馈文件写入失败：{exc}") from exc

    return {
        "written": len(items),
        "skipped": skipped,
        "path": str(output_path),
        "doc_hash": f"sha256:{doc_hash}",
    }


@app.post("/api/ner/feedback/open-folder")
async def open_feedback_folder():
    """在系统文件管理器中打开反馈数据目录。"""
    _require_license()
    NER_FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    path = str(NER_FEEDBACK_DIR.resolve())
    try:
        if platform.system() == "Darwin":
            import subprocess
            subprocess.Popen(["open", path])
        elif platform.system() == "Windows":
            os.startfile(path)
        else:
            import subprocess
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:
        raise HTTPException(500, f"无法打开文件夹：{exc}") from exc
    return {"ok": True, "path": path}


@app.post("/api/ner/feedback/upload")
async def upload_ner_feedback(req: NERFeedbackUploadRequest):
    """上传用户明确授权的复核片段；不包含文档、映射、口令和机器码。"""
    _require_license()
    if not req.consent:
        raise HTTPException(400, "请先勾选复核片段上传授权")
    _validate_feedback(req.domain, req.records)
    context_mode = (req.context_mode or "").strip().lower()
    if context_mode not in FEEDBACK_CONTEXT_MODES:
        raise HTTPException(400, "无效的反馈上下文粒度")

    raw_config, config_path = _feedback_config()
    config = _effective_feedback_config(raw_config)
    upload_url = config["upload_url"]
    if not upload_url:
        raise HTTPException(503, "云端反馈服务尚未配置")
    parsed = urlsplit(upload_url)
    if not _secure_feedback_endpoint(upload_url):
        raise HTTPException(400, "反馈含用户片段，云端反馈地址必须使用 HTTPS")
    if len(req.records) > config["max_records"]:
        raise HTTPException(413, f"单次反馈不能超过 {config['max_records']} 条")

    timestamp = datetime.now().isoformat(timespec="seconds")
    items = []
    skipped = 0
    for record in req.records:
        item = _feedback_upload_item(record, context_mode)
        if item is None:
            skipped += 1
        else:
            items.append(item)
    if not items:
        raise HTTPException(400, "没有有效的反馈片段；请检查类别、实体与上下文是否匹配")

    try:
        model_info = redactor.ner_info()
    except Exception:
        model_info = {}
    payload = {
        "schema_version": 1,
        "submission_id": uuid.uuid4().hex,
        "app_version": APP_VERSION,
        "model_version": model_info.get("model_version", ""),
        "filter_version": ner_filters.FILTER_VERSION,
        "platform": sys.platform,
        "domain": req.domain,
        "context_mode": context_mode,
        "records": items,
        "submitted_at": timestamp,
    }
    payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload_bytes) > config["max_payload_bytes"]:
        raise HTTPException(413, "反馈包过大，请分批上传")

    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": f"BidRedact/{APP_VERSION}",
    }
    if config["auth_header"] and config["auth_token"]:
        headers[config["auth_header"]] = config["auth_token"]

    try:
        request = urllib.request.Request(upload_url, data=payload_bytes, headers=headers, method="POST")
        with _DIRECT_OPENER.open(request, timeout=config["timeout_seconds"]) as response:
            body = response.read(4096)
            accepted = bool(response.status < 300)
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", "replace")
        raise HTTPException(exc.code, f"反馈服务返回错误：{detail or exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(502, f"无法连接反馈服务：{exc}") from exc

    if not accepted:
        raise HTTPException(502, "反馈服务未确认接收")
    return {
        "uploaded": len(items),
        "skipped": skipped,
        "submission_id": payload["submission_id"],
        "endpoint_host": parsed.hostname or "",
        "config_source": str(config_path) if config_path else "",
    }


@app.get("/api/app/open-url")
async def app_open_url(url: str = ""):
    """在系统默认浏览器打开官网页面（仅允许正式站点，避免被当作任意链接跳板）"""
    target = (url or "").strip()
    if not target.lower().startswith(("https://sxwork.top", "http://sxwork.top")):
        raise HTTPException(400, "仅支持打开官网地址")
    threading.Timer(0.3, lambda: webbrowser.open(target)).start()
    return {"ok": True}


@app.get("/api/app/update/config")
async def app_update_config():
    config, config_path = _update_config()
    manifest_url = str(config.get("manifest_url") or os.environ.get("REDACT_UPDATE_MANIFEST_URL") or "").strip()
    parsed = urlsplit(manifest_url)
    valid = bool(manifest_url) and _secure_endpoint(manifest_url)
    return {
        "configured": valid,
        "endpoint_host": parsed.hostname if valid else "",
        "current_version": APP_VERSION,
        "config_source": str(config_path) if valid else "",
    }


@app.get("/api/app/update/check")
async def app_update_check():
    raw_config, _ = _update_config()
    manifest_url = str(raw_config.get("manifest_url") or os.environ.get("REDACT_UPDATE_MANIFEST_URL") or "").strip()
    if not manifest_url:
        raise HTTPException(503, "更新服务尚未配置")
    if not _secure_endpoint(manifest_url):
        raise HTTPException(400, "更新清单地址必须使用 HTTPS")
    timeout = max(3, min(30, int(raw_config.get("timeout_seconds") or 10)))
    try:
        request = urllib.request.Request(manifest_url, headers={"User-Agent": f"BidRedact/{APP_VERSION}"})
        with _DIRECT_OPENER.open(request, timeout=timeout) as response:
            manifest = json.loads(response.read(256 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HTTPException(exc.code, f"更新服务返回错误：{exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(502, f"无法读取更新信息：{exc}") from exc

    entry = _select_manifest_entry(manifest)
    if not entry:
        raise HTTPException(404, f"当前系统（{_platform_key()}）暂无可用的安装包")
    latest_version = str(entry.get("version") or "")
    download_url = str(entry.get("url") or entry.get("download_url") or "")
    if not latest_version or not download_url:
        raise HTTPException(502, "更新清单缺少 version 或 url")
    if not _secure_endpoint(download_url):
        raise HTTPException(502, "更新下载地址必须使用 HTTPS")
    return {
        "current_version": APP_VERSION,
        "latest_version": latest_version,
        "update_available": _version_tuple(latest_version) > _version_tuple(APP_VERSION),
        "notes": str(entry.get("notes") or ""),
        "published_at": str(entry.get("published_at") or ""),
        "download_url": download_url,
    }


# ---------------------------------------------------------------------
# 客户端公告（顶部横幅，仅发送版本号与操作系统类型）
# ---------------------------------------------------------------------
ANNOUNCEMENT_LEVELS = {"info", "warning", "important"}
_ANNOUNCEMENT_CACHE: dict = {"at": 0.0, "items": []}
_ANNOUNCEMENT_CACHE_TTL = 600


def _announcement_url(config: dict) -> str:
    explicit = str(config.get("announcement_url") or os.environ.get("REDACT_ANNOUNCEMENT_URL") or "").strip()
    if explicit:
        return explicit
    manifest = str(config.get("manifest_url") or os.environ.get("REDACT_UPDATE_MANIFEST_URL") or "").strip()
    parsed = urlsplit(manifest)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/api/v1/announcements"


@app.get("/api/app/announcements")
async def app_announcements():
    config, _ = _update_config()
    url = _announcement_url(config)
    if not url or not _secure_endpoint(url):
        return {"configured": False, "announcements": []}
    now = time.time()
    if now - float(_ANNOUNCEMENT_CACHE.get("at") or 0) < _ANNOUNCEMENT_CACHE_TTL:
        return {"configured": True, "announcements": _ANNOUNCEMENT_CACHE["items"]}
    separator = "&" if "?" in url else "?"
    endpoint = f"{url}{separator}app_version={quote(APP_VERSION)}&platform={quote(platform.system().lower())}"
    timeout = max(3, min(10, int(config.get("timeout_seconds") or 8)))
    try:
        request = urllib.request.Request(endpoint, headers={"User-Agent": f"BidRedact/{APP_VERSION}"})
        with _DIRECT_OPENER.open(request, timeout=timeout) as response:
            payload = json.loads(response.read(256 * 1024).decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return {"configured": True, "announcements": [], "error": "unavailable"}
    items = []
    for item in (payload.get("announcements") or [])[:5]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()[:120]
        if not title:
            continue
        level = str(item.get("level") or "info").lower()
        items.append({
            "id": str(item.get("id") or ""),
            "title": title,
            "body": str(item.get("body") or "")[:4000],
            "level": level if level in ANNOUNCEMENT_LEVELS else "info",
            "created_at": str(item.get("created_at") or ""),
        })
    _ANNOUNCEMENT_CACHE["at"] = now
    _ANNOUNCEMENT_CACHE["items"] = items
    return {"configured": True, "announcements": items}


# ---------------------------------------------------------------------
# 客户端内置更新下载（后台线程 + 前端轮询进度）
# ---------------------------------------------------------------------
UPDATE_CHUNK_SIZE = 256 * 1024
UPDATE_PACKAGE_SUFFIX = {".dmg", ".pkg", ".exe", ".msi", ".zip"}

_update_tasks_lock = threading.Lock()
_update_tasks: dict[str, dict] = {}


def _update_updates_dir() -> Path:
    """临时下载目录：用户数据目录下的 updates。"""
    path = licensing.user_data_dir() / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _update_target_dir() -> Path:
    """安装包最终落点：优先系统下载目录，否则回退到用户数据目录。"""
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return downloads
    fallback = licensing.user_data_dir() / "Downloads"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _update_unique_path(directory: Path, filename: str) -> Path:
    """目标文件重名时追加 -1、-2 等序号，绝不覆盖已有文件。"""
    target = directory / filename
    if not target.exists():
        return target
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    index = 1
    while True:
        candidate = directory / f"{stem}-{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def _update_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _open_update_package(path: Path) -> tuple[bool, str]:
    """打开安装包：macOS 挂载 dmg/pkg，Windows 启动安装程序。"""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _reveal_update_package(path: Path) -> tuple[bool, str]:
    """在系统文件管理器中定位安装包。"""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        elif os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _update_percent(downloaded: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(min(100.0, downloaded / total * 100.0), 1)


def _update_package_name(download_url: str) -> str:
    """从下载地址提取并清洗安装包文件名，只允许常见安装包扩展名。"""
    raw_name = Path(urlsplit(download_url).path).name
    filename = re.sub(r"[^\w\u4e00-\u9fa5.-]+", "_", raw_name).strip("._")[:120]
    if not filename or Path(filename).suffix.lower() not in UPDATE_PACKAGE_SUFFIX:
        raise HTTPException(400, "更新安装包文件名不合法或格式不受支持")
    return filename


def _platform_key() -> str:
    if sys.platform == "darwin":
        return "macos"
    if os.name == "nt":
        return "windows"
    return "linux"


def _select_manifest_entry(manifest: dict) -> dict:
    """按当前操作系统取安装包节点；只有老清单（无 platforms 字段）才按 macOS 兼容。"""
    platforms = manifest.get("platforms")
    if isinstance(platforms, dict):
        entry = platforms.get(_platform_key())
        return entry if isinstance(entry, dict) and entry.get("download_key") else {}
    if _platform_key() == "macos" and manifest.get("download_key"):
        return manifest
    return {}


def _resolve_update_package() -> tuple[str, str, str, str, int]:
    """读取配置与清单并校验，返回 (download_url, version, filename, sha256, size)。"""
    raw_config, _ = _update_config()
    manifest_url = str(raw_config.get("manifest_url") or os.environ.get("REDACT_UPDATE_MANIFEST_URL") or "").strip()
    if not manifest_url:
        raise HTTPException(503, "更新服务尚未配置")
    if not _secure_endpoint(manifest_url):
        raise HTTPException(400, "更新清单地址必须使用 HTTPS")
    timeout = max(3, min(30, int(raw_config.get("timeout_seconds") or 10)))
    try:
        request = urllib.request.Request(manifest_url, headers={"User-Agent": f"BidRedact/{APP_VERSION}"})
        with _DIRECT_OPENER.open(request, timeout=timeout) as response:
            manifest = json.loads(response.read(256 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HTTPException(exc.code, f"更新服务返回错误：{exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(502, f"无法读取更新信息：{exc}") from exc

    entry = _select_manifest_entry(manifest)
    if not entry:
        raise HTTPException(404, f"当前系统（{_platform_key()}）暂无可用的安装包")
    latest_version = str(entry.get("version") or "")
    download_url = str(entry.get("url") or entry.get("download_url") or "")
    if not latest_version or not download_url:
        raise HTTPException(502, "更新清单缺少 version 或 url")
    if not _secure_endpoint(download_url):
        raise HTTPException(502, "更新下载地址必须使用 HTTPS")
    if _version_tuple(latest_version) <= _version_tuple(APP_VERSION):
        raise HTTPException(400, "当前已是最新版本，无需下载")
    sha256 = str(entry.get("sha256") or "").strip().lower()
    if sha256 and not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise HTTPException(502, "更新清单中的 sha256 格式不正确")
    try:
        size = int(entry.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    # 只使用清单里的地址，忽略客户端传入的任何 URL（防 SSRF）
    return download_url, latest_version, _update_package_name(download_url), sha256, max(0, size)


def _update_task_json(task: dict) -> dict:
    """输出给前端的任务快照；调用方必须已持有 _update_tasks_lock。"""
    return {
        "task_id": task["task_id"],
        "status": task["status"],
        "filename": task["filename"],
        "version": task["version"],
        "downloaded_bytes": int(task["downloaded_bytes"]),
        "total_bytes": int(task["total_bytes"]),
        "percent": round(float(task["percent"]), 1),
        "speed_bps": int(task["speed_bps"]),
        "path": task["path"] or "",
        "error": task["error"] or "",
        "auto_installed": bool(task.get("auto_installed")),
        "install_error": task.get("install_error") or "",
    }


def _update_fail_task(task_id: str, message: str) -> None:
    """下载失败：标记 error 并清理临时文件。"""
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None or task["status"] == "cancelled":
            return
        task["status"] = "error"
        task["error"] = message
        task["speed_bps"] = 0
        part = Path(task["_part"])
    try:
        part.unlink(missing_ok=True)
    except OSError:
        pass


def _update_cancel_task(task_id: str) -> None:
    """取消任务：标记 cancelled 并删除临时文件。"""
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            return
        if task["status"] not in ("completed", "cancelled"):
            task["status"] = "cancelled"
            task["speed_bps"] = 0
        part = Path(task["_part"])
    try:
        part.unlink(missing_ok=True)
    except OSError:
        pass


def _update_finalize_task(task_id: str) -> bool:
    """下载完成：校验完整性后移动安装包到最终目录，返回是否成功。"""
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None or task["_cancel"].is_set():
            return False
        part = Path(task["_part"])
        filename = task["filename"]
        downloaded = int(task["downloaded_bytes"])
        total = int(task["total_bytes"])
        sha256 = str(task.get("_sha256") or "")
        expected_size = int(task.get("_expected_size") or 0)
    if total > 0 and downloaded < total:
        _update_fail_task(task_id, "下载中断，安装包不完整，请重试")
        return False
    if expected_size > 0 and downloaded != expected_size:
        _update_fail_task(task_id, "安装包大小校验失败，请重试")
        return False
    if sha256:
        try:
            actual = _update_sha256(part)
        except OSError as exc:
            _update_fail_task(task_id, f"安装包校验失败：{exc}")
            return False
        if actual != sha256:
            _update_fail_task(task_id, "安装包校验失败，可能下载不完整，请重试")
            return False
    try:
        target_dir = _update_target_dir()
        target = _update_unique_path(target_dir, filename)
        shutil.move(str(part), str(target))
    except OSError as exc:
        _update_fail_task(task_id, f"保存更新包失败：{exc}")
        return False
    opened, open_error = _open_update_package(target)
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            return False
        task["status"] = "completed"
        task["path"] = str(target)
        task["speed_bps"] = 0
        task["percent"] = _update_percent(downloaded, int(task["total_bytes"]))
        task["auto_installed"] = opened
        task["install_error"] = open_error
    return True


def _update_download_stream(task_id: str) -> str:
    """执行一次下载连接（可能带 HTTP Range 续传），返回 done/paused/cancelled/error。"""
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            return "cancelled"
        offset = int(task["downloaded_bytes"])
        url = task["_url"]
        part = Path(task["_part"])
    headers = {"User-Agent": f"BidRedact/{APP_VERSION}"}
    if offset > 0:
        # 续传：从已下载字节数开始
        headers["Range"] = f"bytes={offset}-"
    try:
        request = urllib.request.Request(url, headers=headers)
        with _DIRECT_OPENER.open(request, timeout=30) as response:
            status = int(getattr(response, "status", 0) or 0)
            if offset > 0 and status == 200:
                # 服务器不支持 Range，清空临时文件从头写
                offset = 0
                with _update_tasks_lock:
                    task = _update_tasks.get(task_id)
                    if task is None:
                        return "cancelled"
                    task["downloaded_bytes"] = 0
                    task["total_bytes"] = 0
                    task["percent"] = 0.0
                mode = "wb"
            else:
                mode = "ab" if offset > 0 else "wb"
            length = response.headers.get("Content-Length") or ""
            # 总大小优先取 Content-Length + offset，拿不到就保持 0
            total = (int(length) + offset) if length.isdigit() else 0
            with _update_tasks_lock:
                task = _update_tasks.get(task_id)
                if task is None:
                    return "cancelled"
                task["downloaded_bytes"] = offset
                task["total_bytes"] = total
                task["percent"] = _update_percent(offset, total)
            part.parent.mkdir(parents=True, exist_ok=True)
            last_time = time.monotonic()
            last_bytes = offset
            with part.open(mode) as fh:
                while True:
                    with _update_tasks_lock:
                        task = _update_tasks.get(task_id)
                        if task is None or task["_cancel"].is_set():
                            return "cancelled"
                        if task["_pause"].is_set():
                            # 分块边界暂停，关闭连接后交由线程等待恢复
                            return "paused"
                    chunk = response.read(UPDATE_CHUNK_SIZE)
                    if not chunk:
                        break
                    # 读到数据后再检查一次，避免暂停响应返回后又写入一块
                    with _update_tasks_lock:
                        task = _update_tasks.get(task_id)
                        if task is None or task["_cancel"].is_set():
                            return "cancelled"
                        if task["_pause"].is_set():
                            return "paused"
                    fh.write(chunk)
                    with _update_tasks_lock:
                        task = _update_tasks.get(task_id)
                        if task is None:
                            return "cancelled"
                        task["downloaded_bytes"] += len(chunk)
                        downloaded = int(task["downloaded_bytes"])
                        task["percent"] = _update_percent(downloaded, int(task["total_bytes"]))
                    now = time.monotonic()
                    if now - last_time >= 0.5:
                        with _update_tasks_lock:
                            task = _update_tasks.get(task_id)
                            if task is not None:
                                task["speed_bps"] = int((downloaded - last_bytes) / (now - last_time))
                        last_time, last_bytes = now, downloaded
    except urllib.error.HTTPError as exc:
        _update_fail_task(task_id, f"下载失败，服务器返回 {exc.code}")
        return "error"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        _update_fail_task(task_id, f"下载失败：{exc}")
        return "error"

    # 连接结束：被取消或暂停时不再推进
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            return "cancelled"
        if task["_cancel"].is_set():
            return "cancelled"
        if task["_pause"].is_set():
            return "paused"
    return "done"


def _update_download_worker(task_id: str) -> None:
    """后台下载线程：按暂停/取消状态循环续传，直到完成或退出。"""
    while True:
        with _update_tasks_lock:
            task = _update_tasks.get(task_id)
            if task is None:
                return
            cancel_evt = task["_cancel"]
            pause_evt = task["_pause"]
        if cancel_evt.is_set():
            _update_cancel_task(task_id)
            return
        if pause_evt.is_set():
            with _update_tasks_lock:
                task = _update_tasks.get(task_id)
                if task is None:
                    return
                if task["status"] == "downloading":
                    task["status"] = "paused"
                    task["speed_bps"] = 0
            # 等待恢复或取消（resume 会清除暂停标记，cancel 会置位取消标记）
            while pause_evt.is_set() and not cancel_evt.is_set():
                time.sleep(0.1)
            continue
        outcome = _update_download_stream(task_id)
        if outcome == "done":
            _update_finalize_task(task_id)
            return
        if outcome == "cancelled":
            # 连接已关闭，此时清理临时文件在 Windows 上也能成功
            _update_cancel_task(task_id)
            return
        if outcome != "paused":
            return


@app.post("/api/app/update/download")
async def app_update_download_start():
    download_url, latest_version, filename, sha256, expected_size = _resolve_update_package()
    with _update_tasks_lock:
        # 同一时间只允许一个任务：已有进行中/暂停的任务则直接返回
        for existing in _update_tasks.values():
            if existing["status"] in ("downloading", "paused"):
                return _update_task_json(existing)
        task_id = uuid.uuid4().hex
        part = _update_updates_dir() / f"{task_id}.part"
        task = {
            "task_id": task_id,
            "status": "downloading",
            "filename": filename,
            "version": latest_version,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "percent": 0.0,
            "speed_bps": 0,
            "path": "",
            "error": "",
            "auto_installed": False,
            "install_error": "",
            "_url": download_url,
            "_part": str(part),
            "_sha256": sha256,
            "_expected_size": expected_size,
            "_pause": threading.Event(),
            "_cancel": threading.Event(),
            "_thread": None,
        }
        thread = threading.Thread(
            target=_update_download_worker, args=(task_id,),
            daemon=True, name=f"update-download-{task_id[:8]}")
        task["_thread"] = thread
        _update_tasks[task_id] = task
        snapshot = _update_task_json(task)
    thread.start()
    return snapshot


@app.get("/api/app/update/download/{task_id}")
async def app_update_download_status(task_id: str):
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            raise HTTPException(404, "下载任务不存在")
        return _update_task_json(task)


@app.post("/api/app/update/download/{task_id}/pause")
async def app_update_download_pause(task_id: str):
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            raise HTTPException(404, "下载任务不存在")
        if task["status"] != "downloading":
            raise HTTPException(400, "当前任务不在下载中，无法暂停")
        task["status"] = "paused"
        task["speed_bps"] = 0
        # 下载线程在下一个分块边界停止并关闭连接
        task["_pause"].set()
        return _update_task_json(task)


@app.post("/api/app/update/download/{task_id}/resume")
async def app_update_download_resume(task_id: str):
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            raise HTTPException(404, "下载任务不存在")
        if task["status"] != "paused":
            raise HTTPException(400, "当前任务不在暂停状态，无法继续下载")
        task["status"] = "downloading"
        task["_pause"].clear()
        return _update_task_json(task)


@app.post("/api/app/update/download/{task_id}/cancel")
async def app_update_download_cancel(task_id: str):
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            raise HTTPException(404, "下载任务不存在")
        task["_cancel"].set()
        task["_pause"].clear()
    _update_cancel_task(task_id)
    with _update_tasks_lock:
        return _update_task_json(_update_tasks[task_id])


@app.post("/api/app/update/download/{task_id}/install")
async def app_update_download_install(task_id: str):
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            raise HTTPException(404, "下载任务不存在")
        if task["status"] != "completed" or not task["path"]:
            raise HTTPException(400, "安装包尚未下载完成")
        path = Path(task["path"])
    if not path.is_file():
        raise HTTPException(404, "安装包文件不存在，请重新下载")
    opened, error = _open_update_package(path)
    if not opened:
        raise HTTPException(500, f"打开安装包失败：{error}")
    return {"opened": True, "path": str(path)}


@app.post("/api/app/update/download/{task_id}/reveal")
async def app_update_download_reveal(task_id: str):
    with _update_tasks_lock:
        task = _update_tasks.get(task_id)
        if task is None:
            raise HTTPException(404, "下载任务不存在")
        if task["status"] != "completed" or not task["path"]:
            raise HTTPException(400, "安装包尚未下载完成")
        path = Path(task["path"])
    if not path.is_file():
        raise HTTPException(404, "安装包文件不存在，请重新下载")
    opened, error = _reveal_update_package(path)
    if not opened:
        raise HTTPException(500, f"打开文件夹失败：{error}")
    return {"opened": True, "path": str(path.parent)}


# ---------------------------------------------------------------------
# 导出历史
# ---------------------------------------------------------------------
EXPORTS_FILE = JOBS_DIR / "export_history.json"


def _add_export_history(record: dict) -> None:
    history = []
    try:
        if EXPORTS_FILE.exists():
            history = json.loads(EXPORTS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        history = []
    history = [h for h in history if h.get("job_id") != record["job_id"]]
    history.insert(0, record)
    history = history[:200]
    EXPORTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    EXPORTS_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_export_history() -> list[dict]:
    try:
        if EXPORTS_FILE.exists():
            return json.loads(EXPORTS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        pass
    return []


@app.get("/api/exports")
async def list_exports():
    history = _load_export_history()
    items = []
    for record in history:
        job_dir = JOBS_DIR / record["job_id"]
        outputs = record.get("outputs", {})
        redacted_name = outputs.get("redacted", "")
        mapping_name = outputs.get("mapping", "")
        report_name = outputs.get("report", "")
        files = []
        for kind, name in [("redacted", redacted_name), ("mapping", mapping_name), ("report", report_name)]:
            if name:
                path = job_dir / "output" / name
                files.append({
                    "kind": kind,
                    "name": name,
                    "size": path.stat().st_size if path.exists() else 0,
                    "url": f"/api/download/{record['job_id']}/{kind}" if path.exists() else "",
                    "exists": path.exists(),
                })
        items.append({
            "job_id": record["job_id"],
            "filename": record["filename"],
            "size": record["size"],
            "entities": record.get("entities", 0),
            "occurrences": record.get("occurrences", 0),
            "exported_at": record.get("exported_at", ""),
            "mapping_encrypted": record.get("mapping_encrypted", False),
            "files": files,
        })
    return {"exports": items}


@app.delete("/api/exports/{job_id}")
async def delete_export(job_id: str):
    history = _load_export_history()
    history = [h for h in history if h.get("job_id") != job_id]
    EXPORTS_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    # 同时清理任务目录（脱敏文档、映射、报告的源文件）
    try:
        shutil.rmtree(JOBS_DIR / job_id, ignore_errors=True)
    except OSError:
        pass
    return {"ok": True}


# ---------------------------------------------------------------------
# 词库管理（PRD 6.3）
# ---------------------------------------------------------------------
VOCAB_FILE = Path(__file__).resolve().parent / "vocab.txt"


def _parse_vocab() -> tuple[list[dict], list[str]]:
    entries, whitelist = [], []
    if not VOCAB_FILE.exists():
        return entries, whitelist
    for line in VOCAB_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            cat, word = line.split("|", 1)
            cat, word = cat.strip(), word.strip()
            if cat == "WHITELIST":
                whitelist.append(word)
            else:
                entries.append({"类别": cat, "词": word})
        else:
            entries.append({"类别": "COMPANY", "词": line})
    return entries, whitelist


def _save_vocab(entries: list[dict], whitelist: list[str]) -> None:
    lines = []
    for e in entries:
        cat = (e.get("类别") or e.get("category") or "COMPANY").strip()
        word = (e.get("词") or e.get("word") or "").strip()
        if cat and word:
            lines.append(f"{cat}|{word}")
    for w in whitelist:
        w = (w or "").strip()
        if w:
            lines.append(f"WHITELIST|{w}")
    VOCAB_FILE.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


@app.get("/api/vocab")
async def get_vocab():
    _require_license()
    entries, whitelist = _parse_vocab()
    return {"entries": entries, "whitelist": whitelist, "path": str(VOCAB_FILE)}


class VocabRequest(BaseModel):
    entries: list[dict] = Field(default_factory=list)
    whitelist: list[str] = Field(default_factory=list)


@app.post("/api/vocab")
async def save_vocab(req: VocabRequest):
    _require_license()
    try:
        _save_vocab(req.entries, req.whitelist)
    except Exception as exc:
        raise HTTPException(400, f"词库保存失败：{exc}") from exc
    return {"saved": True, "count": len(req.entries) + len(req.whitelist)}


# ---------------------------------------------------------------------
# 还原
# ---------------------------------------------------------------------
@app.post("/api/restore")
async def restore(
    redacted: UploadFile = File(...),
    mapping: UploadFile = File(...),
    password: str = Form(""),
):
    _require_license()
    suffix = Path(redacted.filename or "").suffix.lower()
    map_suffix = Path(mapping.filename or "").suffix.lower()
    if suffix not in ALLOWED_DOCS:
        raise HTTPException(400, "请上传 .docx / .txt / .md 脱敏文件")
    if map_suffix not in ALLOWED_MAPS:
        raise HTTPException(400, "请上传 .enc / .json 映射文件")
    if len(password) > 128:
        raise HTTPException(400, "口令过长")

    job_id, job_dir = _new_job()
    redacted_name = _safe_name(redacted.filename, f"脱敏文件{suffix}")
    src = job_dir / redacted_name
    map_path = job_dir / f"mapping{map_suffix}"
    redacted_size = await _save_upload(redacted, src, ALLOWED_DOCS)
    await _save_upload(mapping, map_path, ALLOWED_MAPS)

    out_name = f"{_safe_stem(redacted.filename)}_还原{suffix}"
    out_path = job_dir / "output" / out_name
    try:
        result = await run_in_threadpool(
            redactor.restore_document, src, map_path, out_path, password or None)
    except ValueError as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(400, f"还原失败：{exc}") from exc

    manifest = {
        "id": job_id,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "filename": redacted_name,
        "kind": "restore",
        "size": redacted_size,
        "source": src.name,
        "restored": out_path.name,
    }
    _save_manifest(job_id, manifest)
    return {
        "job_id": job_id,
        "replaced": result["replaced"],
        "file": _file_info(job_id, "restored", out_path, out_name),
    }


# ---------------------------------------------------------------------
# 任务内图片：预览里还原扫描件/截图，避免图片多的文档预览大片空白
# ---------------------------------------------------------------------
PREVIEW_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".bmp": "image/bmp", ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


@app.get("/api/jobs/{job_id}/media/{media_path:path}")
async def job_media(job_id: str, media_path: str):
    _require_license()
    manifest = _load_manifest(job_id)
    src = _job_path(job_id) / manifest["source"]
    if not src.is_file():
        raise HTTPException(404, "源文件已丢失，请重新上传")
    if not media_path.startswith("word/media/") or ".." in media_path:
        raise HTTPException(404, "图片不存在")
    media_type = PREVIEW_MEDIA_TYPES.get(Path(media_path).suffix.lower())
    if not media_type:
        raise HTTPException(404, "图片不存在")
    try:
        with zipfile.ZipFile(src) as archive:
            data = archive.read(media_path)
    except (KeyError, zipfile.BadZipFile):
        raise HTTPException(404, "图片不存在")
    return Response(content=data, media_type=media_type,
                    headers={"Cache-Control": "private, max-age=3600"})


# ---------------------------------------------------------------------
# 下载
# ---------------------------------------------------------------------
@app.get("/api/download/{job_id}/{kind}")
async def download(job_id: str, kind: str):
    job_dir = _job_path(job_id)
    manifest = _load_manifest(job_id)
    if kind == "redacted":
        name = manifest.get("outputs", {}).get("redacted")
        base = job_dir / "output"
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif kind == "mapping":
        name = manifest.get("outputs", {}).get("mapping")
        base = job_dir / "output"
        media_type = "application/octet-stream"
    elif kind == "report":
        name = manifest.get("outputs", {}).get("report")
        base = job_dir / "output"
        media_type = "application/json; charset=utf-8"
    elif kind == "restored":
        name = manifest.get("restored")
        base = job_dir / "output"
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        raise HTTPException(404, "文件不存在")
    if not name:
        raise HTTPException(404, "文件尚未生成")
    path = (base / name).resolve()
    if job_dir.resolve() not in path.parents or not path.is_file():
        raise HTTPException(404, "文件不存在")
    from urllib.parse import quote
    safe_name = quote(path.name)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}",
        "Cache-Control": "no-store, must-revalidate",
    }
    return FileResponse(path, media_type=media_type, headers=headers)


# ---------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="遂新脱敏（本地 Web）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--dev", action="store_true", help="开发模式：跳过激活校验")
    args = parser.parse_args()
    if args.dev:
        os.environ["REDACT_DEV"] = "1"
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    status = licensing.get_status()
    url = f"http://127.0.0.1:{args.port}"
    print(f"\n遂新脱敏已启动：{url}")
    print(f"授权状态：{'开发模式（跳过激活）' if status.dev else ('已激活 · ' + status.message if status.activated else status.message)}")
    print("仅监听本机 127.0.0.1，文档不会离开这台电脑。按 Ctrl+C 退出。\n")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
