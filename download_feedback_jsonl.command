#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
OUTPUT="$HOME/Downloads/bidredact-feedback-$(date +%Y%m%d-%H%M%S).jsonl"
BASE_URL="${BIDREACT_EXPORT_URL:-https://39.107.254.246}"
TOKEN="${FEEDBACK_EXPORT_TOKEN:-}"
cd "$ROOT"

if [ -z "$TOKEN" ]; then
  read -r -s -p "请输入服务端 FEEDBACK_EXPORT_TOKEN（不会保存）：" TOKEN
  echo
fi
if [ -z "$TOKEN" ]; then
  echo "缺少 FEEDBACK_EXPORT_TOKEN，已取消。" >&2
  exit 1
fi

curl -fSs -H "X-BidRedact-Feedback-Token: ${TOKEN}" \
  "${BASE_URL}/api/v1/feedback/export.jsonl" -o "$OUTPUT"
echo "已导出：$OUTPUT"
open -R "$OUTPUT" 2>/dev/null || true
