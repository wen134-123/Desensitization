#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION="$(python3 -c 'from pathlib import Path; import re; text=Path("webapp.py").read_text(encoding="utf-8"); print(re.search(r"APP_VERSION\s*=\s*\"([^\"]+)\"", text).group(1))')"
NOTES="${NOTES:-接入 Cloudflare 数据飞轮与云端更新服务，包含本地脱敏与反馈上传功能。}"
ZIP_PATH="${ROOT}/dist/BidRedact-${VERSION}.app.zip"
MANIFEST_PATH="${ROOT}/dist/manifest.json"

"$ROOT/build_macos.sh"
ditto -c -k --keepParent "dist/BidRedact.app" "$ZIP_PATH"

SHA256="$(shasum -a 256 "$ZIP_PATH" | awk '{print $1}')"
SIZE="$(stat -f%z "$ZIP_PATH")"
PUBLISHED_AT="$(date +%Y-%m-%d)"

cat > "$MANIFEST_PATH" <<EOF
{
  "version": "$VERSION",
  "download_key": "BidRedact-${VERSION}.app.zip",
  "notes": "$NOTES",
  "published_at": "$PUBLISHED_AT",
  "sha256": "$SHA256",
  "size": $SIZE
}
EOF

cd "$ROOT/cloudflare"
npx wrangler r2 object put bidredact-release/manifest.json --remote --file="$MANIFEST_PATH" --content-type=application/json
npx wrangler r2 object put "bidredact-release/releases/BidRedact-${VERSION}.app.zip" --remote --file="$ZIP_PATH" --content-type=application/zip

cd "$ROOT"
echo "Release $VERSION uploaded."
echo "Manifest URL: https://bidredact-feedback.correhcj8.workers.dev/manifest.json"
