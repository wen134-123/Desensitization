# BidRedact 阿里云轻量服务器部署

这一套服务将原 Cloudflare Worker 后端迁移到阿里云服务器：

- Cloudflare D1 → SQLite
- Cloudflare R2 → `/data/releases`
- Worker API → FastAPI，保持原 `/api/v1/*` 路径兼容
- HTTPS 证书 → Caddy 自动申请
- 官网 Next.js → 本地静态导出，由 Caddy 直接托管（避免 2GB 内存服务器构建）

## 1. 服务器准备

在阿里云轻量服务器防火墙放行 `80/tcp`、`443/tcp`。建议使用 Ubuntu 22.04+，并先安装 Docker：

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"
```

将项目上传到服务器，例如 `/opt/bidredact`。

## 2. 配置

```bash
cd /opt/bidredact/aliyun-server
cp .env.example .env
openssl rand -hex 32   # 每个 secret 生成一次
```

编辑 `.env`：

- `BIDREACT_DOMAIN`：已解析到服务器 IP 的真实域名
- `FEEDBACK_UPLOAD_TOKEN`：客户端内置的反馈上传令牌（只允许提交）
- `FEEDBACK_EXPORT_TOKEN`：服务端导出令牌（导出/训练集接口，禁止下发客户端）
- `TRAINING_WORKER_TOKEN`：训练/发版 worker 令牌（领取任务、回传模型、发布安装包）
- `TRAINING_JOB_TIMEOUT_HOURS`：训练/发版任务超时回收小时数，默认 6
- `ADMIN_TOKEN`：管理订单/删除反馈等管理接口令牌
- `AUTH_JWT_SECRET`、`AUTH_PEPPER`：登录安全参数
- `RESEND_API_KEY`、`EMAIL_FROM`：邮件服务配置
- `NEXT_PUBLIC_API_BASE_URL`：默认由 `BIDREACT_DOMAIN` 推导为 `https://你的域名`，无需重复填写

域名需要在阿里云 DNS 添加 A 记录指向服务器公网 IP。若域名在 Cloudflare，可临时设为 DNS only，Caddy 能直接申请证书。

## 3. 迁移数据

在本地项目根目录执行：

```bash
./aliyun-server/migrate-from-cloudflare.sh ./aliyun-migration
```

然后把 `aliyun-migration` 上传到服务器。在服务器初始化持久化目录并导入：

```bash
sudo mkdir -p /var/lib/bidredact/releases
sudo chown -R 1000:1000 /var/lib/bidredact
sqlite3 /var/lib/bidredact/bidredact.db < aliyun-migration/bidredact-d1.sql
cp -a aliyun-migration/releases/. /var/lib/bidredact/releases/
```

如果使用 Docker volume，也可先启动一次服务，再通过 `docker compose cp` 导入。

## 4. 启动

先在本地构建官网：

```bash
cd apps/website
NEXT_PUBLIC_API_BASE_URL=https://你的域名 pnpm exec next build
```

上传代码和静态产物：

```bash
rsync -avz --exclude node_modules --exclude .next ./ root@服务器IP:/opt/bidredact/
```

```bash
cd /opt/bidredact/aliyun-server
docker compose up -d --build
curl -fsS https://你的域名/healthz
```

首次启动 Caddy 会自动申请 Let's Encrypt 证书。Caddy 按 API 和页面分路由：

- `/api/v1/*`、`/manifest.json`、`/download/*`、`/healthz` → 后端
- 其余路径 → Next.js 官网

## 5. 客户端和官网配置

官网在 `apps/website` 构建时配置同域 API：

```bash
NEXT_PUBLIC_API_BASE_URL=https://你的域名
```

客户端反馈配置中的 `upload_url` 改为：

```text
https://你的域名/api/v1/feedback
```

客户端更新清单地址改为：

```text
https://你的域名/manifest.json
```

## 6. 管理接口

标记订单已支付：

```bash
curl -X POST "https://你的域名/api/v1/admin/orders/BR-YYYYMMDD-000000/paid" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "X-Payment-Provider: manual" \
  -H "X-Payment-Ref: ALIYUN-ORDER-NO"
```

导出反馈：

```bash
curl -fsS "https://你的域名/api/v1/feedback/export.jsonl" \
  -H "X-BidRedact-Feedback-Token: $FEEDBACK_EXPORT_TOKEN" -o feedback.jsonl
```

## 7. 上线检查

```bash
curl -fsS https://你的域名/healthz
curl -fsS https://你的域名/manifest.json
curl -I https://你的域名/
```

再验证：首页静态资源、注册验证码、登录订单、创建订单、标记支付、下载安装包、客户端检查更新、复核反馈上传。

## 8. 运维：数据库备份与巡检告警

备份脚本 `deploy/backup-db.sh` 使用 SQLite 在线备份 API，服务运行中也能安全备份，默认保留 14 天：

```bash
sudo /opt/bidredact/deploy/backup-db.sh
# 写入 crontab：每天 03:17 备份
17 3 * * * /opt/bidredact/deploy/backup-db.sh >> /var/log/bidredact-backup.log 2>&1
```

巡检脚本 `deploy/watchdog.py` 每 5 分钟检查站点存活、HTTPS 证书剩余天数、磁盘使用率和备份新鲜度，
异常时通过 Resend 邮件告警（收件人取 `.env` 的 `ALERT_EMAIL_TO`，同一异常 6 小时内不重复提醒），恢复后发送恢复通知：

```bash
python3 /opt/bidredact/deploy/watchdog.py
# 写入 crontab
*/5 * * * * /usr/bin/python3 /opt/bidredact/deploy/watchdog.py >> /var/log/bidredact-watchdog.log 2>&1
```

建议同时开启阿里云「云监控 → 站点监控」，对 `https://你的域名/healthz` 做 1 分钟探测，作为脚本之外的兜底。
备份文件位于 `/var/lib/bidredact/backups`，建议定期用 `scp` 拉回本地或同步到对象存储做异地副本。
