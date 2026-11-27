# BidRedact Web

BidRedact 官网、邮箱验证码登录、游客下单和订单查询前端，基于 Next.js App Router。

## 本地开发

```bash
pnpm install
pnpm dev
```

默认地址：`http://localhost:3000`。

## 环境变量

创建 `.env.local` 可覆盖后端地址：

```bash
NEXT_PUBLIC_API_BASE_URL=https://bidredact-feedback.correhcj8.workers.dev
```

## 构建

```bash
pnpm build
pnpm start
```

Cloudflare Worker 后端部署与配置见仓库根目录的 `cloudflare/` 与 `docs/WEB_AUTH_ORDERS.md`。
