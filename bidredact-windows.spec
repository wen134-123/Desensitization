# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller Windows build config.

Run on Windows 10+ with 64-bit Python 3.12:
    .\\venv-build\\Scripts\\python.exe -m PyInstaller --noconfirm --clean bidredact-windows.spec

或者直接跑 build_windows.ps1（会连带用 Inno Setup 生成安装包）。
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH)
ICON = ROOT / "icon.ico"

datas = [
    (str(ROOT / "apps" / "desktop-ui"), "desktop-ui"),
    (str(ROOT / "license_public_key.pem"), "."),
    (str(ROOT / "vocab.txt"), "."),
]

for config_name in ("feedback_config.json", "update_config.json", "license_config.json"):
    config_path = ROOT / config_name
    if config_path.is_file():
        datas.append((str(config_path), "."))

ner_dir = ROOT / "models" / "ner"
if ner_dir.is_dir():
    datas.append((str(ner_dir), "models/ner"))

datas += collect_data_files("jieba")
datas += collect_data_files("certifi")

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "fastapi",
    "multipart",
    "multipart.multipart",
    "docx",
    "cryptography",
    "onnxruntime",
    "tokenizers",
    "ner_backend",
    "ner_filters",
    "webview",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "clr_loader",
    "pythonnet",
    "win32com",
    "win32com.client",
    "pythoncom",
]

a = Analysis(
    ["desktop.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BidRedact",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ICON) if ICON.is_file() else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="BidRedact",
)

