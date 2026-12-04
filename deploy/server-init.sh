#!/usr/bin/env bash
# BidRedact 服务器初始化（Ubuntu 24.04 / 阿里云轻量应用服务器 2c2g）
# 用法：sudo bash deploy/server-init.sh
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

if [[ "${EUID}" -ne 0 ]]; then
  echo "请用 root 运行：sudo bash $0" >&2
  exit 1
fi

log() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

log "系统更新与基础工具"
apt-get update -y
apt-get upgrade -y
apt-get install -y curl git unzip build-essential ufw fail2ban \
  python3 python3-venv python3-pip nginx \
  ca-certificates gnupg openssl

log "配置 2G swap（避免构建时 OOM）"
if [[ ! -f /swapfile ]]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
else
  echo "swap 已存在，跳过"
fi
sysctl -w vm.swappiness=10 >/dev/null

log "时区"
timedatectl set-timezone Asia/Shanghai || true

log "防火墙（仅放行 22/80/443）"
ufw --force reset >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw allow 22/tcp >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
ufw status verbose

log "fail2ban（防 SSH 爆破）"
systemctl enable --now fail2ban

log "Node.js 22（Next.js 16 需要 >=20）"
if ! command -v node >/dev/null || [[ "$(node -v | sed 's/^v//' | cut -d. -f1)" -lt 20 ]]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y nodejs
fi
node -v && npm -v

log "MySQL 8（低内存调优）"
if ! command -v mysql >/dev/null; then
  apt-get install -y mysql-server
fi
cat > /etc/mysql/mysql.conf.d/zz-bidredact-lowmem.cnf <<'EOF'
[mysqld]
innodb_buffer_pool_size = 128M
innodb_log_file_size = 32M
performance_schema = OFF
max_connections = 50
skip-name-resolve
EOF
systemctl enable --now mysql
systemctl restart mysql

DB_PASS="$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-24)"
mysql -e "CREATE DATABASE IF NOT EXISTS bidredact CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql -e "CREATE USER IF NOT EXISTS 'bidredact'@'127.0.0.1' IDENTIFIED BY '${DB_PASS}';"
mysql -e "ALTER USER 'bidredact'@'127.0.0.1' IDENTIFIED BY '${DB_PASS}';"
mysql -e "GRANT ALL PRIVILEGES ON bidredact.* TO 'bidredact'@'127.0.0.1';"
mysql -e "FLUSH PRIVILEGES;"

log "目录结构"
mkdir -p /srv/bidredact/{site,api,logs,backup}
chown -R "${SUDO_USER:-root}:www-data" /srv/bidredact

log "写入数据库凭据"
cat > /root/.bidredact-db.cnf <<EOF
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=bidredact
DB_USER=bidredact
DB_PASS=${DB_PASS}
EOF
chmod 600 /root/.bidredact-db.cnf

echo
echo "============================================="
echo "  初始化完成"
echo "============================================="
cat /root/.bidredact-db.cnf
echo
echo "下一步："
echo "  1. 阿里云控制台 → 轻量服务器 → 防火墙，确认放行 22/80/443"
echo "  2. 上传官网静态文件到 /srv/bidredact/site"
echo "  3. 复制 deploy/nginx/bidredact.conf.example 到 /etc/nginx/sites-available/"
echo "  4. 复制 deploy/systemd/bidredact-api.service.example 到 /etc/systemd/system/"
