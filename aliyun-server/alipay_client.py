"""支付宝支付客户端：RSA2 签名、异步通知验签与收银台链接生成。

仅依赖 cryptography，不引入支付宝官方 SDK，便于在轻量容器中运行。
"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

GATEWAYS = {
    "sandbox": "https://openapi-sandbox.dl.alipaydev.com/gateway.do",
    "production": "https://openapi.alipay.com/gateway.do",
}
CHINA_TZ = timezone(timedelta(hours=8))


class AlipayError(RuntimeError):
    """支付宝业务错误，带 sub_code 便于区分未签约、交易不存在等场景"""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def _load_pem(raw: str, *, private: bool) -> bytes:
    text = raw.strip().replace("\\n", "\n")
    if "BEGIN" in text:
        return text.encode()
    body = "".join(text.split())
    lines = "\n".join(body[index:index + 64] for index in range(0, len(body), 64))
    kinds = ("PRIVATE KEY", "RSA PRIVATE KEY") if private else ("PUBLIC KEY", "RSA PUBLIC KEY")
    for kind in kinds:
        pem = f"-----BEGIN {kind}-----\n{lines}\n-----END {kind}-----\n".encode()
        try:
            if private:
                serialization.load_pem_private_key(pem, password=None)
            else:
                serialization.load_pem_public_key(pem)
        except Exception:
            continue
        return pem
    raise ValueError("支付宝密钥格式无法解析，请检查是否填写了完整的 PEM 或 base64 内容")


def _sign_content(params: dict[str, str], skip: tuple[str, ...]) -> str:
    return "&".join(
        f"{key}={value}"
        for key, value in sorted(params.items())
        if key not in skip and value not in (None, "")
    )


class AlipayClient:
    def __init__(self, app_id: str, private_key: str, public_key: str, env: str = "sandbox") -> None:
        if env not in GATEWAYS:
            env = "sandbox"
        self.app_id = app_id
        self.env = env
        self._private_key = serialization.load_pem_private_key(
            _load_pem(private_key, private=True), password=None
        )
        self._public_key = serialization.load_pem_public_key(
            _load_pem(public_key, private=False)
        )

    @property
    def gateway(self) -> str:
        return GATEWAYS[self.env]

    def sign(self, params: dict[str, str]) -> str:
        content = _sign_content(params, ("sign",))
        signature = self._private_key.sign(content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(signature).decode()

    def verify(self, params: dict[str, str]) -> bool:
        signature = params.get("sign") or ""
        if not signature:
            return False
        content = _sign_content(params, ("sign", "sign_type"))
        try:
            self._public_key.verify(
                base64.b64decode(signature),
                content.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
        except (InvalidSignature, ValueError):
            return False

    def api(self, method: str, biz_content: dict[str, Any], **extra: str) -> dict[str, Any]:
        """调用网关服务端接口（如退款），返回对应响应节点"""
        params: dict[str, str] = {
            "app_id": self.app_id,
            "method": method,
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0",
            "biz_content": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }
        for key, value in extra.items():
            if value:
                params[key] = value
        params["sign"] = self.sign(params)
        response = httpx.post(f"{self.gateway}?charset=utf-8", data=params, timeout=15)
        response.raise_for_status()
        raw = response.content
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            # 网关错误页可能是 GBK 编码
            text = raw.decode("gbk", "replace")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AlipayError(f"网关返回非 JSON 响应：{text[:160]}") from exc
        body = payload.get(f"{method.replace('.', '_')}_response") or {}
        code = body.get("code")
        if code not in (None, "10000"):
            raise AlipayError(
                body.get("sub_msg") or body.get("msg") or "支付宝接口调用失败",
                body.get("sub_code") or str(code or ""),
            )
        return body

    def refund(self, *, order_no: str, amount: str, refund_no: str, reason: str = "") -> dict[str, Any]:
        """原路退款；refund_no 作为 out_request_no，保证同一申请幂等"""
        return self.api("alipay.trade.refund", {
            "out_trade_no": order_no,
            "refund_amount": amount,
            "out_request_no": refund_no,
            "refund_reason": reason or "用户申请退款",
        })

    def pay_url(
        self,
        *,
        order_no: str,
        total_amount: str,
        subject: str,
        notify_url: str,
        return_url: str,
        wap: bool = False,
    ) -> str:
        biz_content = {
            "out_trade_no": order_no,
            "total_amount": total_amount,
            "subject": subject,
            "product_code": "QUICK_WAP_WAY" if wap else "FAST_INSTANT_TRADE_PAY",
        }
        params = {
            "app_id": self.app_id,
            "method": "alipay.trade.wap.pay" if wap else "alipay.trade.page.pay",
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0",
            "notify_url": notify_url,
            "return_url": return_url,
            "biz_content": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }
        params["sign"] = self.sign(params)
        return f"{self.gateway}?{urlencode(params)}"


def client_from_env() -> AlipayClient | None:
    app_id = os.environ.get("ALIPAY_APP_ID", "").strip()
    private_key = os.environ.get("ALIPAY_PRIVATE_KEY", "").strip()
    public_key = os.environ.get("ALIPAY_PUBLIC_KEY", "").strip()
    if not (app_id and private_key and public_key):
        return None
    env = os.environ.get("ALIPAY_ENV", "sandbox").strip().lower()
    return AlipayClient(app_id, private_key, public_key, env)
