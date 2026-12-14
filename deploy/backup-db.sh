#!/usr/bin/env bash
# 遂新脱敏 · 数据库定时备份
#
# 用法（服务器上）：
#   sudo BIDREDACT_COMPOSE_DIR=/opt/bidredact/aliyun-server ./deploy/backup-db.sh
#
# 建议加入 crontab（每天 03:17 执行，保留 14 天）：
#   17 3 * * * /opt/bidredact/deploy/backup-db.sh >> /var/log/bidredact-backup.log 2>&1
#
# 备份文件位置：/var/lib/bidredact/backups/bidredact-<时间戳>.db[.gz]
# 说明：使用 SQLite 在线备份 API，服务运行中也能安全备份，不会出现半写状态。
set -euo pipefail

COMPOSE_DIR="${BIDREDACT_COMPOSE_DIR:-/opt/bidredact/aliyun-server}"
BACKUP_DIR="${BIDREDACT_BACKUP_DIR:-/var/lib/bidredact/backups}"
KEEP_DAYS="${BIDREDACT_BACKUP_KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"

if [ ! -d "$COMPOSE_DIR" ]; then
  echo "[$(date '+%F %T')] 找不到 compose 目录：$COMPOSE_DIR" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
cd "$COMPOSE_DIR"

docker compose exec -T backend python - "$STAMP" <<'PY'
import os
import sqlite3
import sys

stamp = sys.argv[1]
source_path = os.environ.get("BIDREACT_DB_PATH", "/data/bidredact.db")
backup_dir = "/data/backups"
os.makedirs(backup_dir, exist_ok=True)
target_path = os.path.join(backup_dir, f"bidredact-{stamp}.db")

source = sqlite3.connect(source_path)
target = sqlite3.connect(target_path)
try:
    with target:
        source.backup(target)
    check = target.execute("PRAGMA integrity_check").fetchone()[0]
    if check != "ok":
        raise SystemExit(f"备份完整性校验失败：{check}")
finally:
    target.close()
    source.close()
print(target_path)
PY

# 当天备份先保留未压缩副本，隔天压缩，避免压缩时正在写入
find "$BACKUP_DIR" -maxdepth 1 -name 'bidredact-*.db' -mtime +0 -print0 | xargs -0 -r gzip -f
# 清理超过保留天数的压缩包
find "$BACKUP_DIR" -maxdepth 1 -name 'bidredact-*.db.gz' -mtime +"$KEEP_DAYS" -delete

echo "[$(date '+%F %T')] 备份完成：$BACKUP_DIR/bidredact-$STAMP.db"
