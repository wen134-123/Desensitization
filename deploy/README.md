# 部署步骤（阿里云轻量 · Ubuntu 24.04）

## 1. 初始化服务器

```bash
sudo bash deploy/server-init.sh
```

脚本会做：系统更新、2G swap、ufw 防火墙、fail2ban、Node 22、MySQL 8（低内存调优）、
创建 `bidredact` 库与账号，并把密码写入 `/root/.bidredact-db.cnf`。

同时去阿里云控制台 → 轻量应用服务器 → 防火墙，确认已放行 22 / 80 / 443。
**控制台防火墙和 ufw 是两层，两层都要开。**

## 2. 部署官网

Next.js 走静态导出，不在服务器上构建（2G 内存跑 `next build` 容易 OOM）：

```bash
# 本地
cd apps/website
pnpm build            # 确认 next.config.ts 里 output: 'export'
rsync -avz out/ root@服务器IP:/srv/bidredact/site/
```

## 3. 部署后端

```bash
rsync -avz 后端目录/ root@服务器IP:/srv/bidredact/api/
ssh root@服务器IP
cd /srv/bidredact/api
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

```bash
cp deploy/systemd/bidredact-api.service.example /etc/systemd/system/bidredact-api.service
systemctl daemon-reload
systemctl enable --now bidredact-api
```

## 4. 配置 Nginx

```bash
cp deploy/nginx/bidredact.conf.example /etc/nginx/sites-available/bidredact
ln -sf /etc/nginx/sites-available/bidredact /etc/nginx/sites-enabled/bidredact
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx
```

此时用 `http://服务器IP` 应该能看到官网，`http://服务器IP/api/healthz` 返回 JSON。

## 5. 备案通过后

```bash
# 域名解析到服务器公网 IP（控制台操作）
sed -i 's/server_name _;/server_name www.你的域名.com;/' /etc/nginx/sites-available/bidredact
certbot --nginx -d www.你的域名.com
nginx -t && systemctl reload nginx
```

安装包不要放服务器，走 OSS + CDN：

```bash
ossutil cp dist/BidRedactSetup-1.0.4.exe oss://你的bucket/releases/
```
