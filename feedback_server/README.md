# BidRedact 质量反馈接收服务

这是一个最小可部署的 HTTPS 复核片段反馈接收服务。客户端默认不上传；用户明确勾选并逐条确认后，才发送 `PERSON / COMPANY / ADDRESS` 的复核结果。上传粒度支持实体哈希、实体、短上下文和完整片段，不会包含完整文档、映射文件或口令。

## 启动

```bash
export REDACT_FEEDBACK_TOKEN="请更换为强随机令牌"
export REDACT_FEEDBACK_DATA_DIR="/var/data/bidredact-feedback"
uvicorn feedback_server.app:app --host 127.0.0.1 --port 8100
```

生产环境请放在 Nginx / Caddy 后面启用 HTTPS，并只保留 `/api/v1/feedback` 的公网入口。

## 客户端配置

把 `feedback_config.example.json` 复制为项目根目录或用户数据目录下的 `feedback_config.json`，并将 `upload_url` 改为实际地址：

```json
{
  "upload_url": "https://feedback.example.com/api/v1/feedback",
  "auth_header": "X-BidRedact-Feedback-Token",
  "auth_token_env": "REDACT_FEEDBACK_TOKEN"
}
```

令牌建议通过客户端启动环境变量 `REDACT_FEEDBACK_TOKEN` 注入；不要把真实令牌写进安装包。
