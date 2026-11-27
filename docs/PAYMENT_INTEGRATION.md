# BidRedact 支付接入方案

## 推荐：分两阶段上线

### Beta 阶段（当前）
1. 用户在 `/checkout` 填写邮箱并创建 `pending` 订单。
2. 你通过支付宝/微信/银行转账收款。
3. 用管理接口把订单标记为已支付：

```bash
curl -X POST "https://bidredact-feedback.correhcj8.workers.dev/api/v1/admin/orders/BR-YYYYMMDD-000000" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "X-Payment-Provider: manual" \
  -H "X-Payment-Ref: manual-receipt-001"
```

4. Worker 会把订单置为 `paid`，记录事件并发送确认邮件。
5. Beta 阶段不要让用户误以为已接入在线支付。

### 正式阶段

## 方案 A：有境内公司资质 — 支付宝 / 微信支付商户号

适合主要面向中国大陆用户。

前置条件：

1. 营业执照、法人信息、对公账户。
2. 支付宝商家中心开通“电脑网站支付”。
3. 微信支付商户平台开通“Native 支付”或“H5 支付”。
4. 备案域名和 HTTPS。
5. 配置异步回调地址，例如：

```text
https://yourdomain.com/api/v1/payments/alipay/webhook
https://yourdomain.com/api/v1/payments/wechat/webhook
```

接入步骤：

1. 商户后台生成应用私钥/公钥或 APIv3 密钥。
2. 把密钥放到 Cloudflare Worker Secrets，不放前端。
3. Worker 创建支付单，保存网关流水号。
4. 用户支付后，网关异步回调。
5. Worker 验签、判断金额与订单号一致，再把 D1 订单置为 `paid`。
6. 发送下载链接与激活指引。
7. 同一笔订单必须幂等，重复回调不能重复发货。

## 方案 B：有海外主体 — Stripe Checkout

适合海外用户或需要快速接 Card 的场景。

前置条件：

1. Stripe 账号。
2. 已验证域名。
3. 可接收 Webhook 的 Worker 域名。

关键 Secrets：

```bash
npx wrangler secret put STRIPE_SECRET_KEY
npx wrangler secret put STRIPE_WEBHOOK_SECRET
```

接入步骤：

1. `POST /api/v1/orders` 创建 D1 订单。
2. Worker 调 Stripe `checkout.sessions.create`：
   - `mode=payment`
   - `success_url=https://yourdomain.com/account?paid=1`
   - `cancel_url=https://yourdomain.com/checkout?canceled=1`
   - `client_reference_id=BR-订单号`
3. 返回 `checkout_url` 给前端。
4. Stripe Webhook 验签。
5. 收到 `checkout.session.completed` 后，用 `client_reference_id` 找订单。
6. 校验金额和币种后置为 `paid`。
7. 发送下载链接与激活指引。

## 方案 C：Paddle / Lemon Squeezy

适合不想处理税务发票、海外收单、退款争议的场景。它们作为 Merchant of Record 代收代缴。

优点：

1. 接入快。
2. 自动处理增值税/销售税。
3. 有托管收银页和 Webhook。

注意：

1. 手续费较高。
2. 需要确认是否支持目标用户常用支付方式。
3. 产品描述、价格、退款政策必须与站内一致。

## 必须遵守的安全规则

1. 前端只创建订单，不允许直接决定订单已支付。
2. Webhook 必须验签。
3. 回调金额、币种、订单号必须和 D1 订单一致。
4. 支付状态更新要幂等。
5. 激活码只能由服务端生成，不能从前端传入。
6. 所有支付日志要能追溯到订单号、网关流水号和事件时间。

## 建议当前选择

如果你已有国内公司资质并希望国内用户付费，选方案 A。
如果你暂时只有海外主体、想最快上线，选方案 B。
如果不想自己处理税务，选方案 C。
