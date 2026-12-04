#!/usr/bin/env bash
set -euo pipefail

# 在本机 Cloudflare 项目目录执行，导出 D1 数据和 R2 发布物。
TARGET_DIR="${1:-./aliyun-migration}"
mkdir -p "$TARGET_DIR/releases"

npx wrangler d1 export bidredact-feedback --remote --output "$TARGET_DIR/bidredact-d1.sql"
npx wrangler r2 object get bidredact-release/manifest.json --file "$TARGET_DIR/releases/manifest.json"

DOWNLOAD_KEY=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["download_key"])' "$TARGET_DIR/releases/manifest.json")
npx wrangler r2 object get "bidredact-release/releases/$DOWNLOAD_KEY" --file "$TARGET_DIR/releases/$DOWNLOAD_KEY"

echo "导出完成。上传 $TARGET_DIR 到阿里云后执行："
echo "  sqlite3 /var/lib/bidredact/bidredact.db < bidredact-d1.sql"
echo "  cp -a releases/* /var/lib/bidredact/releases/"
