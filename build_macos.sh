#!/usr/bin/env bash
# macOS 打包脚本：生成 dist/BidRedact.app
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="BidRedact"
PYTHON="${PYTHON:-python3}"
VENV=".venv-build"
export PYINSTALLER_CONFIG_DIR="${PYINSTALLER_CONFIG_DIR:-/private/tmp/pyinstaller-cache}"

if [ ! -d "$VENV" ]; then
  "$PYTHON" -m venv "$VENV"
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"

python -m pip install -U pip wheel
python -m pip install -r requirements.txt -r requirements-build.txt

echo "==> PyInstaller 构建 .app"
pyinstaller --noconfirm --clean bidredact.spec

APP_PATH="dist/${APP_NAME}.app"
if [ ! -d "$APP_PATH" ]; then
  echo "错误：未找到 ${APP_PATH}，PyInstaller 构建可能失败" >&2
  exit 1
fi

APP_SIZE=$(du -sh "$APP_PATH" | awk '{print $1}')

echo
echo "============================================="
echo "  构建完成"
echo "============================================="
echo "  App :  ${APP_PATH}  ($APP_SIZE)"
echo
echo "本地试运行：open ${APP_PATH}"
echo "分发前建议签名与公证（需要 Apple Developer ID）："
echo '  codesign --deep --force --options runtime --sign "Developer ID Application: <NAME> (<TEAMID>)" dist/BidRedact.app'
echo '  ditto -c -k --keepParent dist/BidRedact.app dist/BidRedact.zip'
echo '  xcrun notarytool submit dist/BidRedact.zip --keychain-profile <PROFILE> --wait'
echo '  xcrun stapler staple dist/BidRedact.app'
