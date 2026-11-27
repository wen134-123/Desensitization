# Web 邮箱账号与订单实现

## 用户路径

1. **邮箱验证码登录**
   - 用户输入邮箱，点击获取验证码。
   - 新邮箱创建账号，老邮箱发送登录验证码。
   - 6 位验证码 10 分钟有效，最多尝试 5 次。
   - 服务端只保存验证码 SHA-256 哈希，不保存明文验证码，也不设置密码。
2. **游客下单**
   - 用户不登录，在 `/checkout` 填写接收邮箱并提交订单。
   - 服务端创建 `pending` 订单并发送订单确认邮件。
   - Beta 阶段未接入在线支付；订单由人工确认，不模拟支付成功。
3. **订单关联**
   - 游客登录或注册成功后，按邮箱自动关联历史订单。
   - 已登录用户在 `/account` 查看订单；游客可用“下单邮箱 + 订单号”查询。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/auth/request-code` | 发送邮箱验证码 |
| POST | `/api/v1/auth/verify` | 验证码校验、注册/登录、关联订单 |
| GET | `/api/v1/auth/me` | 查询当前登录用户 |
| POST | `/api/v1/auth/logout` | 退出登录 |
| POST | `/api/v1/orders` | 创建游客或登录用户订单 |
| POST | `/api/v1/orders/lookup` | 用邮箱 + 订单号查询 |
| GET | `/api/v1/orders/mine` | 查询登录账号下的订单 |
| POST | `/api/v1/admin/orders/:orderNo` | 管理员标记支付完成 |

验证码与登录接口使用 `Authorization: Bearer <token>`；Token 是 HMAC-SHA256 签名的 JWT，有效期 14 天。

## Cloudflare 配置

1. 建表：

```bash
cd cloudflare
npx wrangler d1 execute bidredact-feedback --remote --file schema-auth-orders.sql
```

2. 设置密钥：

```bash
npx wrangler secret put AUTH_JWT_SECRET
npx wrangler secret put AUTH_PEPPER
npx wrangler secret put RESEND_API_KEY
npx wrangler secret put EMAIL_FROM
npx wrangler secret put ADMIN_TOKEN
```

推荐值：

- `AUTH_JWT_SECRET`：至少 64 位随机字符串。
- `AUTH_PEPPER`：至少 32 位随机字符串，只用于验证码哈希。
- `RESEND_API_KEY`：Resend API Key。
- `EMAIL_FROM`：已验证域名下的发信地址，例如 `BidRedact <noreply@yourdomain.com>`。
- `ADMIN_TOKEN`：给内部下单确认工具使用的高权限令牌。

3. 部署：

```bash
cd cloudflare
npx wrangler deploy
```

## 邮件域名

使用 Resend 时必须先在 Resend 添加发信域名，并按提示在 Cloudflare DNS 配置 SPF、DKIM 记录。`EMAIL_FROM` 必须使用该已验证域名。

## 支付接入

当前订单只保存 `pending / paid / canceled` 状态，管理员接口用于 Beta 人工确认。正式上线时接入支付网关后：

1. 网关创建 Checkout Session；
2. 用户支付完成；
3. 网关回调验签；
4. 将订单置为 `paid`；
5. 发送下载链接与激活指引。
