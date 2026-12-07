#!/usr/bin/env bash
# 把授权签发私钥（Ed25519 PEM）写入 .env 并重启后端
set -euo pipefail
cd "$(dirname "$0")"

KEY_FILE="${1:-}"
if [ -z "$KEY_FILE" ] || [ ! -f "$KEY_FILE" ]; then
  echo "用法：sudo bash set_license_key.sh /绝对路径/license_private_key.pem"
  exit 1
fi

if ! grep -q "PRIVATE KEY" "$KEY_FILE"; then
  echo "错误：$KEY_FILE 不是 PEM 私钥文件"
  exit 1
fi

VALUE=$(python3 - "$KEY_FILE" <<'PY'
import sys
raw = open(sys.argv[1], encoding="utf-8").read().strip()
print(raw.replace("\n", "\\n"))
PY
)

cp .env ".env.bak.$(date +%Y%m%d%H%M%S)"

python3 - "$VALUE" <<'PY'
import sys
value = sys.argv[1]
lines = [line for line in open(".env", encoding="utf-8").read().splitlines() if not line.startswith("LICENSE_PRIVATE_KEY=")]
lines.append(f"LICENSE_PRIVATE_KEY={value}")
open(".env", "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY

chmod 600 .env
echo "已写入 .env（长度 $(printf '%s' "$VALUE" | wc -c)）"

docker compose up -d --force-recreate backend >/dev/null
sleep 3
echo "健康检查：$(curl -s http://127.0.0.1/healthz)"
docker compose logs --tail=10 backend
