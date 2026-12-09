#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
OUTPUT="$HOME/Downloads/bidredact-feedback-$(date +%Y%m%d-%H%M%S).csv"
cd "$ROOT"

TOKEN="$(python3 -c 'import json; print(json.load(open("feedback_config.json"))["auth_token"])')"
open "http://39.107.254.246/api/v1/feedback/export.csv?token=${TOKEN}"
