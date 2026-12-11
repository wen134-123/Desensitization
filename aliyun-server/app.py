from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import random
import re
import secrets
import sqlite3
import urllib.request
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.utils import formatdate
from pathlib import Path
from typing import Any, Iterator, Literal
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from alipay_client import AlipayError, client_from_env

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("BIDREACT_DATA_DIR", "/var/lib/bidredact")).resolve()
RELEASE_DIR = Path(os.environ.get("BIDREACT_RELEASE_DIR", str(DATA_DIR / "releases"))).resolve()
DB_PATH = Path(os.environ.get("BIDREACT_DB_PATH", str(DATA_DIR / "bidredact.db"))).resolve()
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

FEEDBACK_TOKEN = os.environ.get("FEEDBACK_TOKEN", "").strip()
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "").strip()
# 上传令牌随客户端分发，只允许提交反馈；导出令牌只保存在服务端，禁止使用上传令牌导出数据
FEEDBACK_UPLOAD_TOKEN = os.environ.get("FEEDBACK_UPLOAD_TOKEN", "").strip()
FEEDBACK_EXPORT_TOKEN = os.environ.get("FEEDBACK_EXPORT_TOKEN", "").strip()
TRAINING_WORKER_TOKEN = os.environ.get("TRAINING_WORKER_TOKEN", "").strip()
TRAINING_JOB_TIMEOUT_HOURS = int(os.environ.get("TRAINING_JOB_TIMEOUT_HOURS", "6"))


def token_matches(presented: str, expected: str) -> bool:
    if not expected or not presented:
        return False
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))
AUTH_JWT_SECRET = os.environ.get("AUTH_JWT_SECRET", "").strip()
AUTH_PEPPER = os.environ.get("AUTH_PEPPER", "").strip()
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
EMAIL_FROM = os.environ.get("EMAIL_FROM", "").strip()
FEEDBACK_RETENTION_DAYS = int(os.environ.get("FEEDBACK_RETENTION_DAYS", "180"))

MAX_FEEDBACK_RECORDS = 2000
MAX_EXPORT_RECORDS = 50000
MAX_BODY_BYTES = 2 * 1024 * 1024
CODE_TTL_SECONDS = 600
SESSION_TTL_SECONDS = 14 * 24 * 60 * 60
MAX_CODE_ATTEMPTS = 5
TRIAL_DAYS = 3
REFUND_WINDOW_DAYS = 7

VALID_DOMAINS = {
    "bidding_finance", "legal", "finance_audit", "trade_cross_border",
    "medical_health", "hr_organization", "intellectual_property", "government_it",
}
VALID_CATEGORIES = {"PERSON", "COMPANY", "ADDRESS"}
VALID_DECISIONS = {"accept", "reject"}
FEEDBACK_CONTEXT_MODES = {"hash", "result", "short", "full"}
# 高风险领域禁止上传原文与上下文，服务端强制降级为 hash 模式
FEEDBACK_HIGH_RISK_DOMAINS = {"legal", "finance_audit", "trade_cross_border", "medical_health"}
USER_FEEDBACK_CATEGORY_LABELS = {"suggestion": "功能建议", "bug": "问题反馈", "other": "其他"}
# 订阅制套餐：单/双设备 × 4 档时长；amount_cents 为占位测试价（单位：分）
PLANS = {
    "single_1m": {"label": "单设备 · 1个月", "amount_cents": 1, "devices": 1, "days": 30},
    "single_3m": {"label": "单设备 · 3个月", "amount_cents": 3, "devices": 1, "days": 90},
    "single_6m": {"label": "单设备 · 半年", "amount_cents": 5, "devices": 1, "days": 180},
    "single_12m": {"label": "单设备 · 1年", "amount_cents": 9, "devices": 1, "days": 365},
    "dual_1m": {"label": "双设备 · 1个月", "amount_cents": 2, "devices": 2, "days": 30},
    "dual_3m": {"label": "双设备 · 3个月", "amount_cents": 5, "devices": 2, "days": 90},
    "dual_6m": {"label": "双设备 · 半年", "amount_cents": 9, "devices": 2, "days": 180},
    "dual_12m": {"label": "双设备 · 1年", "amount_cents": 16, "devices": 2, "days": 365},
}
# 历史买断订单：保留永久授权，不再作为可售套餐
LEGACY_PLANS = {
    "single": {"label": "单设备版（买断）", "devices": 1, "days": 0},
    "dual": {"label": "双设备版（买断）", "devices": 2, "days": 0},
}


def plan_meta(plan_key: str) -> dict[str, Any]:
    return PLANS.get(plan_key) or LEGACY_PLANS.get(plan_key) or {}


def plan_label(plan_key: str) -> str:
    return plan_meta(plan_key).get("label", plan_key)
CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-BidRedact-Feedback-Token",
    "Access-Control-Max-Age": "86400",
}

LOGGER = logging.getLogger("bidredact")
logging.basicConfig(level=LOG_LEVEL)

try:
    ALIPAY_CLIENT = client_from_env()
except Exception as exc:  # 密钥配置错误不应阻塞其他接口
    LOGGER.error("支付宝配置无效：%s", exc)
    ALIPAY_CLIENT = None

LICENSE_APP_ID = "bid-redact"
LICENSE_VERSION = 1
# 买断制没有到期时间，但客户端只接受可解析的时间，故签远期时间表示永久
LICENSE_PERMANENT_EXPIRES = "2099-12-31T23:59:59+00:00"
LICENSE_SERVER_URL = (os.environ.get("SITE_BASE_URL") or "").strip().rstrip("/")
LICENSE_SIGN_KEY = None


class DeviceLimitExceeded(Exception):
    """激活设备数超限，用于事务内回滚"""


_license_key_raw = os.environ.get("LICENSE_PRIVATE_KEY", "").strip()
if _license_key_raw:
    try:
        _pem = _license_key_raw.replace("\\n", "\n")
        if "BEGIN" not in _pem:
            _pem = base64.b64decode(_pem).decode("utf-8")
        _key_obj = serialization.load_pem_private_key(_pem.encode("utf-8"), password=None)
        if not isinstance(_key_obj, Ed25519PrivateKey):
            raise ValueError("LICENSE_PRIVATE_KEY 必须是 Ed25519 私钥")
        # 配对自检：与随容器分发的公钥必须匹配，避免用户激活时才失败
        _pub_path = ROOT / "license_public_key.pem"
        if _pub_path.exists():
            _probe = _key_obj.sign(b"pairing-check")
            serialization.load_pem_public_key(_pub_path.read_bytes()).verify(_probe, b"pairing-check")
        LICENSE_SIGN_KEY = _key_obj
    except Exception as exc:
        LOGGER.error("授权签发私钥无效：%s", exc)
        LICENSE_SIGN_KEY = None


def canonical_license_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def issue_license(order: sqlite3.Row, machine: str, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
    if LICENSE_SIGN_KEY is None:
        raise HTTPException(status_code=503, detail="授权签发未配置，请联系支持邮箱")
    payload = {
        "app": LICENSE_APP_ID,
        "version": LICENSE_VERSION,
        "machine": machine,
        "plan": plan_label(order["plan"]),
        "customer": order["email"],
        "license_id": order["order_no"],
        "issued_at": now_iso(),
        "expires_at": LICENSE_PERMANENT_EXPIRES,
        "server": LICENSE_SERVER_URL,
    }
    # 订阅订单：按订阅记录签发真实到期时间，并关闭宽限期
    subscription = ensure_subscription(connection, order) if connection is not None else None
    if subscription is not None:
        expires_at = subscription["expires_at"]
        if connection is not None:
            # 同一邮箱的续费订单会叠加到期时间；只叠加仍然有效的订阅（已退款作废的订单不计入）
            latest = connection.execute(
                """SELECT MAX(s.expires_at) AS latest FROM subscriptions s
                   JOIN orders o ON o.order_no = s.order_no
                   WHERE s.email = ? COLLATE NOCASE AND o.status = 'paid'
                     AND EXISTS (
                       SELECT 1 FROM activations a
                       JOIN activation_codes c ON c.order_no = a.order_no AND c.code = a.activation_code
                       WHERE a.order_no = s.order_no AND c.revoked_at IS NULL
                     )""",
                (order["email"],),
            ).fetchone()
            latest_expires = parse_iso(latest["latest"]) if latest is not None else None
            current_expires = parse_iso(expires_at)
            if latest_expires is not None and (current_expires is None or latest_expires > current_expires):
                expires_at = latest["latest"]
        payload["expires_at"] = expires_at
        payload["duration_days"] = int(subscription["duration_days"])
        payload["bonus_days"] = int(subscription["bonus_days"])
        payload["grace_days"] = 0
    signature = LICENSE_SIGN_KEY.sign(canonical_license_bytes(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def issue_expired_license(order: sqlite3.Row, machine: str) -> dict[str, Any]:
    """激活码已退款作废时签发已过期许可证，让客户端立即失效"""
    if LICENSE_SIGN_KEY is None:
        raise HTTPException(status_code=503, detail="授权签发未配置，请联系支持邮箱")
    expired_at = (datetime.now(timezone.utc) - timedelta(seconds=5)).replace(microsecond=0)
    payload = {
        "app": LICENSE_APP_ID,
        "version": LICENSE_VERSION,
        "machine": machine,
        "plan": plan_label(order["plan"]),
        "customer": order["email"],
        "license_id": order["order_no"],
        "issued_at": now_iso(),
        "expires_at": expired_at.isoformat().replace("+00:00", "Z"),
        "server": LICENSE_SERVER_URL,
        "grace_days": 0,
        "revoked": True,
    }
    signature = LICENSE_SIGN_KEY.sign(canonical_license_bytes(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def issue_trial_license(trial: sqlite3.Row, machine: str) -> dict[str, Any]:
    """试用许可证：从激活时刻起 TRIAL_DAYS 天到期"""
    if LICENSE_SIGN_KEY is None:
        raise HTTPException(status_code=503, detail="授权签发未配置，请联系支持邮箱")
    base = trial["activated_at"] or now_iso()
    payload = {
        "app": LICENSE_APP_ID,
        "version": LICENSE_VERSION,
        "machine": machine,
        "plan": "试用版",
        "customer": trial["email"],
        "license_id": trial["code"],
        "issued_at": now_iso(),
        "expires_at": trial["expires_at"] or trial_expires_at(base, TRIAL_DAYS),
        "server": LICENSE_SERVER_URL,
        "grace_days": 0,
    }
    signature = LICENSE_SIGN_KEY.sign(canonical_license_bytes(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def iso_after(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def trial_bonus_days(connection: sqlite3.Connection, email: str, now: datetime) -> int:
    """试用期内购买：把试用实际剩余天数叠加到订阅时长上"""
    trial = connection.execute(
        "SELECT expires_at FROM trial_requests WHERE email = ? COLLATE NOCASE ORDER BY created_at DESC LIMIT 1",
        (email,),
    ).fetchone()
    expires = parse_iso(trial["expires_at"]) if trial is not None else None
    if expires is None or expires <= now:
        return 0
    return max(0, math.ceil((expires - now).total_seconds() / 86400))


def ensure_subscription(connection: sqlite3.Connection, order: sqlite3.Row) -> sqlite3.Row | None:
    """首次激活时固化订阅到期时间：续费叠加原到期时间，试用剩余天数一次性叠加"""
    meta = PLANS.get(order["plan"])
    if not meta or not meta.get("days"):
        return None  # 买断老订单保持永久授权
    existing = connection.execute(
        "SELECT * FROM subscriptions WHERE order_no = ?", (order["order_no"],)
    ).fetchone()
    if existing is not None:
        return existing
    now = datetime.now(timezone.utc)
    base = now
    previous = connection.execute(
        """SELECT MAX(s.expires_at) AS latest FROM subscriptions s
           JOIN orders o ON o.order_no = s.order_no
           WHERE s.email = ? COLLATE NOCASE AND o.status = 'paid'
             AND EXISTS (
               SELECT 1 FROM activations a
               JOIN activation_codes c ON c.order_no = a.order_no AND c.code = a.activation_code
               WHERE a.order_no = s.order_no AND c.revoked_at IS NULL
             )""",
        (order["email"],),
    ).fetchone()
    previous_expires = parse_iso(previous["latest"]) if previous is not None else None
    if previous_expires is not None and previous_expires > base:
        base = previous_expires
    # 试用赠送只叠加一次，避免试用期内重复下单重复获赠；已退款作废的订单不算已赠送
    credited = connection.execute(
        """SELECT 1 FROM subscriptions s
           JOIN orders o ON o.order_no = s.order_no
           WHERE s.email = ? COLLATE NOCASE AND s.bonus_days > 0 AND o.status = 'paid'
             AND EXISTS (
               SELECT 1 FROM activations a
               JOIN activation_codes c ON c.order_no = a.order_no AND c.code = a.activation_code
               WHERE a.order_no = s.order_no AND c.revoked_at IS NULL
             )
           LIMIT 1""",
        (order["email"],),
    ).fetchone()
    bonus = 0 if credited is not None else trial_bonus_days(connection, order["email"], now)
    expires = base + timedelta(days=int(meta["days"]) + bonus)
    timestamp = now_iso()
    try:
        with connection:
            connection.execute(
                """INSERT INTO subscriptions
                   (id, order_id, order_no, user_id, email, plan, duration_days, bonus_days, starts_at, expires_at, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), order["id"], order["order_no"], order["user_id"], order["email"],
                 order["plan"], int(meta["days"]), bonus,
                 base.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                 expires.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                 timestamp, timestamp),
            )
    except sqlite3.IntegrityError:
        pass  # 并发激活同一订单，读取已写入的记录
    return connection.execute(
        "SELECT * FROM subscriptions WHERE order_no = ?", (order["order_no"],)
    ).fetchone()


def connect_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def migrate_activation_codes(connection: sqlite3.Connection) -> None:
    """历史订单补码：双设备订单拆分为多个独立激活码"""
    orders = connection.execute(
        "SELECT * FROM orders WHERE status = 'paid' AND activation_code IS NOT NULL AND activation_code != ''"
    ).fetchall()
    for order in orders:
        if connection.execute(
            "SELECT 1 FROM activation_codes WHERE order_no = ? LIMIT 1", (order["order_no"],)
        ).fetchone():
            continue
        devices = max(1, int(plan_meta(order["plan"]).get("devices", 1)))
        used = connection.execute(
            "SELECT COUNT(*) AS total FROM activations WHERE order_no = ?", (order["order_no"],)
        ).fetchone()["total"]
        created_at = order["paid_at"] or order["created_at"] or now_iso()
        # 已用满的历史订单保留单码多设备；未用满的拆成一个码一台设备
        first_limit = devices if used >= devices else 1
        connection.execute(
            "INSERT INTO activation_codes (id, order_no, code, slot, device_limit, created_at) VALUES (?, ?, ?, 1, ?, ?)",
            (str(uuid.uuid4()), order["order_no"], order["activation_code"], first_limit, created_at),
        )
        if used >= devices:
            continue
        for slot in range(2, devices + 1):
            for _ in range(10):
                code = new_activation_code()
                if connection.execute("SELECT 1 FROM activation_codes WHERE code = ?", (code,)).fetchone() is None:
                    connection.execute(
                        "INSERT INTO activation_codes (id, order_no, code, slot, device_limit, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                        (str(uuid.uuid4()), order["order_no"], code, slot, created_at),
                    )
                    break


def fix_legacy_invoice_amounts(connection: sqlite3.Connection) -> None:
    """修正历史整单发票：金额超过已激活激活码对应金额时作废，允许按新规则重开"""
    invoices = connection.execute(
        "SELECT * FROM invoices WHERE activation_code IS NULL AND status IN ('pending', 'issued')"
    ).fetchall()
    for invoice in invoices:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (invoice["order_no"],)).fetchone()
        if order is None:
            continue
        state = invoice_state(connection, order)
        if invoice["amount_cents"] > state["invoiceable_cents"]:
            connection.execute(
                "UPDATE invoices SET status = 'rejected', reject_reason = ?, updated_at = ? WHERE id = ?",
                ("开票金额与已激活激活码数量不一致，请重新申请开票", now_iso(), invoice["id"]),
            )


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    connection = connect_db()
    try:
        for schema_file in ("schema.sql", "schema-auth-orders.sql", "schema-feedback-privacy.sql"):
            connection.executescript((ROOT / schema_file).read_text(encoding="utf-8"))
        invoice_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(invoices)").fetchall()
        }
        for column, ddl in (("reject_reason", "TEXT"), ("reject_count", "INTEGER NOT NULL DEFAULT 0"),
                            ("activation_code", "TEXT"), ("slot", "INTEGER")):
            if invoice_columns and column not in invoice_columns:
                connection.execute(f"ALTER TABLE invoices ADD COLUMN {column} {ddl}")
        # 历史驳回记录按已驳回一次处理，保证仍可重新提交一次
        connection.execute(
            "UPDATE invoices SET reject_count = 1 WHERE status = 'rejected' AND reject_count = 0"
        )
        refund_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(refund_requests)").fetchall()
        }
        for column, ddl in (("activation_code", "TEXT"), ("slot", "INTEGER")):
            if refund_columns and column not in refund_columns:
                connection.execute(f"ALTER TABLE refund_requests ADD COLUMN {column} {ddl}")
        code_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(activation_codes)").fetchall()
        }
        for column in ("revoked_at", "refund_no"):
            if code_columns and column not in code_columns:
                connection.execute(f"ALTER TABLE activation_codes ADD COLUMN {column} TEXT")
        user_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        for column in ("invoice_seen_at", "feedback_seen_at"):
            if user_columns and column not in user_columns:
                connection.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT")
        feedback_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(feedback_submissions)").fetchall()
        }
        for column, ddl in (
            ("review_status", "TEXT NOT NULL DEFAULT 'pending'"),
            ("reviewed_at", "TEXT"),
            ("reviewed_note", "TEXT"),
            ("training_job_no", "TEXT"),
        ):
            if feedback_columns and column not in feedback_columns:
                connection.execute(f"ALTER TABLE feedback_submissions ADD COLUMN {column} {ddl}")
        training_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(training_jobs)").fetchall()
        }
        for column, ddl in (
            ("gate_status", "TEXT NOT NULL DEFAULT 'pending'"),
            ("gate_report", "TEXT"),
            ("artifact_key", "TEXT"),
        ):
            if training_columns and column not in training_columns:
                connection.execute(f"ALTER TABLE training_jobs ADD COLUMN {column} {ddl}")
        connection.execute("DROP INDEX IF EXISTS idx_invoices_order")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_invoices_order_code "
            "ON invoices(order_no, activation_code) WHERE activation_code IS NOT NULL"
        )
        connection.execute("DROP INDEX IF EXISTS idx_refund_requests_order")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_refund_requests_order_code "
            "ON refund_requests(order_no, activation_code) WHERE activation_code IS NOT NULL"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_refund_requests_order_full "
            "ON refund_requests(order_no) WHERE activation_code IS NULL"
        )
        with connection:
            migrate_activation_codes(connection)
            migrate_trial_expiries(connection)
            fix_legacy_invoice_amounts(connection)
    finally:
        connection.close()


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def hmac_sign(value: str, secret: str) -> str:
    return b64url(hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).digest())


def create_token(user: sqlite3.Row) -> str:
    issued_at = int(datetime.now(timezone.utc).timestamp())
    header = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = b64url(json.dumps({
        "sub": user["id"],
        "email": user["email"].lower(),
        "iat": issued_at,
        "exp": issued_at + SESSION_TTL_SECONDS,
    }, separators=(",", ":")).encode())
    signature = hmac_sign(f"{header}.{payload}", AUTH_JWT_SECRET)
    return f"{header}.{payload}.{signature}"


def bearer_token(authorization: str) -> str:
    return authorization[7:] if authorization.startswith("Bearer ") else ""


def read_session(authorization: str) -> dict[str, Any] | None:
    token = bearer_token(authorization)
    if not token or not AUTH_JWT_SECRET:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header, payload, signature = parts
    expected = hmac_sign(f"{header}.{payload}", AUTH_JWT_SECRET)
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        claims = json.loads(b64url_decode(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if not claims.get("sub") or not claims.get("email") or claims.get("exp", 0) * 1000 < int(datetime.now(timezone.utc).timestamp() * 1000):
        return None
    return {"user_id": str(claims["sub"]), "email": str(claims["email"]).lower()}


def normalize_email(value: Any) -> str:
    return str(value or "").strip()[:254].lower()


def is_valid_email(value: str) -> bool:
    return re.fullmatch(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$", value) is not None


def compact(value: Any, max_length: int = 255) -> str:
    return str(value or "").strip()[:max_length]


async def send_email(to: str, subject: str, content: str) -> None:
    if not RESEND_API_KEY or not EMAIL_FROM:
        raise RuntimeError("email provider not configured")
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
            json={"from": EMAIL_FROM, "to": to, "subject": subject, "text": content},
        )
    if response.status_code >= 400:
        raise RuntimeError(f"email provider error {response.status_code}: {response.text[:200]}")


def order_email_content(order: sqlite3.Row) -> str:
    if order["status"] == "paid":
        first = "支付确认成功。"
    else:
        first = "订单已创建。"
    lines = [
        first,
        "",
        f"订单号：{order['order_no']}",
        f"产品：{plan_label(order['plan'])}",
        f"金额：¥{order['amount_cents'] / 100:.2f}",
    ]
    if order["status"] == "paid":
        codes: list[str] = []
        connection = connect_db()
        try:
            codes = [
                row["code"]
                for row in connection.execute(
                    "SELECT code FROM activation_codes WHERE order_no = ? ORDER BY slot", (order["order_no"],)
                ).fetchall()
            ]
        finally:
            connection.close()
        if not codes and order["activation_code"]:
            codes = [order["activation_code"]]
        if len(codes) == 1:
            lines.append(f"激活码：{codes[0]}")
        elif codes:
            lines.append("激活码：")
            lines.extend(f"  {index}. {code}" for index, code in enumerate(codes, 1))
    lines.extend([
        "下载链接与激活指引请在登录后查看订单。",
        "如非本人下单，请忽略本邮件。",
    ])
    return "\n".join(lines)


def allocate_amount_cents(total: int, slot: int, slots: int) -> int:
    """把订单金额按设备槽位分摊，保证各槽位之和等于订单总额"""
    if slots <= 0:
        return total
    base, remainder = divmod(total, slots)
    return base + (1 if slot <= remainder else 0)


def order_activation_codes(connection: sqlite3.Connection, order: sqlite3.Row) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM activation_codes WHERE order_no = ? ORDER BY slot", (order["order_no"],)
    ).fetchall()
    if not rows:
        if not order["activation_code"]:
            return []
        rows = [{
            "code": order["activation_code"],
            "slot": 1,
            "device_limit": max(1, int(plan_meta(order["plan"]).get("devices", 1))),
            "revoked_at": None,
            "refund_no": None,
        }]
    total_slots = len(rows)
    result = []
    for row in rows:
        activated = connection.execute(
            "SELECT COUNT(*) AS total FROM activations WHERE order_no = ? AND activation_code = ?",
            (order["order_no"], row["code"]),
        ).fetchone()["total"]
        result.append({
            "code": row["code"],
            "slot": row["slot"],
            "device_limit": row["device_limit"],
            "activated_devices": activated,
            "amount_cents": allocate_amount_cents(order["amount_cents"], row["slot"], total_slots),
            "refunded": bool(row["revoked_at"]),
            "refund_no": row["refund_no"],
        })
    return result


def public_order(order: sqlite3.Row, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
    own_connection = connection is None
    connection = connection or connect_db()
    try:
        codes = order_activation_codes(connection, order)
    finally:
        if own_connection:
            connection.close()
    active_code = next((item["code"] for item in codes if not item["refunded"]), None)
    return {
        "order_no": order["order_no"],
        "email": order["email"],
        "plan": order["plan"],
        "amount_cents": order["amount_cents"],
        "currency": order["currency"],
        "status": order["status"],
        "created_at": order["created_at"],
        "paid_at": order["paid_at"],
        "activation_code": active_code or (codes[0]["code"] if codes else order["activation_code"]),
        "activation_codes": codes,
    }


def invoice_state(connection: sqlite3.Connection, order: sqlite3.Row) -> dict[str, Any]:
    """按已激活的激活码计算可开票金额与剩余可开票金额"""
    codes = order_activation_codes(connection, order)
    invoiceable = sum(
        item["amount_cents"] for item in codes
        if item["activated_devices"] > 0 and not item["refunded"]
    )
    invoiced = connection.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM invoices WHERE order_no = ? AND status IN ('pending', 'issued')",
        (order["order_no"],),
    ).fetchone()["total"]
    pending = connection.execute(
        "SELECT 1 FROM invoices WHERE order_no = ? AND status = 'pending' LIMIT 1", (order["order_no"],)
    ).fetchone()
    return {
        "invoiceable_cents": invoiceable,
        "invoiced_cents": invoiced,
        "invoice_remaining_cents": max(0, invoiceable - invoiced),
        "has_pending_invoice": pending is not None,
    }


def order_state(connection: sqlite3.Connection, order_no: str) -> dict[str, Any]:
    """订单的激活与退款附加状态"""
    devices = connection.execute(
        "SELECT COUNT(DISTINCT machine_id) AS total FROM activations WHERE order_no = ?", (order_no,)
    ).fetchone()["total"]
    last_activation = connection.execute(
        "SELECT MAX(created_at) AS last_at FROM activations WHERE order_no = ?", (order_no,)
    ).fetchone()["last_at"]
    refund = connection.execute(
        "SELECT status, refund_no, reason, handled_note, created_at FROM refund_requests "
        "WHERE order_no = ? ORDER BY created_at DESC LIMIT 1", (order_no,)
    ).fetchone()
    refund_rows = connection.execute(
        "SELECT * FROM refund_requests WHERE order_no = ? ORDER BY created_at DESC", (order_no,)
    ).fetchall()
    result = {
        "activated_devices": devices,
        "last_activated_at": last_activation,
        "refund_status": refund["status"] if refund else None,
        "refund_no": refund["refund_no"] if refund else None,
        "refund_reason": refund["reason"] if refund else None,
        "refund_note": refund["handled_note"] if refund else None,
        "refund_created_at": refund["created_at"] if refund else None,
        "refunds": [public_refund(item) for item in refund_rows],
        "invoices": [
            public_invoice(item) for item in connection.execute(
                "SELECT * FROM invoices WHERE order_no = ? ORDER BY created_at DESC", (order_no,)
            ).fetchall()
        ],
    }
    order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (order_no,)).fetchone()
    if order is not None:
        result.update(invoice_state(connection, order))
    return result


def has_pending_refund(connection: sqlite3.Connection, order_no: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM refund_requests WHERE order_no = ? AND status = 'pending'", (order_no,)
    ).fetchone()
    return row is not None


def public_refund(refund: sqlite3.Row) -> dict[str, Any]:
    return {
        "refund_no": refund["refund_no"],
        "order_no": refund["order_no"],
        "activation_code": refund["activation_code"],
        "slot": refund["slot"],
        "email": refund["email"],
        "amount_cents": refund["amount_cents"],
        "reason": refund["reason"],
        "status": refund["status"],
        "handled_note": refund["handled_note"],
        "created_at": refund["created_at"],
        "handled_at": refund["handled_at"],
    }


def public_invoice(invoice: sqlite3.Row) -> dict[str, Any]:
    return {
        "invoice_no": invoice["invoice_no"],
        "order_no": invoice["order_no"],
        "activation_code": invoice["activation_code"],
        "slot": invoice["slot"],
        "email": invoice["email"],
        "amount_cents": invoice["amount_cents"],
        "currency": invoice["currency"],
        "title_type": invoice["title_type"],
        "title": invoice["title"],
        "taxpayer_id": invoice["taxpayer_id"],
        "receive_email": invoice["receive_email"],
        "phone": invoice["phone"],
        "status": invoice["status"],
        "invoice_number": invoice["invoice_number"],
        "invoice_url": invoice["invoice_url"],
        "reject_reason": invoice["reject_reason"],
        "reject_count": invoice["reject_count"],
        "created_at": invoice["created_at"],
        "issued_at": invoice["issued_at"],
    }


def public_trial(trial: sqlite3.Row) -> dict[str, Any]:
    activated = trial["status"] == "activated"
    days_left = trial_days_left(trial["expires_at"]) if activated else 0
    return {
        "status": trial["status"],
        "plan": trial["plan"],
        "duration_days": trial["duration_days"],
        "code": trial["code"],
        "expires_at": trial["expires_at"],
        "created_at": trial["created_at"],
        "issued_at": trial["issued_at"],
        "days_left": days_left,
        "message": (
            (f"试用已激活，剩余 {days_left} 天" if days_left > 0 else "试用已到期")
            if activated
            else "试用激活码已发放，激活后开始计算试用期"
        ),
    }


def public_user_feedback(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "feedback_no": row["feedback_no"],
        "email": row["email"],
        "category": row["category"],
        "category_label": USER_FEEDBACK_CATEGORY_LABELS.get(row["category"], row["category"]),
        "content": row["content"],
        "contact": row["contact"] or "",
        "app_version": row["app_version"] or "",
        "status": row["status"],
        "admin_note": row["admin_note"] or "",
        "created_at": row["created_at"],
        "handled_at": row["handled_at"],
    }


def trial_days_left(expires_at: str | None) -> int:
    if not expires_at:
        return 0
    try:
        expires = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
    except ValueError:
        return 0
    seconds = (expires - datetime.now(timezone.utc)).total_seconds()
    return max(0, math.ceil(seconds / 86400))


def new_trial_code() -> str:
    return f"TRIAL-{uuid.uuid4().hex[:10].upper()}"


ACTIVATION_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def new_activation_code() -> str:
    """生成 License 激活码：SX-XXXX-XXXX-XXXX，去掉 0/O/1/I 等易混字符"""
    body = "".join(secrets.choice(ACTIVATION_ALPHABET) for _ in range(12))
    return f"SX-{body[:4]}-{body[4:8]}-{body[8:]}"


def trial_expires_at(timestamp: str, days: int = TRIAL_DAYS) -> str:
    issued = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return (issued + timedelta(days=days)).astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ensure_trial(connection: sqlite3.Connection, user_id: str, email: str, timestamp: str) -> sqlite3.Row:
    """注册或登录后发放试用激活码；试用期从客户端激活时开始计算"""
    trial = connection.execute(
        "SELECT * FROM trial_requests WHERE user_id = ? OR email = ? ORDER BY created_at DESC LIMIT 1",
        (user_id, email),
    ).fetchone()
    if trial and trial["status"] != "pending":
        return trial
    if trial:
        connection.execute(
            """UPDATE trial_requests SET status = 'issued', code = COALESCE(code, ?), duration_days = ?,
               issued_at = COALESCE(issued_at, ?) WHERE id = ?""",
            (new_trial_code(), TRIAL_DAYS, timestamp, trial["id"]),
        )
        return connection.execute("SELECT * FROM trial_requests WHERE id = ?", (trial["id"],)).fetchone()
    trial_id = str(uuid.uuid4())
    connection.execute(
        """INSERT INTO trial_requests
           (id, user_id, email, code, status, plan, duration_days, created_at, issued_at, expires_at)
           VALUES (?, ?, ?, ?, 'issued', 'trial', ?, ?, ?, NULL)""",
        (trial_id, user_id, email, new_trial_code(), TRIAL_DAYS, timestamp, timestamp),
    )
    return connection.execute("SELECT * FROM trial_requests WHERE id = ?", (trial_id,)).fetchone()


def migrate_trial_expiries(connection: sqlite3.Connection) -> None:
    """试用期改为从激活时间开始：把旧的“申请时间 + 3 天”到期时间改为“激活时间 + 3 天”"""
    rows = connection.execute(
        "SELECT * FROM trial_requests WHERE activated_at IS NOT NULL"
    ).fetchall()
    for trial in rows:
        days = int(trial["duration_days"] or TRIAL_DAYS)
        try:
            old_expires = trial_expires_at(trial["created_at"], days)
            new_expires = trial_expires_at(trial["activated_at"], days)
        except (TypeError, ValueError):
            continue
        if not trial["expires_at"] or trial["expires_at"] == old_expires:
            connection.execute(
                "UPDATE trial_requests SET status = 'activated', expires_at = ? WHERE id = ?",
                (new_expires, trial["id"]),
            )


class FeedbackRecord(BaseModel):
    category: str = Field(default="", max_length=40)
    entity: str = Field(default="", max_length=200)
    decision: str = Field(default="", max_length=20)
    context: str = Field(default="", max_length=500)
    occurrence_id: str = Field(default="", max_length=200)


class FeedbackPayload(BaseModel):
    schema_version: Literal[1]
    submission_id: str = Field(min_length=8, max_length=64)
    app_version: str = Field(default="", max_length=40)
    model_version: str = Field(default="", max_length=80)
    filter_version: str = Field(default="", max_length=80)
    platform: str = Field(default="", max_length=40)
    domain: str = Field(max_length=60)
    context_mode: str = Field(max_length=20)
    records: list[FeedbackRecord]
    submitted_at: str = Field(default="", max_length=40)


class FeedbackReviewRequest(BaseModel):
    status: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=500)


class TrainingJobStatusRequest(BaseModel):
    status: Literal["completed", "failed"]
    note: str = Field(default="", max_length=2000)
    model_output: str = Field(default="", max_length=500)
    metrics: str = Field(default="", max_length=2000)
    sample_count: int | None = Field(default=None, ge=0)
    gate_status: Literal["passed", "failed", "skipped"] = "skipped"
    gate_report: str = Field(default="", max_length=2000)


class ReleaseRequest(BaseModel):
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    notes: str = Field(default="", max_length=1000)


class ReleaseFailRequest(BaseModel):
    note: str = Field(default="", max_length=2000)


class CodeRequest(BaseModel):
    email: str


class VerifyRequest(BaseModel):
    email: str
    code: str


class OrderRequest(BaseModel):
    plan: str = Field(default="", max_length=20)
    email: str = Field(default="", max_length=254)
    note: str = Field(default="", max_length=500)
    agree: bool = False
    force_new: bool = False


class LookupRequest(BaseModel):
    email: str
    order_no: str = Field(max_length=40)


class PayRequest(BaseModel):
    email: str = Field(default="", max_length=254)
    channel: Literal["pc", "wap"] | None = None


class RepurchaseRequest(BaseModel):
    email: str = Field(default="", max_length=254)


class ActivationRequest(BaseModel):
    code: str = Field(default="", max_length=40)
    machine_id: str = Field(default="", max_length=120)
    version: str = Field(default="", max_length=40)


class ClientActivateRequest(BaseModel):
    code: str = Field(default="", max_length=40)
    machine_code: str = Field(default="", max_length=120)
    app_version: str = Field(default="", max_length=40)


class HeartbeatRequest(BaseModel):
    license_id: str = Field(default="", max_length=40)
    machine_code: str = Field(default="", max_length=120)
    app_version: str = Field(default="", max_length=40)


class RefundRequestPayload(BaseModel):
    order_no: str = Field(default="", max_length=40)
    activation_code: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=254)
    reason: str = Field(default="", max_length=500)


class RefundDecision(BaseModel):
    status: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=300)


class InvoiceRequest(BaseModel):
    order_no: str = Field(max_length=40)
    activation_code: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=254)
    title_type: str = Field(default="company", max_length=20)
    title: str = Field(min_length=1, max_length=200)
    taxpayer_id: str = Field(default="", max_length=40)
    receive_email: str = Field(default="", max_length=254)
    phone: str = Field(default="", max_length=40)
    remark: str = Field(default="", max_length=300)
    agree: bool = False


class InvoiceCancelRequest(BaseModel):
    email: str = Field(default="", max_length=254)


class UserFeedbackRequest(BaseModel):
    category: Literal["suggestion", "bug", "other"] = "suggestion"
    content: str = Field(min_length=5, max_length=2000)
    contact: str = Field(default="", max_length=100)
    app_version: str = Field(default="", max_length=40)


class AdminUserFeedbackRequest(BaseModel):
    status: Literal["new", "handled"] = "handled"
    admin_note: str = Field(default="", max_length=500)


class AdminInvoiceRequest(BaseModel):
    status: Literal["pending", "issued", "rejected"]
    invoice_number: str = Field(default="", max_length=80)
    invoice_url: str = Field(default="", max_length=500)
    provider: str = Field(default="", max_length=60)
    note: str = Field(default="", max_length=300)


class AdminTrialRequest(BaseModel):
    status: Literal["pending", "issued", "activated", "rejected"]
    code: str = Field(default="", max_length=60)
    duration_days: int = Field(default=3, ge=1, le=30)
    expires_at: str = Field(default="", max_length=40)


class AdminOrderRefundRequest(BaseModel):
    activation_code: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=300)
    revoke_codes: bool = True


def require_feedback_token(
    x_bidredact_feedback_token: str = Header(default="", alias="X-BidRedact-Feedback-Token"),
) -> bool:
    if not FEEDBACK_UPLOAD_TOKEN:
        raise HTTPException(status_code=503, detail="FEEDBACK_UPLOAD_TOKEN is not configured")
    if not token_matches(x_bidredact_feedback_token, FEEDBACK_UPLOAD_TOKEN):
        raise HTTPException(status_code=401, detail="invalid feedback token")
    return True


def require_admin_token(authorization: str = Header(default="")) -> None:
    if not ADMIN_TOKEN or not token_matches(authorization, f"Bearer {ADMIN_TOKEN}"):
        raise HTTPException(status_code=401, detail="unauthorized")


def require_training_worker(
    x_bidredact_training_token: str = Header(default="", alias="X-BidRedact-Training-Token"),
) -> None:
    if not TRAINING_WORKER_TOKEN:
        raise HTTPException(status_code=503, detail="TRAINING_WORKER_TOKEN is not configured")
    if not token_matches(x_bidredact_training_token, TRAINING_WORKER_TOKEN):
        raise HTTPException(status_code=401, detail="invalid training worker token")


ADMIN_TABLES = {
    "users": "注册用户",
    "auth_codes": "邮箱验证码",
    "orders": "订单",
    "order_events": "订单事件",
    "invoices": "发票申请",
    "refund_requests": "退款申请",
    "subscriptions": "订阅授权",
    "activation_codes": "激活码",
    "activations": "激活记录",
    "trial_requests": "试用资格",
    "feedback_submissions": "识别反馈提交",
    "feedback_records": "识别反馈记录",
    "feedback_submission_privacy": "识别反馈隐私",
    "training_jobs": "训练任务",
    "release_jobs": "发版任务",
    "user_feedback": "用户反馈",
}


ADMIN_COLUMN_LABELS = {
    "users": {
        "id": "用户 ID", "email": "邮箱", "email_verified": "邮箱已验证",
        "created_at": "注册时间", "last_login_at": "最近登录",
        "invoice_seen_at": "发票通知已读时间", "feedback_seen_at": "反馈通知已读时间",
    },
    "auth_codes": {
        "id": "记录 ID", "email": "邮箱", "purpose": "用途", "code_hash": "验证码哈希",
        "expires_at": "过期时间", "attempts": "尝试次数", "consumed_at": "消费时间",
        "created_ip_hash": "IP 哈希", "created_at": "创建时间",
    },
    "orders": {
        "id": "订单 ID", "order_no": "订单号", "email": "邮箱", "user_id": "用户 ID",
        "plan": "产品版本", "amount_cents": "金额（分）", "currency": "币种",
        "status": "状态", "payment_provider": "支付渠道", "payment_ref": "支付流水号",
        "download_key": "下载文件", "activation_code": "激活码", "note": "备注",
        "created_at": "创建时间", "updated_at": "更新时间", "paid_at": "支付时间",
        "linked_at": "关联时间",
    },
    "order_events": {
        "id": "事件 ID", "order_id": "订单 ID", "event": "事件", "detail": "详情",
        "created_at": "创建时间",
    },
    "invoices": {
        "id": "发票 ID", "invoice_no": "申请编号", "order_no": "订单号", "user_id": "用户 ID",
        "email": "下单邮箱", "amount_cents": "金额（分）", "currency": "币种",
        "title_type": "抬头类型", "title": "抬头", "taxpayer_id": "纳税人识别号",
        "receive_email": "接收邮箱", "phone": "手机号", "remark": "备注", "status": "状态",
        "provider": "开票服务商", "invoice_number": "数电票号码", "invoice_url": "发票链接",
        "reject_reason": "驳回原因", "reject_count": "驳回次数", "activation_code": "对应激活码", "slot": "设备序号",
        "created_at": "申请时间", "updated_at": "更新时间", "issued_at": "开具时间",
    },
    "activation_codes": {
        "id": "记录 ID", "order_no": "订单号", "code": "激活码",
        "slot": "设备序号", "device_limit": "可绑定设备数", "created_at": "创建时间",
        "revoked_at": "退款作废时间", "refund_no": "退款编号",
    },
    "subscriptions": {
        "id": "订阅 ID", "order_id": "订单 ID", "order_no": "订单号", "user_id": "用户 ID",
        "email": "邮箱", "plan": "套餐", "duration_days": "订阅天数", "bonus_days": "试用赠送天数",
        "starts_at": "生效时间", "expires_at": "到期时间", "created_at": "创建时间",
        "updated_at": "更新时间",
    },
    "trial_requests": {
        "id": "申请 ID", "user_id": "用户 ID", "email": "邮箱", "code": "试用激活码",
        "status": "状态", "plan": "类型", "duration_days": "试用天数", "created_at": "申请时间",
        "issued_at": "发放时间", "activated_at": "激活时间", "activated_machine": "绑定机器码",
        "expires_at": "到期时间",
    },
    "feedback_submissions": {
        "id": "记录 ID", "submission_id": "提交 ID", "app_version": "应用版本",
        "model_version": "模型版本", "filter_version": "过滤器版本", "platform": "平台",
        "domain": "业务领域", "submitted_at": "提交时间", "received_at": "接收时间",
        "record_count": "记录数", "review_status": "审核状态", "reviewed_at": "审核时间",
        "reviewed_note": "审核备注", "training_job_no": "训练任务",
    },
    "feedback_records": {
        "id": "记录 ID", "submission_id": "提交 ID", "category": "类别", "entity": "实体",
        "decision": "判定", "context": "上下文", "occurrence_id": "位置 ID",
    },
    "feedback_submission_privacy": {
        "submission_id": "提交 ID", "context_mode": "隐私模式", "created_at": "创建时间",
    },
    "training_jobs": {
        "id": "记录 ID", "job_no": "任务编号", "status": "状态", "requested_by": "发起人",
        "submission_ids": "反馈提交", "sample_count": "样本数", "model_output": "模型输出",
        "metrics": "评估指标", "gate_status": "门禁", "gate_report": "门禁报告",
        "artifact_key": "模型产物", "note": "备注", "created_at": "创建时间",
        "started_at": "开始时间", "finished_at": "完成时间",
    },
    "release_jobs": {
        "id": "记录 ID", "release_no": "发版编号", "job_no": "训练任务", "version": "版本号",
        "notes": "更新说明", "status": "状态", "model_output": "模型目录", "package_key": "安装包", "sha256": "SHA256",
        "size": "大小（字节）", "note": "备注", "created_at": "创建时间",
        "started_at": "开始时间", "finished_at": "完成时间",
    },
    "user_feedback": {
        "id": "记录 ID", "feedback_no": "反馈编号", "user_id": "用户 ID", "email": "邮箱",
        "category": "类型", "content": "反馈内容", "contact": "联系方式",
        "app_version": "客户端版本", "status": "状态", "admin_note": "处理备注",
        "created_at": "提交时间", "handled_at": "处理时间",
    },
    "refund_requests": {
        "id": "记录 ID", "refund_no": "退款编号", "order_id": "订单 ID", "order_no": "订单号",
        "activation_code": "对应激活码", "slot": "设备序号", "email": "邮箱",
        "amount_cents": "退款金额（分）", "reason": "退款原因", "status": "状态",
        "handled_at": "处理时间", "handled_note": "处理说明",
        "created_at": "申请时间", "updated_at": "更新时间",
    },
}


ADMIN_FILTER_ALIASES = {
    "orders": {
        "status": {"待支付": "pending", "已支付": "paid", "已退款": "refunded", "已取消": "cancelled"},
        "payment_provider": {"支付宝": "alipay", "人工": "manual"},
        "currency": {"人民币": "CNY"},
    },
    "invoices": {
        "status": {"待开具": "pending", "已开具": "issued", "已驳回": "rejected", "已撤销": "cancelled"},
        "title_type": {"个人": "personal", "单位": "company"},
    },
    "refund_requests": {
        "status": {"待审核": "pending", "已退款": "approved", "已驳回": "rejected"},
    },
    "user_feedback": {
        "status": {"待处理": "new", "已处理": "handled"},
        "category": {"功能建议": "suggestion", "问题反馈": "bug", "其他": "other"},
    },
    "trial_requests": {
        "status": {"待发放": "pending", "已发放": "issued", "已激活": "activated", "已驳回": "rejected"},
    },
}


ADMIN_UI_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>遂新脱敏 · 数据库查看</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; background: #fff; color: #172b4d; font: 13.5px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif; }
    #app { height: 100vh; display: flex; flex-direction: column; overflow: hidden; }
    header { height: 56px; flex: none; padding: 0 20px; background: #fff; border-bottom: 1px solid #edf2f8; display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 12px; }
    h1 { margin: 0; font-size: 17px; }
    header .brand { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
    header .header-actions { justify-self: end; display: flex; gap: 8px; }
    .group-tabs { justify-self: center; display: flex; align-items: center; gap: 4px; }
    .group-tab { border: 0; background: transparent; color: #40536f; border-radius: 999px; padding: 7px 14px; cursor: pointer; white-space: nowrap; font-weight: 700; font-size: 13.5px; }
    .group-tab:hover { background: #f5f8fd; }
    .group-tab.active { background: #eef4ff; color: #1664ff; }
    main { flex: 1; min-height: 0; max-width: none; margin: 0; padding: 12px 20px 0; display: flex; flex-direction: column; }
    .tabs { flex: none; display: flex; flex-wrap: nowrap; gap: 2px; padding: 0 12px; height: 38px; align-items: center; background: #fff; border-bottom: 1px solid #edf2f8; overflow-x: auto; scrollbar-width: thin; -webkit-overflow-scrolling: touch; }
    .tab { flex: none; border: 1px solid transparent; background: transparent; color: #24435c; border-radius: 6px; padding: 6px 10px; cursor: pointer; white-space: nowrap; font-weight: 700; font-size: 13px; }
    .tab.active { background: #f2f7ff; color: #1664ff; }
    .toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; flex: none; }
    input, button { font: inherit; }
    input { min-width: 260px; padding: 7px 12px; border: 1px solid #dbe5f2; border-radius: 8px; background: #fff; }
    button { padding: 7px 12px; border: 0; border-radius: 8px; background: #1664ff; color: #fff; cursor: pointer; font-weight: 700; font-size: 13px; }
    button.secondary { background: #f3f6fb; color: #24435c; }
    button:disabled { opacity: .5; cursor: not-allowed; }
    .card { flex: 1; min-height: 0; overflow: auto; background: #fff; border: 0; border-radius: 0; box-shadow: none; }
    table { width: max-content; min-width: 100%; border-collapse: collapse; }
    th, td { padding: 9px 12px; border-bottom: 1px solid #f0f4f9; text-align: left; vertical-align: top; max-width: 460px; overflow-wrap: anywhere; font-size: 13px; }
    th { background: #fff; color: #40536f; white-space: nowrap; position: sticky; top: 0; z-index: 1; border-bottom: 1px solid #e8eef7; }
    tr:hover td { background: #fafcff; }
    .pager { flex: none; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 0; padding: 10px 0 12px; border-top: 1px solid #edf2f8; background: #fff; color: #40536f; font-size: 13px; }
    .pager button { padding: 6px 12px; border-radius: 8px; background: #eef2f8; color: #24435c; font-weight: 700; }
    .pager button.active { background: #1664ff; color: #fff; }
    .pager select { padding: 6px 10px; border: 1px solid #dbe5f2; border-radius: 8px; background: #fff; font: inherit; }
    .login { max-width: 420px; margin: auto; background: #fff; padding: 34px; border-radius: 18px; border: 1px solid #e3ebf5; box-shadow: 0 18px 48px rgba(15,35,60,.10); }
    .login h2 { margin: 0 0 18px; }
    .muted { color: #64748b; }
    .status { padding: 14px 18px; border-radius: 12px; background: #fff; border: 1px solid #e3ebf5; margin-bottom: 14px; }
    .empty { padding: 40px; text-align: center; color: #64748b; }
    .overlay { position: fixed; inset: 0; z-index: 10; background: rgba(15,35,60,.45); display: flex; align-items: center; justify-content: center; padding: 20px; }
    .dialog { background: #fff; border-radius: 16px; padding: 0; width: min(560px, 100%); max-width: 960px; max-height: 600px; display: flex; flex-direction: column; overflow: hidden; box-shadow: 0 24px 64px rgba(15,35,60,.24); }
    .dialog h3 { margin: 0; font-size: 17px; padding: 24px 28px 10px; flex: none; }
    .dialog-body { padding: 0 28px; overflow-y: auto; flex: 1 1 auto; min-height: 0; }
    .dialog label { display: block; font-size: 13px; color: #40536f; margin-bottom: 12px; }
    .dialog input { display: block; width: 100%; min-width: 0; margin-top: 6px; }
    .dialog .actions { display: flex; gap: 10px; justify-content: flex-end; margin: 0; padding: 14px 28px 20px; border-top: 1px solid #edf2f8; flex: none; background: #fff; }
    .error { color: #c0392b; font-size: 13px; margin: 4px 0 0; }
    th.actions, td.actions { position: sticky; right: 0; background: #fff; box-shadow: -10px 0 16px rgba(15,35,60,.05); white-space: nowrap; }
    th.actions { background: #f7faff; z-index: 1; }
    tr:hover td.actions { background: #fafcff; }
    .link-btn { background: none; padding: 0; border-radius: 0; color: #1664ff; font-weight: 700; }
    .link-btn + .link-btn { margin-left: 12px; }
    .link-btn.danger { color: #c0392b; }
    .refund-dialog { width: min(560px, 100%); border-radius: 20px; }
    .refund-dialog h3 { margin: 0 0 4px; font-size: 20px; }
    .refund-order { margin: 0 0 4px; font-size: 13px; color: #64748b; }
    .refund-amount { display: flex; justify-content: space-between; align-items: baseline; margin: 16px 0; padding: 14px 16px; border-radius: 12px; background: #f7faff; border: 1px solid #e3ebf5; }
    .refund-amount span { font-size: 13px; font-weight: 700; color: #5b6472; }
    .refund-amount b { font-size: 24px; color: #22314a; }
    .refund-amount-total { background: #f0fbf4; border-color: #cdebd7; }
    .refund-amount-total b { color: #15803d; }
    .code-flags { display: flex; align-items: center; gap: 8px; }
    .refund-check {
      width: 20px; height: 20px; border-radius: 50%; background: #16a34a; color: #fff;
      display: inline-flex; align-items: center; justify-content: center;
      font-size: 13px; font-weight: 800; line-height: 1;
    }
    .refund-trace { margin: 0 0 14px; font-size: 12px; color: #64748b; }
    .code-list { display: grid; gap: 8px; margin: 12px 0 16px; }
    .code-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 12px; border-radius: 10px; background: #fbfcfe; border: 1px solid #e8eef7; }
    .code-row code { font-size: 13px; color: #24435c; }
    .chip { padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; }
    .chip.used { background: #e9f8ef; color: #15803d; }
    .chip.unused { background: #f1f3f6; color: #6b7280; }
    .chip.refunded { background: #fdecec; color: #b91c1c; }
    .chip.pending { background: #fef4e6; color: #b45309; }
    .refund-tip { margin: 0 0 14px; padding: 12px 14px; border-radius: 10px; background: #fffaf0; border: 1px solid #f0e2c0; color: #8a6a1f; font-size: 12.5px; }
    .refund-tip.danger { background: #fdecec; border-color: #f5c2c2; color: #b91c1c; }
    .dialog textarea { display: block; width: 100%; min-width: 0; margin-top: 6px; padding: 10px 12px; border: 1px solid #c9d7e6; border-radius: 10px; font: inherit; }
    .dialog label.check { display: flex; align-items: center; gap: 8px; margin: 14px 0 0; color: #24435c; }
    .dialog label.check input { width: auto; min-width: 0; margin: 0; }
  </style>
</head>
<body>
  <div id="app">
    <div class="login">
      <h2>管理员登录</h2>
      <p class="muted">输入服务器 ADMIN_TOKEN。令牌只保存在当前浏览器标签页，不做持久化。</p>
      <input id="token" type="password" placeholder="ADMIN_TOKEN">
      <p><button onclick="saveToken()">进入</button></p>
    </div>
  </div>
  <script>
    const TABLES = __TABLES_JSON__;
    const COLUMN_LABELS = __COLUMN_LABELS_JSON__;
    const GROUPS = [
      { key: "site", label: "官网业务", tables: ["orders", "subscriptions", "activation_codes", "activations", "trial_requests", "invoices", "refund_requests"] },
      { key: "users", label: "用户与反馈", tables: ["users", "user_feedback"] },
      { key: "model", label: "模型飞轮", tables: ["feedback_submissions", "feedback_records", "feedback_submission_privacy", "training_jobs", "release_jobs"] },
      { key: "system", label: "系统审计", tables: ["order_events", "auth_codes"] },
    ];
    let activeTable = "users";
    let activeGroup = "users";
    let searchTerm = "";
    let currentPage = 0;
    let pageSize = 20;

    async function api(path) {
      const response = await fetch(path, {
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) throw new Error("unauthorized");
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "加载失败");
      return response.json();
    }

    function groupFor(table) {
      const found = GROUPS.find((group) => group.tables.includes(table));
      return found ? found.key : GROUPS[0].key;
    }

    function groupTables(groupKey) {
      const group = GROUPS.find((item) => item.key === groupKey) || GROUPS[0];
      return group.tables.filter((key) => TABLES[key]);
    }

    function selectGroup(groupKey) {
      activeGroup = groupKey;
      const tables = groupTables(groupKey);
      activeTable = tables.includes(activeTable) ? activeTable : tables[0];
      searchTerm = "";
      currentPage = 0;
      shell();
      refresh();
    }

    function shell() {
      document.getElementById("app").innerHTML = `
        <header>
          <div class="brand"><h1>遂新脱敏</h1><span class="muted">管理后台</span></div>
          <nav class="group-tabs">${GROUPS.map((group) => `<button class="group-tab ${group.key === activeGroup ? "active" : ""}" onclick="selectGroup('${group.key}')">${group.label}</button>`).join("")}</nav>
          <div class="header-actions"><button class="secondary" onclick="refresh()">刷新</button> <button class="secondary" onclick="exitAdmin()">退出</button></div>
        </header>
        <div class="tabs">${groupTables(activeGroup).map((key) => `<button class="tab ${key === activeTable ? "active" : ""}" data-key="${key}" onclick="selectTable('${key}')">${TABLES[key]}</button>`).join("")}</div>
        <main>
          <div class="toolbar">
            <input id="search" placeholder="搜索本表全部字段..." value="${searchTerm}" onkeydown="if(event.key==='Enter'){currentPage=0;refresh()}">
            <button onclick="currentPage=0;refresh()">搜索</button>
            <button id="exportBtn" onclick="exportInvoices()" ${activeTable === "invoices" ? "" : "hidden"}>导出待开票 CSV</button>
            <button id="trainingBtn" onclick="startTraining()" ${activeTable === "feedback_submissions" || activeTable === "training_jobs" || activeTable === "release_jobs" ? "" : "hidden"}>开始训练（已审核样本）</button>
            <span class="muted" id="count"></span>
          </div>
          <div id="result" class="card"></div>
          <div id="pager" class="pager"></div>
        </main>`;
      setActiveTab();
    }

    function setActiveTab() {
      document.querySelectorAll(".tab").forEach(item => item.classList.toggle("active", item.dataset.key === activeTable));
      const exportBtn = document.getElementById("exportBtn");
      if (exportBtn) exportBtn.hidden = activeTable !== "invoices";
      const trainingBtn = document.getElementById("trainingBtn");
      if (trainingBtn) trainingBtn.hidden = !(activeTable === "feedback_submissions" || activeTable === "training_jobs" || activeTable === "release_jobs");
      const search = document.getElementById("search");
      if (search) search.placeholder = "搜索本表全部字段，支持中文状态（如 已支付）";
    }

    function saveToken() {
      const value = document.getElementById("token").value.trim();
      if (!value) return;
      sessionStorage.setItem("bidredact_admin_token", value);
      shell();
      refresh();
    }

    function exitAdmin() {
      sessionStorage.removeItem("bidredact_admin_token");
      location.reload();
    }

    function selectTable(key) {
      activeTable = key;
      activeGroup = groupFor(key);
      searchTerm = "";
      currentPage = 0;
      document.getElementById("search").value = "";
      setActiveTab();
      refresh();
    }

    function changePage(page) {
      if (page < 0) return;
      currentPage = page;
      refresh();
    }

    function changePageSize(size) {
      pageSize = Number(size) || 20;
      currentPage = 0;
      refresh();
    }

    function renderPager(data) {
      const pager = document.getElementById("pager");
      if (!pager) return;
      const total = data.total ?? 0;
      const totalPages = Math.max(1, Math.ceil(total / pageSize));
      if (currentPage >= totalPages) currentPage = totalPages - 1;
      const pages = [];
      const start = Math.max(0, currentPage - 2);
      const end = Math.min(totalPages, start + 5);
      for (let i = start; i < end; i += 1) {
        pages.push(`<button class="${i === currentPage ? "active" : ""}" onclick="changePage(${i})">${i + 1}</button>`);
      }
      pager.innerHTML = `
        <button ${currentPage <= 0 ? "disabled" : ""} onclick="changePage(${currentPage - 1})">上一页</button>
        ${pages.join("")}
        <button ${currentPage >= totalPages - 1 ? "disabled" : ""} onclick="changePage(${currentPage + 1})">下一页</button>
        <span>第 ${currentPage + 1} / ${totalPages} 页 · 共 ${total} 条</span>
        <select onchange="changePageSize(this.value)">
          ${[20, 50, 100].map((size) => `<option value="${size}" ${size === pageSize ? "selected" : ""}>每页 ${size} 条</option>`).join("")}
        </select>`;
    }

    function escapeHtml(value) {
      return String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
    }

    function renderRows(data) {
      const columns = data.columns || [];
      const rows = data.rows || [];
      document.getElementById("count").textContent = `共 ${data.total ?? rows.length} 条`;
      renderPager(data);
      const labels = COLUMN_LABELS[data.table] || {};
      const isInvoice = data.table === "invoices";
      const isRefund = data.table === "refund_requests";
      const isOrders = data.table === "orders";
      const isFeedbackSubmission = data.table === "feedback_submissions";
      const isTrainingJob = data.table === "training_jobs";
      const isReleaseJob = data.table === "release_jobs";
      const STATUS_LABELS = {
        orders: { pending: "待支付", paid: "已支付", refunded: "已退款", cancelled: "已取消" },
        invoices: { pending: "待开具", issued: "已开具", rejected: "已驳回", cancelled: "已撤销" },
        refund_requests: { pending: "待审核", approved: "已退款", rejected: "已驳回" },
        user_feedback: { new: "待处理", handled: "已处理" },
        trial_requests: { pending: "待发放", issued: "已发放", activated: "已激活" },
        training_jobs: { pending: "待领取", running: "训练中", completed: "已完成", failed: "失败" },
        release_jobs: { pending: "待发版", running: "打包中", completed: "已发布", failed: "失败" },
      };
      const VALUE_LABELS = {
        payment_provider: { alipay: "支付宝", manual: "人工", wechat: "微信" },
        currency: { CNY: "人民币", USD: "美元" },
        title_type: { personal: "个人", company: "单位" },
        purpose: { login: "登录", signup: "注册" },
        category: { suggestion: "功能建议", bug: "问题反馈", other: "其他", PERSON: "人名", COMPANY: "公司", ADDRESS: "地址" },
        plan: { trial: "试用" },
        event: {
          order_created: "创建订单", paid: "支付成功", activated: "激活",
          refund_requested: "申请退款", refunded: "整单退款", code_refunded: "激活码退款",
          refund_manual: "管理员手动退款",
        },
        decision: { accept: "采纳", reject: "不采纳" },
        gate_status: { passed: "通过", failed: "未通过", skipped: "未执行", pending: "待执行" },
        context_mode: { hash: "哈希", result: "脱敏结果", short: "短上下文", full: "完整上下文" },
        domain: {
          bidding_finance: "招投标财务", legal: "法律", finance_audit: "财务审计",
          trade_cross_border: "跨境贸易", medical_health: "医疗健康",
          hr_organization: "人力资源", intellectual_property: "知识产权", government_it: "政府信息化",
        },
        platform: { darwin: "macOS", win32: "Windows", linux: "Linux" },
        email_verified: { 1: "是", 0: "否" },
      };
      const isDateColumn = (column) => /(_at|expires_at|starts_at)$/.test(column);
      const formatDate = (value) => {
        const text = String(value);
        let normalized = text;
        if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(text)) normalized = text.replace(" ", "T") + "Z";
        const date = new Date(normalized);
        if (Number.isNaN(date.getTime())) return text;
        const pad = (n) => String(n).padStart(2, "0");
        return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
      };
      const cellValue = (row, column) => {
        const value = row[column];
        if (isDateColumn(column) && value) return formatDate(value);
        if (column === "status") return (STATUS_LABELS[data.table] || {})[value] || value;
        if (column === "review_status") return ({ pending: "待审核", approved: "已通过", rejected: "已拒绝" })[value] || value;
        const labels = VALUE_LABELS[column];
        if (labels && labels[value] !== undefined) return labels[value];
        return value;
      };
      const isFeedback = data.table === "user_feedback";
      const actionHead = isInvoice || isRefund || isFeedback || isOrders || isFeedbackSubmission || isTrainingJob || isReleaseJob ? '<th class="actions">操作</th>' : "";
      const actionCell = (row) => isInvoice
        ? `<td class="actions">${row.status === "pending" ? `<button class="link-btn" onclick="issueInvoice('${row.invoice_no}')">开具</button><button class="link-btn" onclick="rejectInvoice('${row.invoice_no}')">驳回</button>` : ""}</td>`
        : isRefund
          ? `<td class="actions">${row.status === "pending" ? `<button class="link-btn" onclick="decideRefund('${row.refund_no}','approved')">批准</button><button class="link-btn danger" onclick="decideRefund('${row.refund_no}','rejected')">驳回</button>` : ""}</td>`
          : isFeedback
            ? `<td class="actions">${row.status === "new" ? `<button class="link-btn" onclick="handleFeedback('${row.feedback_no}')">标记已处理</button>` : ""}</td>`
            : isFeedbackSubmission
              ? `<td class="actions">${row.review_status === "pending" ? `<button class="link-btn" onclick="reviewFeedbackSubmission('${row.submission_id}','approved')">通过</button><button class="link-btn danger" onclick="reviewFeedbackSubmission('${row.submission_id}','rejected')">拒绝</button>` : ""}</td>`
              : isTrainingJob
                ? `<td class="actions">${
                    row.status === "completed"
                      ? (row.gate_status === "passed"
                          ? `<button class="link-btn" onclick="submitRelease('${row.job_no}')">提交发版</button>`
                          : `<span class="muted">门禁未通过</span>`)
                      : (row.status === "running" || row.status === "failed"
                          ? `<button class="link-btn" onclick="resetJob('training','${row.job_no}')">重置</button>`
                          : "")
                  }</td>`
                : isReleaseJob
                  ? `<td class="actions">${row.status === "running" || row.status === "failed"
                      ? `<button class="link-btn" onclick="resetJob('release','${row.release_no}')">重置</button>`
                      : ""}</td>`
                  : isOrders
                ? `<td class="actions">${row.status === "paid" ? `<button class="link-btn" onclick="manualRefund('${row.order_no}')">手动退款</button>` : ""}</td>`
                : "";
      const filterRow = "";
      const bodyRows = rows.length
        ? rows.map((row) => `<tr>${columns.map((c) => `<td>${escapeHtml(cellValue(row, c))}</td>`).join("")}${actionCell(row)}</tr>`).join("")
        : `<tr><td class="empty" colspan="${columns.length + (actionHead ? 1 : 0)}">暂无数据</td></tr>`;
      document.getElementById("result").innerHTML = `<table><thead><tr>${columns.map(c => `<th>${labels[c] || c}</th>`).join("")}${actionHead}</tr>${filterRow}</thead><tbody>${bodyRows}</tbody></table>`;
    }

    async function exportInvoices() {
      const response = await fetch("/api/v1/admin/invoices/export.csv", {
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      if (!response.ok) { alert("导出失败"); return; }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = response.headers.get("content-disposition")?.match(/filename="?([^";]+)"?/)?.[1] || "invoices.csv";
      a.click();
      URL.revokeObjectURL(url);
    }

    async function decideRefund(refundNo, status) {
      const label = status === "approved" ? "批准退款" : "驳回退款";
      const prompt_ = status === "rejected"
        ? `${label} ${refundNo}\n请填写驳回原因（会展示给用户）：`
        : `${label} ${refundNo}\n备注（选填）：`;
      const note = window.prompt(prompt_, "");
      if (note === null) return;
      if (status === "approved" && !window.confirm(`确认批准 ${refundNo}？\n订单将置为已退款、激活码作废，款项需你到支付宝商家后台原路退回。`)) return;
      const response = await fetch(`/api/v1/admin/refunds/${refundNo}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ status, note })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.detail || payload.error || "操作失败"); return; }
      alert(status === "approved" ? "已批准退款，请到支付宝商家后台完成退款" : "已驳回退款申请");
      refresh();
    }

    async function manualRefund(orderNo) {
      const response = await fetch(`/api/v1/admin/orders/${encodeURIComponent(orderNo)}/refund-info`, {
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const info = await response.json().catch(() => ({}));
      if (!response.ok) { alert(info.detail || info.error || "加载退款信息失败"); return; }
      const order = info.order;
      const codes = info.codes || [];
      const eligible = codes.filter((item) => item.activated_devices > 0 && !item.refunded && !item.refund_status);
      const refundTotal = eligible.reduce((sum, item) => sum + (item.amount_cents || 0), 0);
      const blocked = Boolean(info.invoice_blocked || info.pending_refund || !eligible.length);
      const codeRows = codes.map((item) => {
        const label = item.refund_status === "approved" || item.refunded
          ? "已退款"
          : item.refund_status === "pending"
            ? "退款中"
            : item.activated_devices > 0 ? "已使用" : "未使用";
        const cls = item.refund_status === "approved" || item.refunded
          ? "refunded"
          : item.refund_status === "pending"
            ? "pending"
            : item.activated_devices > 0 ? "used" : "unused";
        const checked = item.activated_devices > 0 && !item.refunded && !item.refund_status;
        return `<div class="code-row"><div><b>激活码 ${item.slot}/${codes.length}</b><br><code>${escapeHtml(item.code)}</code></div><div class="code-flags">${checked ? '<span class="refund-check" title="本次退款">✓</span>' : ""}<span class="chip ${cls}">${label}</span></div></div>`;
      }).join("");
      const warning = info.invoice_blocked
        ? '<p class="refund-tip danger">该订单已开票或开票处理中，不能退款。</p>'
        : info.pending_refund
          ? '<p class="refund-tip danger">该订单已有待审核退款申请，请先到退款申请中处理。</p>'
          : eligible.length
            ? '<p class="refund-tip">仅“已使用”的激活码可手动退款；未使用的激活码请让用户自行申请。请先在支付宝商家后台完成退款。</p>'
            : '<p class="refund-tip danger">没有可退款的已使用激活码。</p>';
      document.body.insertAdjacentHTML("beforeend", `
        <div class="overlay" id="refundOverlay">
          <div class="dialog refund-dialog" role="dialog" aria-modal="true">
            <h3>手动退款</h3>
            <div class="dialog-body">
              <p class="refund-order">订单 ${escapeHtml(order.order_no)} · ${escapeHtml(order.email)}</p>
              <div class="refund-amount"><span>订单金额</span><b>¥${(order.amount_cents / 100).toFixed(2)}</b></div>
              <div class="refund-amount refund-amount-total"><span>本次退款金额</span><b>¥${(refundTotal / 100).toFixed(2)}</b></div>
              <div class="code-list">${codeRows || '<p class="muted">该订单没有激活码</p>'}</div>
              ${warning}
              <p class="refund-trace">提交后将调用支付宝原路退款，退款成功后才作废激活码；失败会保留为待审核。记录可在“退款申请”和“订单事件”表中追溯。</p>
              <label>处理备注（选填）
                <textarea id="refundNote" rows="2">管理员手动退款</textarea>
              </label>
              <label class="check"><input type="checkbox" id="refundAck"> 确认通过支付宝原路退款</label>
              <label class="check"><input type="checkbox" id="refundRevoke" checked> 退款成功后作废该激活码</label>
              <p class="error" id="refundError" hidden></p>
            </div>
            <div class="actions">
              <button class="secondary" type="button" onclick="closeRefundModal()">取消</button>
              <button type="button" id="refundConfirmBtn" onclick="submitManualRefund('${order.order_no}')" disabled>确认退款</button>
            </div>
          </div>
        </div>`);
      const ack = document.getElementById("refundAck");
      if (ack) {
        ack.addEventListener("change", () => {
          const btn = document.getElementById("refundConfirmBtn");
          if (btn) btn.disabled = !ack.checked || blocked;
        });
      }
    }

    function closeRefundModal() {
      const overlay = document.getElementById("refundOverlay");
      if (overlay) overlay.remove();
    }

    async function submitManualRefund(orderNo) {
      const noteEl = document.getElementById("refundNote");
      const errorBox = document.getElementById("refundError");
      const button = document.getElementById("refundConfirmBtn");
      const note = noteEl ? noteEl.value.trim() : "";
      const revokeEl = document.getElementById("refundRevoke");
      const revoke = revokeEl ? revokeEl.checked : true;
      if (button) { button.disabled = true; button.textContent = "处理中…"; }
      const response = await fetch(`/api/v1/admin/orders/${encodeURIComponent(orderNo)}/refund`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ activation_code: "", note, revoke_codes: revoke })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (errorBox) { errorBox.textContent = payload.detail || payload.error || "退款失败"; errorBox.hidden = false; }
        if (button) { button.disabled = false; button.textContent = "确认退款"; }
        return;
      }
      const total = (payload.refunds || []).reduce((sum, item) => sum + (item.amount_cents || 0), 0);
      closeRefundModal();
      alert(`已通过支付宝原路退款 ${(payload.refunds || []).length} 个激活码，合计 ¥${(total / 100).toFixed(2)}${payload.revoked ? "，激活码已作废" : "，激活码已保留"}`);
      refresh();
    }

    async function handleFeedback(feedbackNo) {
      const note = window.prompt(`标记 ${feedbackNo} 为已处理\n处理备注（选填）：`, "");
      if (note === null) return;
      const response = await fetch(`/api/v1/admin/user-feedback/${encodeURIComponent(feedbackNo)}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ status: "handled", admin_note: note })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.error || payload.detail || "操作失败"); return; }
      refresh();
    }

    async function reviewFeedbackSubmission(submissionId, status) {
      let detail;
      try {
        const info = await fetch(`/api/v1/admin/feedback/${encodeURIComponent(submissionId)}`, {
          headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
        });
        detail = await info.json();
        if (!info.ok) throw new Error(detail.detail || "读取反馈详情失败");
      } catch (err) {
        alert(err.message);
        return;
      }
      const modeLabels = { hash: "仅哈希", result: "判定+实体", short: "短上下文", full: "完整片段" };
      const lines = (detail.records || []).slice(0, 8).map((r) =>
        `· [${r.category}] ${r.decision === "accept" ? "真实" : "误报"}：${(r.context || r.entity || "").replace(/[⟦⟧]/g, "")}`);
      const label = status === "approved" ? "通过" : "拒绝";
      const trainable = detail.trainable
        ? ""
        : "\\n\\n⚠ 该提交为「" + (modeLabels[detail.context_mode] || detail.context_mode) + "」，没有可用于训练的上下文，只能作为判定统计。";
      if (!window.confirm(`${label}反馈 ${submissionId}\\n隐私粒度：${modeLabels[detail.context_mode] || detail.context_mode}\\n记录数：${(detail.records || []).length}\\n\\n${lines.join("\\n")}${trainable}\\n\\n确认${label}？`)) return;
      const note = window.prompt(`${label}反馈 ${submissionId}\\n审核备注（选填）：`, "");
      if (note === null) return;
      const response = await fetch(`/api/v1/admin/feedback/${encodeURIComponent(submissionId)}/review`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ status, note: note })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.error || payload.detail || "审核失败"); return; }
      refresh();
    }

    async function resetJob(kind, id) {
      const url = kind === "training"
        ? `/api/v1/admin/training/jobs/${encodeURIComponent(id)}/reset`
        : `/api/v1/admin/release/jobs/${encodeURIComponent(id)}/reset`;
      if (!window.confirm(`确认重置 ${id}？任务会回到待处理状态，由 worker 重新领取。`)) return;
      const response = await fetch(url, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.error || payload.detail || "重置失败"); return; }
      refresh();
    }

    async function startTraining() {
      if (!window.confirm("将把所有已审核通过、尚未进入训练的反馈创建为训练任务。\n本机训练 worker 运行时会自动领取任务并开始训练，是否继续？")) return;
      const response = await fetch("/api/v1/admin/training/jobs", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({})
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.error || payload.detail || "创建训练任务失败"); return; }
      alert(`已创建训练任务 ${payload.job_no}，样本 ${payload.sample_count} 条。\n本机训练 worker 领取后会自动开始训练。`);
      activeTable = "training_jobs";
      activeGroup = "model";
      searchTerm = "";
      currentPage = 0;
      shell();
      refresh();
    }

    async function submitRelease(jobNo) {
      const version = window.prompt(`提交发版：训练任务 ${jobNo}\n请输入新版本号（例如 1.0.21）：`, "");
      if (version === null) return;
      if (!/^\\d+\\.\\d+\\.\\d+$/.test(version.trim())) { alert("版本号格式应为 x.y.z"); return; }
      const notes = window.prompt("更新说明（会展示给客户端用户）：", "识别模型更新");
      if (notes === null) return;
      const response = await fetch(`/api/v1/admin/training/jobs/${encodeURIComponent(jobNo)}/release`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ version: version.trim(), notes: notes })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.error || payload.detail || "提交发版失败"); return; }
      alert(`已创建发版任务 ${payload.release_no}（版本 ${payload.version}）。\\n发版 worker 打包并上传后，客户端即可看到更新。`);
      activeTable = "release_jobs";
      activeGroup = "model";
      searchTerm = "";
      currentPage = 0;
      shell();
      refresh();
    }

    async function issueInvoice(invoiceNo) {
      closeIssueModal();
      document.body.insertAdjacentHTML("beforeend", `
        <div class="overlay" id="issueOverlay">
          <form class="dialog" id="issueForm">
            <h3>开具发票 ${invoiceNo}</h3>
            <div class="dialog-body">
              <label>数电票号码（必填）
                <input id="invoiceNumber" maxlength="80" required autocomplete="off">
              </label>
              <label>发票链接（选填，数电票版式文件 URL）
                <input id="invoiceUrl" maxlength="500" autocomplete="off">
              </label>
              <label>服务商（选填）
                <input id="invoiceProvider" maxlength="60" value="数电普票" autocomplete="off">
              </label>
              <p class="error" id="issueError" hidden></p>
            </div>
            <div class="actions">
              <button type="button" class="secondary" onclick="closeIssueModal()">取消</button>
              <button type="submit">提交开具</button>
            </div>
          </form>
        </div>`);
      document.getElementById("invoiceNumber").focus();
      document.getElementById("issueForm").addEventListener("submit", async (event) => {
        event.preventDefault();
        const invoiceNumber = document.getElementById("invoiceNumber").value.trim();
        const errorBox = document.getElementById("issueError");
        if (!invoiceNumber) {
          errorBox.textContent = "数电票号码不能为空";
          errorBox.hidden = false;
          return;
        }
        const invoiceUrl = document.getElementById("invoiceUrl").value.trim();
        const provider = document.getElementById("invoiceProvider").value.trim();
        const response = await fetch(`/api/v1/admin/invoices/${encodeURIComponent(invoiceNo)}`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
          },
          body: JSON.stringify({
            status: "issued",
            invoice_number: invoiceNumber,
            invoice_url: invoiceUrl,
            provider
          })
        });
        if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        if (!response.ok) {
          errorBox.textContent = (await response.json().catch(() => ({}))).error || "开具失败";
          errorBox.hidden = false;
          return;
        }
        closeIssueModal();
        refresh();
      });
    }

    function closeIssueModal() {
      document.getElementById("issueOverlay")?.remove();
    }

    async function rejectInvoice(invoiceNo) {
      const reason = window.prompt(`驳回发票申请 ${invoiceNo}\n请填写驳回原因（会发送给用户，便于其修改后重新提交）：`, "");
      if (reason === null) return;
      if (!reason.trim()) { alert("驳回原因不能为空"); return; }
      const response = await fetch(`/api/v1/admin/invoices/${encodeURIComponent(invoiceNo)}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ status: "rejected", note: reason.trim() })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      if (!response.ok) {
        alert((await response.json().catch(() => ({}))).detail || "驳回失败");
        return;
      }
      alert("已驳回，用户可在个人中心修改信息后重新提交");
      refresh();
    }

    async function refresh() {
      searchTerm = document.getElementById("search").value.trim();
      try {
        const params = new URLSearchParams({
          limit: String(pageSize),
          offset: String(currentPage * pageSize),
        });
        if (searchTerm) params.set("search", searchTerm);
        const rows = await api(`/api/v1/admin/db/rows/${activeTable}?${params.toString()}`);
        renderRows(rows);
      } catch (error) {
        if (error.message === "unauthorized") { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        document.getElementById("result").innerHTML = `<div class="empty">${error.message}</div>`;
      }
    }

    if (sessionStorage.getItem("bidredact_admin_token")) { shell(); refresh(); }
  </script>
</body>
</html>"""


def require_export_token(
    x_bidredact_feedback_token: str = Header(default="", alias="X-BidRedact-Feedback-Token"),
) -> None:
    if not FEEDBACK_EXPORT_TOKEN:
        raise HTTPException(status_code=503, detail="FEEDBACK_EXPORT_TOKEN is not configured")
    if not token_matches(x_bidredact_feedback_token, FEEDBACK_EXPORT_TOKEN):
        raise HTTPException(status_code=401, detail="invalid export token")


def validate_record(record: FeedbackRecord, context_mode: str) -> dict[str, str] | None:
    category = record.category[:40].upper()
    decision = record.decision[:20].lower()
    entity = record.entity[:200].strip()
    context = record.context[:500]
    if category not in VALID_CATEGORIES or decision not in VALID_DECISIONS or not entity:
        return None
    if context_mode == "hash":
        if not re.fullmatch(r"^hash:[0-9a-f]{8,64}$", entity, re.I) or context:
            return None
    elif context_mode == "result":
        if context:
            return None
    elif context_mode == "short":
        if not context or len(context) > 200 or entity not in context:
            return None
    elif not context or entity not in context:
        return None
    return {
        "category": category,
        "entity": entity,
        "decision": decision,
        "context": context,
        "occurrence_id": record.occurrence_id[:200],
    }


def hashed_feedback_record(record: FeedbackRecord) -> dict[str, str] | None:
    """高风险领域强制只存实体哈希，避免原文与上下文落库。"""
    category = record.category[:40].upper()
    decision = record.decision[:20].lower()
    entity = record.entity[:200].strip()
    if category not in VALID_CATEGORIES or decision not in VALID_DECISIONS or not entity:
        return None
    occurrence_id = record.occurrence_id[:200]
    digest = hashlib.sha256(f"{category}\0{entity}\0{occurrence_id}".encode("utf-8")).hexdigest()
    return {
        "category": category,
        "entity": "hash:" + digest,
        "decision": decision,
        "context": "",
        "occurrence_id": occurrence_id,
    }


def export_rows() -> list[sqlite3.Row]:
    connection = connect_db()
    try:
        return connection.execute(
            """SELECT
                 s.submission_id, s.submitted_at, s.received_at, s.app_version,
                 s.model_version, s.filter_version, s.platform, s.domain,
                 r.category, r.decision, r.entity, r.context, r.occurrence_id,
                 p.context_mode
               FROM feedback_submissions s
               JOIN feedback_records r ON r.submission_id = s.submission_id
               LEFT JOIN feedback_submission_privacy p ON p.submission_id = s.submission_id
               ORDER BY s.id DESC, r.id ASC LIMIT ?""",
            (MAX_EXPORT_RECORDS,),
        ).fetchall()
    finally:
        connection.close()


def training_rows(submission_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """把云端反馈转换成训练脚本可直接读取的 JSONL 样本；hash/result 模式无法训练，直接跳过。"""
    connection = connect_db()
    try:
        sql = """SELECT r.id AS record_id, r.submission_id, r.category, r.entity, r.decision,
                        r.context, s.domain, s.submitted_at, s.app_version, s.model_version,
                        s.filter_version
                 FROM feedback_records r
                 JOIN feedback_submissions s ON s.submission_id = r.submission_id
                 JOIN feedback_submission_privacy p ON p.submission_id = r.submission_id
                 WHERE p.context_mode IN ('short', 'full') AND r.context <> ''
                   AND r.entity NOT LIKE 'hash:%'"""
        params: list[Any] = []
        if submission_ids is not None:
            if not submission_ids:
                return []
            sql += f" AND r.submission_id IN ({','.join('?' for _ in submission_ids)})"
            params.extend(submission_ids)
        sql += " ORDER BY r.id ASC LIMIT ?"
        params.append(MAX_EXPORT_RECORDS)
        rows = connection.execute(sql, params).fetchall()
    finally:
        connection.close()

    samples: list[dict[str, Any]] = []
    for row in rows:
        context = str(row["context"] or "")
        start = context.find("⟦")
        end = context.find("⟧", start + 1) if start >= 0 else -1
        if start < 0 or end <= start + 1:
            continue
        entity = context[start + 1:end]
        plain = context[:start] + entity + context[end + 1:]
        span_end = start + len(entity)
        decision = str(row["decision"] or "")
        samples.append({
            "id": f"{row['submission_id']}-{row['record_id']}",
            "version": "v1",
            "domain": row["domain"],
            "doc_type": "cloud_feedback",
            "source": "cloud_feedback",
            "review_status": "confirmed",
            "text": plain,
            "marked_context": context,
            "context_before": start,
            "context_after": max(0, len(plain) - span_end),
            "spans": [] if decision != "accept" else [{
                "start": start,
                "end": span_end,
                "label": row["category"],
                "entity": entity,
                "decision": decision,
                "reason": "云端复核确认",
            }],
            "hard_negative_reason": "云端复核判定为误识别" if decision != "accept" else None,
            "model_hit": {"status": decision},
            "model_version": row["model_version"],
            "filter_version": row["filter_version"],
            "app_version": row["app_version"],
            "created_at": row["submitted_at"],
        })
    return samples


def csv_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    return f'"{text.replace('"', '""')}"' if re.search(r'[",\r\n]', text) else text


def csv_safe_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    if text[:1] in ("=", "+", "-", "@", "\t"):
        text = "'" + text
    return csv_cell(text)


def attachment_disposition(filename: str) -> str:
    ascii_name = re.sub(r"[^\w.-]+", "_", filename)
    encoded = urllib.request.quote(filename, safe="")
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded}'


def purge_expired_feedback_once() -> None:
    if FEEDBACK_RETENTION_DAYS <= 0:
        return
    cutoff = (datetime.now(timezone.utc) - timedelta(days=FEEDBACK_RETENTION_DAYS)).isoformat().replace("+00:00", "Z")
    connection = connect_db()
    try:
        with connection:
            connection.execute("DELETE FROM feedback_records WHERE submission_id IN (SELECT submission_id FROM feedback_submissions WHERE received_at < ?)", (cutoff,))
            connection.execute("DELETE FROM feedback_submission_privacy WHERE submission_id IN (SELECT submission_id FROM feedback_submissions WHERE received_at < ?)", (cutoff,))
            connection.execute("DELETE FROM feedback_submissions WHERE received_at < ?", (cutoff,))
    finally:
        connection.close()


async def retention_worker() -> None:
    while True:
        await asyncio.sleep(24 * 60 * 60)
        try:
            purge_expired_feedback_once()
        except Exception:
            LOGGER.exception("feedback retention failed")


@asynccontextmanager
async def lifespan(_: FastAPI) -> Iterator[None]:
    init_db()
    task = asyncio.create_task(retention_worker())
    yield
    task.cancel()


app = FastAPI(title="BidRedact Backend", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-BidRedact-Feedback-Token"],
)


@app.exception_handler(HTTPException)
async def http_exception_to_worker_format(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) else "请求参数无效"
    response = JSONResponse({"error": detail}, status_code=exc.status_code)
    for key, value in CORS_HEADERS.items():
        response.headers[key] = value
    return response


@app.middleware("http")
async def cors_headers(request: Request, call_next):
    response = await call_next(request)
    for key, value in CORS_HEADERS.items():
        response.headers[key] = value
    return response


@app.get("/healthz")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "bidredact-feedback", "configured": bool(FEEDBACK_UPLOAD_TOKEN)}


@app.post("/api/v1/feedback")
async def receive_feedback(
    payload: FeedbackPayload,
    request: Request,
    _: None = Depends(require_feedback_token),
) -> dict[str, Any]:
    declared_length = int(request.headers.get("content-length") or 0)
    if declared_length > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="payload too large")
    if payload.domain not in VALID_DOMAINS:
        raise HTTPException(status_code=400, detail="invalid domain")
    if payload.context_mode not in FEEDBACK_CONTEXT_MODES:
        raise HTTPException(status_code=400, detail="invalid context_mode")
    submission_id = re.sub(r"[^0-9a-zA-Z_-]", "", payload.submission_id[:64])
    if len(submission_id) < 8:
        raise HTTPException(status_code=400, detail="invalid submission_id")
    if not payload.records or len(payload.records) > MAX_FEEDBACK_RECORDS:
        raise HTTPException(status_code=413, detail="invalid record count")
    effective_context_mode = payload.context_mode
    if payload.domain in FEEDBACK_HIGH_RISK_DOMAINS:
        # 高风险领域不接受原文/上下文，即使旧客户端请求 short/full 也强制降级为 hash
        effective_context_mode = "hash"
    if payload.context_mode != "hash" and effective_context_mode == "hash":
        records = [record for record in (hashed_feedback_record(item) for item in payload.records) if record]
    else:
        records = [record for record in (validate_record(item, effective_context_mode) for item in payload.records) if record]
    if not records:
        raise HTTPException(status_code=400, detail="no valid feedback records")

    try:
        connection = connect_db()
        try:
            with connection:
                connection.execute(
                    """INSERT INTO feedback_submissions
                       (submission_id, app_version, model_version, filter_version, platform,
                        domain, submitted_at, record_count)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(submission_id) DO NOTHING""",
                    (submission_id, compact(payload.app_version, 40), compact(payload.model_version, 80),
                     compact(payload.filter_version, 80), compact(payload.platform, 40), payload.domain,
                     compact(payload.submitted_at, 40), len(records)),
                )
                for record in records:
                    connection.execute(
                        """INSERT OR IGNORE INTO feedback_records
                           (submission_id, category, entity, decision, context, occurrence_id)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (submission_id, record["category"], record["entity"], record["decision"],
                         record["context"], record["occurrence_id"]),
                    )
                connection.execute(
                    "INSERT OR IGNORE INTO feedback_submission_privacy (submission_id, context_mode) VALUES (?, ?)",
                    (submission_id, effective_context_mode),
                )
        finally:
            connection.close()
    except sqlite3.Error:
        LOGGER.exception("failed to persist feedback")
        raise HTTPException(status_code=500, detail="failed to persist feedback")
    return {"accepted": True, "submission_id": submission_id, "records": len(records), "context_mode": effective_context_mode}


@app.get("/api/v1/feedback/export.jsonl")
def export_feedback_jsonl(_: None = Depends(require_export_token)) -> Response:
    rows = export_rows()
    body = "\n".join(json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")) for row in rows)
    body += "\n" if rows else ""
    filename = f"bidredact-feedback-{datetime.now(timezone.utc).date().isoformat()}.jsonl"
    return Response(
        content=body,
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": attachment_disposition(filename), "Cache-Control": "no-store"},
    )


@app.get("/api/v1/feedback/export.csv")
def export_feedback_csv(_: None = Depends(require_export_token)) -> Response:
    rows = export_rows()
    headers = ["submission_id", "submitted_at", "received_at", "app_version", "model_version",
               "filter_version", "platform", "domain", "context_mode", "category", "decision",
               "entity", "context", "occurrence_id"]
    lines = [",".join(headers)]
    lines.extend(",".join(csv_cell(row[key]) for key in headers) for row in rows)
    body = "\ufeff" + "\r\n".join(lines) + "\r\n"
    filename = f"bidredact-feedback-{datetime.now(timezone.utc).date().isoformat()}.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": attachment_disposition(filename), "Cache-Control": "no-store"},
    )


@app.get("/api/v1/feedback/export.training.jsonl")
def export_feedback_training_jsonl(_: None = Depends(require_export_token)) -> Response:
    """导出可直接放入 datasets/ner/raw_feedback 的训练样本。"""
    rows = training_rows()
    body = "\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows)
    body += "\n" if rows else ""
    filename = f"bidredact-training-{datetime.now(timezone.utc).date().isoformat()}.jsonl"
    return Response(
        content=body,
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": attachment_disposition(filename), "Cache-Control": "no-store"},
    )


@app.delete("/api/v1/admin/feedback/{submission_id}")
def delete_feedback(submission_id: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    normalized = re.sub(r"[^0-9a-zA-Z_-]", "", submission_id[:64])
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid submission id")
    try:
        connection = connect_db()
        try:
            with connection:
                connection.execute("DELETE FROM feedback_records WHERE submission_id = ?", (normalized,))
                connection.execute("DELETE FROM feedback_submission_privacy WHERE submission_id = ?", (normalized,))
                connection.execute("DELETE FROM feedback_submissions WHERE submission_id = ?", (normalized,))
        finally:
            connection.close()
    except sqlite3.Error:
        raise HTTPException(status_code=500, detail="failed to delete feedback")
    return {"accepted": True, "submission_id": normalized}


@app.post("/api/v1/admin/feedback/{submission_id}/review")
def review_feedback(
    submission_id: str,
    payload: FeedbackReviewRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    normalized = re.sub(r"[^0-9a-zA-Z_-]", "", submission_id[:64])
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid submission id")
    timestamp = now_iso()
    connection = connect_db()
    try:
        with connection:
            updated = connection.execute(
                """UPDATE feedback_submissions
                   SET review_status = ?, reviewed_at = ?, reviewed_note = ?
                   WHERE submission_id = ?""",
                (payload.status, timestamp, compact(payload.note, 500) or None, normalized),
            ).rowcount
        if updated == 0:
            raise HTTPException(status_code=404, detail="feedback not found")
    finally:
        connection.close()
    return {"accepted": True, "submission_id": normalized, "review_status": payload.status}


@app.post("/api/v1/admin/training/jobs")
def create_training_job(_: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        rows = connection.execute(
            """SELECT submission_id FROM feedback_submissions
               WHERE review_status = 'approved' AND training_job_no IS NULL
               ORDER BY id ASC"""
        ).fetchall()
        submission_ids = [row["submission_id"] for row in rows]
        samples = training_rows(submission_ids)
        if not samples:
            raise HTTPException(
                status_code=400,
                detail="没有可训练样本：已审核的提交可能都是「仅哈希/仅结果」模式，这类反馈只能统计判定，无法用于训练",
            )
        job_no = f"TR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
        timestamp = now_iso()
        with connection:
            connection.execute(
                """INSERT INTO training_jobs
                   (job_no, status, requested_by, submission_ids, sample_count, created_at)
                   VALUES (?, 'pending', ?, ?, ?, ?)""",
                (job_no, "admin", json.dumps(submission_ids), len(samples), timestamp),
            )
            connection.executemany(
                "UPDATE feedback_submissions SET training_job_no = ? WHERE submission_id = ?",
                [(job_no, submission_id) for submission_id in submission_ids],
            )
    finally:
        connection.close()
    return {
        "job_no": job_no,
        "sample_count": len(samples),
        "submission_count": len(submission_ids),
        "status": "pending",
    }


def reclaim_stale_jobs(connection: sqlite3.Connection) -> None:
    """回收长时间停留在 running 的任务，避免 worker 崩溃后任务永久卡死。"""
    if TRAINING_JOB_TIMEOUT_HOURS <= 0:
        return
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=TRAINING_JOB_TIMEOUT_HOURS)).isoformat().replace("+00:00", "Z")
    with connection:
        connection.execute(
            """UPDATE training_jobs SET status = 'pending', started_at = NULL,
                      note = COALESCE(note, '') || '（超时自动回收）'
               WHERE status = 'running' AND started_at IS NOT NULL AND started_at < ?""",
            (cutoff,),
        )
        connection.execute(
            """UPDATE release_jobs SET status = 'pending', started_at = NULL,
                      note = COALESCE(note, '') || '（超时自动回收）'
               WHERE status = 'running' AND started_at IS NOT NULL AND started_at < ?""",
            (cutoff,),
        )


@app.get("/api/v1/training/jobs/next")
def next_training_job(_: None = Depends(require_training_worker)) -> dict[str, Any]:
    connection = connect_db()
    try:
        reclaim_stale_jobs(connection)
        timestamp = now_iso()
        with connection:
            # 单条 UPDATE ... RETURNING 保证多个 worker 并发时不会领到同一任务
            job = connection.execute(
                """UPDATE training_jobs SET status = 'running', started_at = ?
                   WHERE id = (SELECT id FROM training_jobs WHERE status = 'pending' ORDER BY id ASC LIMIT 1)
                   RETURNING *""",
                (timestamp,),
            ).fetchone()
        if job is None:
            return {"job": None, "samples": []}
        submission_ids = json.loads(job["submission_ids"] or "[]")
        samples = training_rows(submission_ids)
    finally:
        connection.close()
    result = dict(job)
    return {"job": result, "samples": samples}


@app.post("/api/v1/training/jobs/{job_no}/status")
def update_training_job(
    job_no: str,
    payload: TrainingJobStatusRequest,
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    normalized = compact(job_no, 40)
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid job number")
    timestamp = now_iso()
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT * FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="training job not found")
        if job["status"] == "completed":
            raise HTTPException(status_code=409, detail="任务已完成，不能再改写状态")
        with connection:
            connection.execute(
                """UPDATE training_jobs
                   SET status = ?, finished_at = ?, note = ?, model_output = ?, metrics = ?,
                       sample_count = COALESCE(?, sample_count), gate_status = ?, gate_report = ?
                   WHERE job_no = ? AND status = 'running'""",
                (payload.status, timestamp, compact(payload.note, 2000) or None,
                 compact(payload.model_output, 500) or None, compact(payload.metrics, 2000) or None,
                 payload.sample_count, payload.gate_status, compact(payload.gate_report, 2000) or None,
                 normalized),
            )
            updated = connection.execute(
                "SELECT status FROM training_jobs WHERE job_no = ?", (normalized,)
            ).fetchone()["status"]
            if updated != payload.status:
                raise HTTPException(status_code=409, detail="任务状态已变化，请重新领取")
            if payload.status == "failed":
                # 失败的样本退回待训练状态，修复问题后可重新发起任务
                connection.execute(
                    "UPDATE feedback_submissions SET training_job_no = NULL WHERE training_job_no = ?",
                    (normalized,),
                )
    finally:
        connection.close()
    return {"accepted": True, "job_no": normalized, "status": payload.status,
            "gate_status": payload.gate_status}


@app.post("/api/v1/admin/training/jobs/{job_no}/reset")
def reset_training_job(job_no: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    """把卡住或失败的任务重置为待领取；样本绑定保留，避免重复建任务。"""
    normalized = compact(job_no, 40)
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT * FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="training job not found")
        if job["status"] == "completed":
            raise HTTPException(status_code=400, detail="已完成的任务不能重置")
        with connection:
            connection.execute(
                """UPDATE training_jobs SET status = 'pending', started_at = NULL, finished_at = NULL,
                          gate_status = 'pending', gate_report = NULL
                   WHERE job_no = ?""",
                (normalized,),
            )
    finally:
        connection.close()
    return {"accepted": True, "job_no": normalized, "status": "pending"}


def current_manifest_version() -> str:
    path = RELEASE_DIR / "manifest.json"
    if not path.is_file():
        return ""
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("version") or "")
    except (OSError, json.JSONDecodeError):
        return ""


def version_tuple(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", str(value or ""))
    return tuple(int(number) for number in numbers) if numbers else (0,)


@app.post("/api/v1/admin/training/jobs/{job_no}/release")
def create_release_job(
    job_no: str,
    payload: ReleaseRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    normalized = compact(job_no, 40)
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT * FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="training job not found")
        if job["status"] != "completed":
            raise HTTPException(status_code=400, detail="训练尚未完成，不能发版")
        if job["gate_status"] != "passed":
            raise HTTPException(
                status_code=400,
                detail="发布门禁未通过，禁止发版。请在训练任务里查看门禁报告",
            )
        existing = connection.execute(
            "SELECT release_no FROM release_jobs WHERE job_no = ? AND status != 'failed'",
            (normalized,),
        ).fetchone()
        if existing is not None:
            raise HTTPException(status_code=409, detail=f"该训练任务已有发版任务：{existing['release_no']}")
        latest = current_manifest_version()
        if latest and version_tuple(payload.version) <= version_tuple(latest):
            raise HTTPException(
                status_code=400,
                detail=f"版本号必须高于线上当前版本 {latest}",
            )
        pending_same_version = connection.execute(
            "SELECT release_no FROM release_jobs WHERE version = ? AND status IN ('pending', 'running')",
            (payload.version,),
        ).fetchone()
        if pending_same_version is not None:
            raise HTTPException(status_code=409, detail=f"版本 {payload.version} 已有进行中的发版任务")
        release_no = f"RL-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
        timestamp = now_iso()
        with connection:
            connection.execute(
                """INSERT INTO release_jobs
                   (release_no, job_no, version, notes, model_output, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
                (release_no, normalized, payload.version, compact(payload.notes, 1000) or None,
                 job["model_output"], timestamp),
            )
    finally:
        connection.close()
    return {"release_no": release_no, "version": payload.version, "status": "pending"}


@app.get("/api/v1/training/releases/next")
def next_release_job(_: None = Depends(require_training_worker)) -> dict[str, Any]:
    connection = connect_db()
    try:
        reclaim_stale_jobs(connection)
        timestamp = now_iso()
        with connection:
            job = connection.execute(
                """UPDATE release_jobs SET status = 'running', started_at = ?
                   WHERE id = (SELECT id FROM release_jobs WHERE status = 'pending' ORDER BY id ASC LIMIT 1)
                   RETURNING *""",
                (timestamp,),
            ).fetchone()
        if job is None:
            return {"job": None}
    finally:
        connection.close()
    return {"job": dict(job)}


@app.post("/api/v1/training/releases/{release_no}/publish")
async def publish_release(
    release_no: str,
    file: UploadFile = File(...),
    version: str = Form(...),
    notes: str = Form(default=""),
    sha256: str = Form(...),
    size: int = Form(...),
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    normalized = compact(release_no, 40)
    version = compact(version, 40)
    digest = compact(sha256, 64).lower()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise HTTPException(status_code=400, detail="invalid version")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise HTTPException(status_code=400, detail="invalid sha256")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".dmg", ".zip", ".pkg"}:
        raise HTTPException(status_code=400, detail="unsupported package type")
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT * FROM release_jobs WHERE release_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="release job not found")
        if job["status"] != "running":
            raise HTTPException(status_code=409, detail="发版任务不在进行中，不能发布")
        if job["version"] != version:
            raise HTTPException(status_code=400, detail="version does not match release job")
        latest = current_manifest_version()
        if latest and version_tuple(version) <= version_tuple(latest):
            raise HTTPException(status_code=400, detail=f"版本号必须高于线上当前版本 {latest}")
        package_key = f"BidRedact-{version}{suffix}"
        releases_dir = RELEASE_DIR / "releases"
        releases_dir.mkdir(parents=True, exist_ok=True)
        target = releases_dir / package_key
        written = 0
        hasher = hashlib.sha256()
        try:
            with target.open("wb") as stream:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > 1024 * 1024 * 1024:
                        raise HTTPException(status_code=413, detail="package too large")
                    hasher.update(chunk)
                    stream.write(chunk)
        except HTTPException:
            target.unlink(missing_ok=True)
            raise
        except OSError as exc:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"保存安装包失败：{exc}") from exc
        finally:
            await file.close()
        if written != size:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="package size mismatch")
        # 服务端重新计算哈希，避免清单写入错误的 sha256 导致所有客户端校验失败
        actual_digest = hasher.hexdigest()
        if not hmac.compare_digest(actual_digest, digest):
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="sha256 mismatch")
        manifest_path = RELEASE_DIR / "manifest.json"
        manifest = {
            "version": version,
            "download_key": package_key,
            "notes": compact(notes, 1000) or "识别模型更新",
            "published_at": datetime.now(timezone.utc).date().isoformat(),
            "sha256": digest,
            "size": written,
        }
        temp_manifest = manifest_path.with_suffix(".json.tmp")
        temp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp_manifest, manifest_path)
        with connection:
            connection.execute(
                """UPDATE release_jobs
                   SET status = 'completed', package_key = ?, sha256 = ?, size = ?, finished_at = ?
                   WHERE release_no = ?""",
                (package_key, actual_digest, written, now_iso(), normalized),
            )
    finally:
        connection.close()
    return {"accepted": True, "release_no": normalized, "version": version, "package_key": package_key}


@app.post("/api/v1/training/releases/{release_no}/fail")
def fail_release(
    release_no: str,
    payload: ReleaseFailRequest,
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    normalized = compact(release_no, 40)
    connection = connect_db()
    try:
        with connection:
            updated = connection.execute(
                "UPDATE release_jobs SET status = 'failed', note = ?, finished_at = ? WHERE release_no = ? AND status = 'running'",
                (compact(payload.note, 2000) or None, now_iso(), normalized),
            ).rowcount
        if updated == 0:
            raise HTTPException(status_code=409, detail="发版任务不在进行中")
    finally:
        connection.close()
    return {"accepted": True, "release_no": normalized, "status": "failed"}


@app.post("/api/v1/admin/release/jobs/{release_no}/reset")
def reset_release_job(release_no: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    normalized = compact(release_no, 40)
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT * FROM release_jobs WHERE release_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="release job not found")
        if job["status"] == "completed":
            raise HTTPException(status_code=400, detail="已发布的版本不能重置，请提交新版本")
        with connection:
            connection.execute(
                "UPDATE release_jobs SET status = 'pending', started_at = NULL, finished_at = NULL WHERE release_no = ?",
                (normalized,),
            )
    finally:
        connection.close()
    return {"accepted": True, "release_no": normalized, "status": "pending"}


@app.post("/api/v1/training/jobs/{job_no}/artifact")
async def upload_training_artifact(
    job_no: str,
    file: UploadFile = File(...),
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    """训练机上传候选模型压缩包，发版机可从服务端下载，支持训练与打包分机部署。"""
    normalized = compact(job_no, 40)
    if not re.fullmatch(r"TR-[0-9]{8}-[0-9]{6}", normalized):
        raise HTTPException(status_code=400, detail="invalid job number")
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT job_no FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="training job not found")
        artifacts_dir = RELEASE_DIR / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        artifact_key = f"{normalized}.zip"
        target = artifacts_dir / artifact_key
        written = 0
        try:
            with target.open("wb") as stream:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > 512 * 1024 * 1024:
                        raise HTTPException(status_code=413, detail="artifact too large")
                    stream.write(chunk)
        except HTTPException:
            target.unlink(missing_ok=True)
            raise
        finally:
            await file.close()
        with connection:
            connection.execute(
                "UPDATE training_jobs SET artifact_key = ? WHERE job_no = ?",
                (artifact_key, normalized),
            )
    finally:
        connection.close()
    return {"accepted": True, "job_no": normalized, "artifact_key": artifact_key, "size": written}


@app.get("/api/v1/training/jobs/{job_no}/artifact")
def download_training_artifact(job_no: str, _: None = Depends(require_training_worker)) -> FileResponse:
    normalized = compact(job_no, 40)
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT artifact_key FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
    finally:
        connection.close()
    if job is None or not job["artifact_key"]:
        raise HTTPException(status_code=404, detail="artifact not found")
    path = (RELEASE_DIR / "artifacts" / job["artifact_key"]).resolve()
    if (RELEASE_DIR / "artifacts").resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="artifact not found")
    return FileResponse(path, filename=path.name, media_type="application/zip",
                        headers={"Cache-Control": "no-store"})


@app.get("/api/v1/admin/feedback/{submission_id}")
def feedback_detail(submission_id: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    """审核弹窗用：返回提交信息、隐私粒度和逐条反馈内容。"""
    normalized = re.sub(r"[^0-9a-zA-Z_-]", "", submission_id[:64])
    connection = connect_db()
    try:
        submission = connection.execute(
            "SELECT * FROM feedback_submissions WHERE submission_id = ?", (normalized,)
        ).fetchone()
        if submission is None:
            raise HTTPException(status_code=404, detail="feedback not found")
        privacy = connection.execute(
            "SELECT context_mode FROM feedback_submission_privacy WHERE submission_id = ?",
            (normalized,),
        ).fetchone()
        records = connection.execute(
            "SELECT category, entity, decision, context, occurrence_id FROM feedback_records "
            "WHERE submission_id = ? ORDER BY id ASC LIMIT 500",
            (normalized,),
        ).fetchall()
    finally:
        connection.close()
    context_mode = privacy["context_mode"] if privacy is not None else "unknown"
    return {
        "submission": dict(submission),
        "context_mode": context_mode,
        "trainable": context_mode in ("short", "full"),
        "records": [dict(row) for row in records],
    }


@app.get("/admin", include_in_schema=False)
def admin_database_ui() -> Response:
    html = ADMIN_UI_HTML.replace("__TABLES_JSON__", json.dumps(ADMIN_TABLES, ensure_ascii=False))
    html = html.replace("__COLUMN_LABELS_JSON__", json.dumps(ADMIN_COLUMN_LABELS, ensure_ascii=False))
    return Response(content=html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.get("/api/v1/admin/db/tables")
def admin_db_tables(_: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        counts = {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in ADMIN_TABLES
        }
    finally:
        connection.close()
    return {"tables": counts}


@app.get("/api/v1/admin/db/rows/{table}")
def admin_db_rows(
    table: str,
    limit: int = 100,
    offset: int = 0,
    search: str = "",
    filters: str = "",
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    if table not in ADMIN_TABLES:
        raise HTTPException(status_code=404, detail="table not found")
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    connection = connect_db()
    try:
        columns = [row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()]
        clauses: list[str] = []
        params: list[Any] = []
        if table == "orders":
            # 后台订单列表不展示未支付订单
            clauses.append("status != 'pending'")
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            search_clauses = [
                f'CAST("{column}" AS TEXT) LIKE ? ESCAPE \'\\\'' for column in columns
            ]
            search_params = [f"%{escaped}%"] * len(columns)
            # 支持中文状态/类型搜索，如“已支付”“已开具”
            alias_clauses = []
            for column, mapping in ADMIN_FILTER_ALIASES.get(table, {}).items():
                raw = mapping.get(search)
                if raw and column in columns:
                    alias_clauses.append(f'CAST("{column}" AS TEXT) LIKE ?')
                    search_params.append(f"%{raw}%")
            clauses.append("(" + " OR ".join(search_clauses + alias_clauses) + ")")
            params.extend(search_params)
        try:
            parsed_filters = json.loads(filters) if filters else {}
        except json.JSONDecodeError:
            parsed_filters = {}
        if isinstance(parsed_filters, dict):
            aliases = ADMIN_FILTER_ALIASES.get(table, {})
            for column, value in parsed_filters.items():
                if column not in columns:
                    continue
                text = compact(value, 200)
                if not text:
                    continue
                text = aliases.get(column, {}).get(text, text)
                escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                clauses.append(f'CAST("{column}" AS TEXT) LIKE ? ESCAPE \'\\\'')
                params.append(f"%{escaped}%")
        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = connection.execute(f'SELECT COUNT(*) FROM "{table}"{where_sql}', params).fetchone()[0]
        rows = connection.execute(
            f'SELECT * FROM "{table}"{where_sql} ORDER BY rowid DESC LIMIT ? OFFSET ?',
            [*params, limit, offset],
        ).fetchall()
        trials: dict[str, sqlite3.Row] = {}
        subscriptions: dict[str, sqlite3.Row] = {}
        legacy_licensed: set[str] = set()
        event_emails: dict[str, str] = {}
        if table == "order_events" and rows:
            order_ids = [str(row["order_id"]) for row in rows]
            placeholders = ",".join("?" * len(order_ids))
            for order_row in connection.execute(
                f"SELECT id, email FROM orders WHERE id IN ({placeholders})", order_ids
            ):
                event_emails[str(order_row["id"])] = str(order_row["email"])
        if table == "users" and rows:
            emails = [row["email"] for row in rows]
            placeholders = ",".join("?" * len(emails))
            for trial in connection.execute(
                f"SELECT email, code, status, expires_at FROM trial_requests WHERE email IN ({placeholders}) ORDER BY created_at",
                emails,
            ):
                trials[str(trial["email"]).lower()] = trial
            for subscription in connection.execute(
                f"""SELECT email, plan, expires_at FROM subscriptions
                    WHERE email IN ({placeholders}) ORDER BY expires_at DESC""",
                emails,
            ):
                subscriptions.setdefault(str(subscription["email"]).lower(), subscription)
            for legacy in connection.execute(
                f"""SELECT DISTINCT o.email AS email FROM orders o
                    JOIN activations a ON a.order_no = o.order_no
                    WHERE o.status = 'paid' AND o.plan IN ('single', 'dual')
                      AND o.email IN ({placeholders})""",
                emails,
            ):
                legacy_licensed.add(str(legacy["email"]).lower())
    finally:
        connection.close()
    records = []
    if table == "users":
        columns.extend(["试用剩余天数", "授权剩余天数"])
    if table == "trial_requests":
        columns.append("试用剩余天数")
    if table == "order_events":
        columns.append("邮箱")
    for row in rows:
        item = dict(row)
        if table in ("orders", "subscriptions"):
            item["plan"] = plan_label(str(row["plan"]))
        if table == "order_events":
            item["邮箱"] = event_emails.get(str(row["order_id"]), "")
        if table == "trial_requests":
            if row["status"] != "activated":
                item["试用剩余天数"] = "激活后开始计算"
            else:
                days = trial_days_left(row["expires_at"])
                item["试用剩余天数"] = f"{days} 天" if days > 0 else "已过期"
        if table == "users":
            email = str(row["email"]).lower()
            trial = trials.get(email)
            if trial is None:
                item["试用剩余天数"] = "未领取"
            elif trial["status"] != "activated":
                item["试用剩余天数"] = f"未激活 · {trial['code']}"
            else:
                days = trial_days_left(trial["expires_at"])
                item["试用剩余天数"] = (
                    f"{days} 天 · {trial['code']}" if days > 0 else f"已过期 · {trial['code']}"
                )
            subscription = subscriptions.get(email)
            if email in legacy_licensed:
                item["授权剩余天数"] = "永久"
            elif subscription is None:
                item["授权剩余天数"] = "未激活"
            else:
                days = trial_days_left(subscription["expires_at"])
                item["授权剩余天数"] = (
                    f"{days} 天 · 到期 {str(subscription['expires_at'])[:10]}"
                    if days > 0 else "已过期"
                )
        records.append(item)
    return {"table": table, "columns": columns, "rows": records, "total": total}


@app.get("/manifest.json")
def manifest(request: Request) -> JSONResponse:
    path = RELEASE_DIR / "manifest.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="manifest not found")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="invalid manifest") from exc
    download_key = re.sub(r"[^0-9a-zA-Z._-]", "", compact(data.get("download_key"), 200))
    if download_key and re.search(r"\.(zip|dmg|pkg|exe|msi|json)$", download_key, re.I):
        url = str(request.base_url).rstrip("/") + f"/download/{download_key}"
        data["download_url"] = url
        data["url"] = url
    return JSONResponse(data, headers={"Cache-Control": "public, max-age=300"})


@app.get("/download/{key}")
def download_release(key: str) -> FileResponse:
    raw_key = compact(key, 200)
    if not raw_key or "/" in raw_key or ".." in raw_key or not re.search(r"\.(zip|dmg|pkg|exe|msi|json)$", raw_key, re.I):
        raise HTTPException(status_code=400, detail="invalid download key")
    path = (RELEASE_DIR / "releases" / raw_key).resolve()
    if RELEASE_DIR not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="release not found")
    return FileResponse(
        path,
        filename=raw_key,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/v1/auth/request-code")
async def auth_request_code(payload: CodeRequest, request: Request) -> dict[str, Any]:
    email = normalize_email(payload.email)
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="请输入有效邮箱地址")
    if not AUTH_JWT_SECRET or not AUTH_PEPPER:
        raise HTTPException(status_code=500, detail="账号服务未完成配置")
    connection = connect_db()
    try:
        cutoff = iso_after(-600)
        recent = connection.execute(
            "SELECT COUNT(*) AS count FROM auth_codes WHERE email = ? AND created_at > ?", (email, cutoff)
        ).fetchone()["count"]
        if recent >= 5:
            raise HTTPException(status_code=429, detail="验证码发送过于频繁，请 10 分钟后再试")
        existing = connection.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        purpose = "login" if existing else "signup"
        code = f"{random.randrange(1000000):06d}"
        code_hash = sha256_hex(f"{email}:{purpose}:{code}:{AUTH_PEPPER}")
        ip_hash = sha256_hex(f"{request.client.host if request.client else ''}:{AUTH_PEPPER}")
        with connection:
            connection.execute(
                """INSERT INTO auth_codes
                   (id, email, purpose, code_hash, expires_at, attempts, created_ip_hash, created_at)
                   VALUES (?, ?, ?, ?, ?, 0, ?, ?)""",
                (str(uuid.uuid4()), email, purpose, code_hash, iso_after(CODE_TTL_SECONDS), ip_hash, now_iso()),
            )
    finally:
        connection.close()
    try:
        await send_email(email, "遂新脱敏 登录验证码", f"你的遂新脱敏验证码是：{code}\n\n10 分钟内有效。如果不是你本人操作，请忽略这封邮件。")
    except Exception as exc:
        LOGGER.error("%s", exc)
        detail = "验证码邮件发送失败，请稍后重试"
        if "testing emails to your own email address" in str(exc):
            detail = f"Resend 测试模式只能发送到测试账号邮箱：{EMAIL_FROM.replace('onboarding@resend.dev', 'correhcj8@gmail.com')}"
        elif "use our testing email address" in str(exc):
            detail = "Resend 测试模式不支持该邮箱；请使用 correhcj8@gmail.com，或完成发件域名验证后再测试"
        elif "has not been verified" in str(exc):
            detail = "发件域名尚未在 Resend 验证，正式上线前请先完成域名验证"
        raise HTTPException(status_code=500, detail=detail)
    return {"sent": True, "mode": purpose, "expires_in_seconds": CODE_TTL_SECONDS}


@app.post("/api/v1/auth/verify")
async def auth_verify(payload: VerifyRequest) -> dict[str, Any]:
    email = normalize_email(payload.email)
    code = compact(payload.code, 6).replace("\\D", "")
    code = "".join(char for char in code if char.isdigit())[:6]
    if not is_valid_email(email) or len(code) != 6:
        raise HTTPException(status_code=400, detail="请输入有效邮箱和 6 位验证码")
    connection = connect_db()
    try:
        record = connection.execute(
            """SELECT * FROM auth_codes WHERE email = ? AND consumed_at IS NULL AND expires_at > ?
               ORDER BY created_at DESC LIMIT 1""",
            (email, now_iso()),
        ).fetchone()
        if record is None:
            raise HTTPException(status_code=400, detail="验证码无效或已过期")
        if record["attempts"] >= MAX_CODE_ATTEMPTS:
            with connection:
                connection.execute("UPDATE auth_codes SET consumed_at = ? WHERE id = ?", (now_iso(), record["id"]))
            raise HTTPException(status_code=400, detail="尝试次数过多，请重新获取验证码")
        expected_hash = sha256_hex(f"{email}:{record['purpose']}:{code}:{AUTH_PEPPER}")
        if not hmac.compare_digest(expected_hash, record["code_hash"]):
            with connection:
                connection.execute("UPDATE auth_codes SET attempts = attempts + 1 WHERE id = ?", (record["id"],))
            raise HTTPException(status_code=400, detail="验证码不正确")
        timestamp = now_iso()
        with connection:
            connection.execute("UPDATE auth_codes SET consumed_at = ? WHERE id = ?", (timestamp, record["id"]))
            connection.execute(
                """INSERT INTO users (id, email, email_verified, created_at, last_login_at)
                   VALUES (?, ?, 1, ?, ?)
                   ON CONFLICT(email) DO UPDATE SET email_verified = 1, last_login_at = excluded.last_login_at""",
                (str(uuid.uuid4()), email, timestamp, timestamp),
            )
        user = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        cursor = connection.execute(
            "UPDATE orders SET user_id = ?, linked_at = ? WHERE email = ? AND user_id IS NULL",
            (user["id"], timestamp, email),
        )
        trial = ensure_trial(connection, user["id"], email, timestamp)
        connection.commit()
        linked_orders = cursor.rowcount
    finally:
        connection.close()
    return {
        "token": create_token(user),
        "expires_at": iso_after(SESSION_TTL_SECONDS),
        "user": {"id": user["id"], "email": user["email"]},
        "is_new_user": record["purpose"] == "signup",
        "linked_orders": linked_orders,
        "trial": public_trial(trial),
    }


@app.get("/api/v1/auth/me")
def current_user(authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    connection = connect_db()
    try:
        user = connection.execute(
            "SELECT id, email, created_at, last_login_at FROM users WHERE id = ? AND email = ?",
            (session["user_id"], session["email"]),
        ).fetchone()
        if user is None:
            raise HTTPException(status_code=401, detail="登录状态无效")
        license_info: dict[str, Any] = {
            "activated": False,
            "plan_label": "",
            "expires_at": None,
            "days_left": None,
            "permanent": False,
            "expired": False,
        }
        legacy = connection.execute(
            """SELECT 1 FROM orders o JOIN activations a ON a.order_no = o.order_no
               WHERE o.email = ? COLLATE NOCASE AND o.status = 'paid'
                 AND o.plan IN ('single', 'dual') LIMIT 1""",
            (user["email"],),
        ).fetchone()
        if legacy is not None:
            license_info.update({
                "activated": True, "plan_label": "买断版 · 永久", "permanent": True,
            })
        else:
            subscription = connection.execute(
                """SELECT s.plan, s.expires_at FROM subscriptions s
                   JOIN orders o ON o.order_no = s.order_no
                   WHERE s.email = ? COLLATE NOCASE AND o.status = 'paid'
                     AND EXISTS (
                       SELECT 1 FROM activations a
                       JOIN activation_codes c ON c.order_no = a.order_no AND c.code = a.activation_code
                       WHERE a.order_no = s.order_no AND c.revoked_at IS NULL
                     )
                   ORDER BY s.expires_at DESC LIMIT 1""",
                (user["email"],),
            ).fetchone()
            if subscription is not None:
                days = trial_days_left(subscription["expires_at"])
                license_info.update({
                    "activated": True,
                    "plan_label": plan_label(subscription["plan"]),
                    "expires_at": subscription["expires_at"],
                    "days_left": days,
                    "permanent": False,
                    "expired": days <= 0,
                })
    finally:
        connection.close()
    return {
        "user": {
            "id": user["id"],
            "email": user["email"],
            "created_at": user["created_at"],
            "last_login_at": user["last_login_at"],
            "license": license_info,
        }
    }


@app.post("/api/v1/auth/logout")
def logout() -> dict[str, Any]:
    return {"ok": True}


@app.post("/api/v1/orders")
async def create_order(payload: OrderRequest, authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="请填写用于接收订单信息的邮箱")
    if payload.plan not in PLANS:
        raise HTTPException(status_code=400, detail="无效的产品版本")
    if payload.agree is not True:
        raise HTTPException(status_code=400, detail="请阅读并同意用户协议与隐私政策")
    timestamp = now_iso()
    order_id = str(uuid.uuid4())
    order_no = f"BR-{datetime.now(timezone.utc).date().strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
    connection = connect_db()
    try:
        existing_user = connection.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        pending = connection.execute(
            """SELECT * FROM orders
               WHERE email = ? AND plan = ? AND status = 'pending' AND amount_cents = ? AND created_at >= ?
               ORDER BY created_at DESC LIMIT 1""",
            (email, payload.plan, PLANS[payload.plan]["amount_cents"],
             (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat().replace("+00:00", "Z")),
        ).fetchone()
        if pending is not None and not payload.force_new:
            # 24 小时内同邮箱同版本已有未支付订单：直接复用，避免堆叠废单
            return {"order": public_order(pending), "email_sent": False, "reused": True,
                    "warning": "该邮箱已有一笔未支付订单，已为你继续使用该订单，可直接支付。"}
        with connection:
            connection.execute(
                """INSERT INTO orders
                   (id, order_no, email, user_id, plan, amount_cents, currency, status, note, created_at, updated_at, linked_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'CNY', 'pending', ?, ?, ?, ?)""",
                (order_id, order_no, email, existing_user["id"] if existing_user else None, payload.plan,
                 PLANS[payload.plan]["amount_cents"], compact(payload.note, 500) or None, timestamp, timestamp,
                 timestamp if existing_user else None),
            )
            connection.execute(
                "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'created', ?, ?)",
                (str(uuid.uuid4()), order_id, json.dumps({"plan": payload.plan, "email": email, "session": bool(session)}, ensure_ascii=False), timestamp),
            )
        order = connection.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    finally:
        connection.close()
    return {"order": public_order(order), "email_sent": False}


@app.post("/api/v1/orders/lookup")
def lookup_order(payload: LookupRequest) -> dict[str, Any]:
    email = normalize_email(payload.email)
    order_no = compact(payload.order_no, 40).upper()
    if not is_valid_email(email) or not order_no:
        raise HTTPException(status_code=400, detail="请填写下单邮箱和订单号")
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE email = ? AND order_no = ?", (email, order_no)).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到匹配订单")
        payload = public_order(order, connection)
        payload.update(order_state(connection, order_no))
    finally:
        connection.close()
    return {"order": payload}


MOBILE_AGENT = re.compile(r"Android|iPhone|iPad|iPod|Mobile|HarmonyOS", re.I)


def site_base_url(request: Request) -> str:
    configured = os.environ.get("SITE_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    return str(request.base_url).rstrip("/")


def confirm_order_paid(connection: sqlite3.Connection, order: sqlite3.Row, provider: str, reference: str | None) -> sqlite3.Row:
    if order["status"] != "pending":
        return connection.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()
    timestamp = now_iso()
    devices = max(1, int(plan_meta(order["plan"]).get("devices", 1)))
    codes: list[str] = []
    while len(codes) < devices:
        candidate = new_activation_code()
        if connection.execute("SELECT 1 FROM activation_codes WHERE code = ?", (candidate,)).fetchone():
            continue
        codes.append(candidate)
    with connection:
        changed = connection.execute(
            """UPDATE orders SET status = 'paid', paid_at = ?, updated_at = ?, payment_provider = ?, payment_ref = ?,
               activation_code = ?
               WHERE id = ? AND status = 'pending'""",
            (timestamp, timestamp, provider, reference, codes[0], order["id"]),
        ).rowcount
        if changed:
            for slot, code in enumerate(codes, 1):
                connection.execute(
                    "INSERT INTO activation_codes (id, order_no, code, slot, device_limit, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                    (str(uuid.uuid4()), order["order_no"], code, slot, timestamp),
                )
            connection.execute(
                "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'paid', ?, ?)",
                (str(uuid.uuid4()), order["id"], reference, timestamp),
            )
    return connection.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()


@app.post("/api/v1/orders/{order_no}/pay")
def pay_order(
    order_no: str,
    payload: PayRequest,
    request: Request,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    clean_no = compact(order_no, 40).upper()
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (clean_no,)).fetchone()
    finally:
        connection.close()
    if order is None:
        raise HTTPException(status_code=404, detail="未找到订单")
    if email != order["email"]:
        raise HTTPException(status_code=403, detail="请使用下单邮箱或登录账号发起支付")
    if order["status"] == "paid":
        return {"paid": True, "pay_url": ""}
    if order["status"] != "pending":
        raise HTTPException(status_code=409, detail="订单当前状态不可支付，请重新下单")
    if ALIPAY_CLIENT is None:
        raise HTTPException(status_code=503, detail="支付宝支付尚未配置，请稍后再试或联系支持邮箱")
    wap = payload.channel == "wap" or (
        payload.channel is None and bool(MOBILE_AGENT.search(request.headers.get("user-agent", "")))
    )
    base = site_base_url(request)
    pay_url = ALIPAY_CLIENT.pay_url(
        order_no=order["order_no"],
        total_amount=f"{order['amount_cents'] / 100:.2f}",
        subject=f"遂新脱敏 {plan_label(order['plan'])} 授权",
        notify_url=f"{base}/api/v1/payments/alipay/notify",
        return_url=f"{base}/api/v1/payments/alipay/return",
        wap=wap,
    )
    return {"paid": False, "pay_url": pay_url}


@app.post("/api/v1/orders/repurchase-check")
def repurchase_check(payload: RepurchaseRequest, authorization: str = Header(default="")) -> dict[str, Any]:
    """下单前软提示：该邮箱是否已经买过（只返回次数，不泄露订单号）"""
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="请填写用于接收订单信息的邮箱")
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT plan, COUNT(*) AS total FROM orders WHERE email = ? AND status = 'paid' GROUP BY plan",
            (email,),
        ).fetchall()
    finally:
        connection.close()
    plans = [{"plan": row["plan"], "label": plan_label(row["plan"]), "count": row["total"]} for row in rows]
    return {"has_paid": bool(plans), "plans": plans}


@app.post("/api/v1/orders/{order_no}/qr")
def create_order_qr(
    order_no: str,
    payload: PayRequest,
    request: Request,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    """页面内扫码支付：二维码内容是手机网站支付的收银台链接"""
    clean_no = compact(order_no, 40).upper()
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (clean_no,)).fetchone()
    finally:
        connection.close()
    if order is None:
        raise HTTPException(status_code=404, detail="未找到订单")
    if email != order["email"]:
        raise HTTPException(status_code=403, detail="请使用下单邮箱或登录账号发起支付")
    if order["status"] == "paid":
        return {"paid": True, "qr_code": ""}
    if order["status"] != "pending":
        raise HTTPException(status_code=409, detail="订单当前状态不可支付，请重新下单")
    if ALIPAY_CLIENT is None:
        raise HTTPException(status_code=503, detail="支付宝支付尚未配置，请稍后再试或联系支持邮箱")
    base = site_base_url(request)
    # 线上商户无法使用当面付（线下产品），二维码里放的是「手机网站支付」的收银台链接，
    # 用户用支付宝 App 扫码后会在 App 内直接打开手机收银台完成付款
    qr_target = ALIPAY_CLIENT.pay_url(
        order_no=order["order_no"],
        total_amount=f"{order['amount_cents'] / 100:.2f}",
        subject=f"遂新脱敏 {plan_label(order['plan'])} 授权",
        notify_url=f"{base}/api/v1/payments/alipay/notify",
        return_url=f"{base}/api/v1/payments/alipay/return",
        wap=True,
    )
    return {"paid": False, "qr_code": qr_target}


@app.post("/api/v1/activations")
def activate_license(payload: ActivationRequest) -> dict[str, Any]:
    """客户端激活上报：记录激活时间与机器码，用于「是否已激活」判断"""
    code = payload.code.strip().upper()
    machine = compact(payload.machine_id, 120)
    if not code or not machine:
        return {"ok": False, "error": "请提供激活码与机器码"}
    connection = connect_db()
    try:
        code_row = connection.execute(
            "SELECT * FROM activation_codes WHERE code = ?", (code,)
        ).fetchone()
        if code_row is not None:
            order = connection.execute(
                "SELECT * FROM orders WHERE order_no = ? AND status = 'paid'", (code_row["order_no"],)
            ).fetchone()
        else:
            order = connection.execute(
                "SELECT * FROM orders WHERE activation_code = ? AND status = 'paid'", (code,)
            ).fetchone()
        if code_row is not None and code_row["revoked_at"]:
            return {"ok": False, "error": "该激活码已退款，无法激活"}
        if order is None:
            # 试用码：激活后绑定单机，重复激活幂等
            trial = connection.execute(
                "SELECT * FROM trial_requests WHERE code = ? AND status IN ('issued', 'activated')", (code,)
            ).fetchone()
            if trial is None:
                return {"ok": False, "error": "激活码无效或订单未支付"}
            if trial["activated_machine"] == machine:
                return {"ok": True, "order_no": trial["code"], "devices_used": 1,
                        "devices_limit": 1, "already_active": True, "trial": True}
            if trial["activated_machine"]:
                return {"ok": False, "error": "试用码已绑定其他设备，请联系支持邮箱解绑"}
            timestamp = now_iso()
            expires_at = trial_expires_at(timestamp, int(trial["duration_days"] or TRIAL_DAYS))
            with connection:
                connection.execute(
                    "UPDATE trial_requests SET status = 'activated', activated_at = ?, activated_machine = ?, "
                    "expires_at = ? WHERE id = ?",
                    (timestamp, machine, expires_at, trial["id"]),
                )
            return {"ok": True, "order_no": trial["code"], "devices_used": 1, "devices_limit": 1, "trial": True}
        if has_pending_refund(connection, order["order_no"]):
            return {"ok": False, "error": "该订单正在退款审核中，请等待审核结果后再激活"}
        limit = int(code_row["device_limit"]) if code_row is not None else max(1, int(plan_meta(order["plan"]).get("devices", 1)))
        machines = {
            row["machine_id"]
            for row in connection.execute(
                "SELECT machine_id FROM activations WHERE order_no = ? AND activation_code = ?",
                (order["order_no"], code),
            )
        }
        if machine in machines:
            return {"ok": True, "order_no": order["order_no"], "devices_used": len(machines),
                    "devices_limit": limit, "already_active": True}
        if len(machines) >= limit:
            return {"ok": False, "error": f"该激活码已绑定 {limit} 台设备，如需换机请先解绑",
                    "devices_used": len(machines), "devices_limit": limit}
        timestamp = now_iso()
        try:
            with connection:
                connection.execute(
                    """INSERT INTO activations (id, order_id, order_no, activation_code, machine_id, version, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (str(uuid.uuid4()), order["id"], order["order_no"], code, machine,
                     compact(payload.version, 40) or None, timestamp),
                )
                used = connection.execute(
                    "SELECT COUNT(*) AS total FROM activations WHERE order_no = ? AND activation_code = ?",
                    (order["order_no"], code),
                ).fetchone()["total"]
                if used > limit:
                    raise DeviceLimitExceeded()
                connection.execute(
                    "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'activated', ?, ?)",
                    (str(uuid.uuid4()), order["id"], machine, timestamp),
                )
        except DeviceLimitExceeded:
            return {"ok": False, "error": f"该激活码已绑定 {limit} 台设备，如需换机请先解绑",
                    "devices_limit": limit}
        except sqlite3.IntegrityError:
            return {"ok": True, "order_no": order["order_no"], "devices_used": len(machines),
                    "devices_limit": limit, "already_active": True}
        return {"ok": True, "order_no": order["order_no"], "devices_used": len(machines) + 1, "devices_limit": limit}
    finally:
        connection.close()


@app.post("/api/v1/orders/refund-request")
def request_refund(payload: RefundRequestPayload, authorization: str = Header(default="")) -> dict[str, Any]:
    """未激活的激活码可单独退款；整单未激活也可整单退款"""
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    order_no = compact(payload.order_no, 40).upper()
    code = compact(payload.activation_code, 80).upper()
    if not is_valid_email(email) or not order_no:
        raise HTTPException(status_code=400, detail="请填写下单邮箱与订单号")
    connection = connect_db()
    try:
        order = connection.execute(
            "SELECT * FROM orders WHERE order_no = ? AND email = ?", (order_no, email)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到匹配订单")
        if order["status"] != "paid":
            raise HTTPException(status_code=400, detail="仅已支付订单可申请退款")
        codes = order_activation_codes(connection, order)
        slot: int | None = None
        if code:
            target = next((item for item in codes if item["code"] == code), None)
            if target is None:
                raise HTTPException(status_code=404, detail="激活码不属于该订单")
            if target["activated_devices"] > 0:
                raise HTTPException(status_code=400, detail="该激活码已使用，不支持退款")
            if target["refunded"]:
                existing = connection.execute(
                    "SELECT * FROM refund_requests WHERE order_no = ? AND activation_code = ?", (order_no, code)
                ).fetchone()
                return {
                    "refund": public_refund(existing),
                    "created": False,
                    "auto_refunded": existing["status"] == "approved" if existing else False,
                    "message": existing["handled_note"] if existing else "",
                }
            slot = int(target["slot"])
            amount_cents = int(target["amount_cents"])
            invoice = connection.execute(
                "SELECT 1 FROM invoices WHERE order_no = ? AND status IN ('pending', 'issued') "
                "AND (activation_code = ? OR activation_code IS NULL) LIMIT 1",
                (order_no, code),
            ).fetchone()
            if invoice is not None:
                raise HTTPException(status_code=400, detail="该激活码的发票已申请或已开具，请先联系支持邮箱处理发票")
        else:
            devices = connection.execute(
                "SELECT COUNT(DISTINCT machine_id) AS total FROM activations WHERE order_no = ?", (order_no,)
            ).fetchone()["total"]
            if devices:
                raise HTTPException(status_code=400, detail="请选择要退款的未激活激活码")
            existing_refund = connection.execute(
                "SELECT 1 FROM refund_requests WHERE order_no = ? LIMIT 1", (order_no,)
            ).fetchone()
            if existing_refund is not None:
                raise HTTPException(status_code=400, detail="该订单已有退款记录，请对未退款的激活码单独申请")
            invoice = connection.execute(
                "SELECT 1 FROM invoices WHERE order_no = ? AND status IN ('pending', 'issued') LIMIT 1", (order_no,)
            ).fetchone()
            if invoice is not None:
                raise HTTPException(status_code=400, detail="该订单已申请或已开具发票，请先联系支持邮箱处理发票")
            amount_cents = order["amount_cents"]
        existing = connection.execute(
            "SELECT * FROM refund_requests WHERE order_no = ? AND "
            + ("activation_code = ?" if code else "activation_code IS NULL"),
            (order_no, code) if code else (order_no,),
        ).fetchone()
        if existing is not None:
            return {
                "refund": public_refund(existing),
                "created": False,
                "auto_refunded": existing["status"] == "approved",
                "message": existing["handled_note"] or "",
            }
        paid_at_raw = order["paid_at"] or order["created_at"]
        paid_at = datetime.fromisoformat(str(paid_at_raw).replace("Z", "+00:00"))
        if (datetime.now(timezone.utc) - paid_at).days >= REFUND_WINDOW_DAYS:
            raise HTTPException(status_code=400, detail=f"已超过 {REFUND_WINDOW_DAYS} 天退款申请期，请联系支持邮箱")
        timestamp = now_iso()
        refund_no = f"RF-{datetime.now(timezone.utc).date().strftime('%Y%m%d')}-{random.randrange(100000):06d}"
        with connection:
            connection.execute(
                """INSERT INTO refund_requests
                   (id, refund_no, order_id, order_no, activation_code, slot, email, amount_cents, reason, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (str(uuid.uuid4()), refund_no, order["id"], order_no, code or None, slot, email, amount_cents,
                 compact(payload.reason, 500) or None, timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'refund_requested', ?, ?)",
                (str(uuid.uuid4()), order["id"], refund_no, timestamp),
            )
        refund = connection.execute("SELECT * FROM refund_requests WHERE refund_no = ?", (refund_no,)).fetchone()
        auto_refunded, message = auto_refund(connection, order, refund)
        refund = connection.execute("SELECT * FROM refund_requests WHERE refund_no = ?", (refund_no,)).fetchone()
    finally:
        connection.close()
    return {"refund": public_refund(refund), "created": True, "auto_refunded": auto_refunded, "message": message}


def apply_refund_success(connection: sqlite3.Connection, order: sqlite3.Row, refund: sqlite3.Row, timestamp: str) -> None:
    """退款成功后的订单与激活码状态更新；部分退款只作废对应激活码"""
    code = refund["activation_code"]
    if code:
        connection.execute(
            "UPDATE activation_codes SET revoked_at = ?, refund_no = ? WHERE order_no = ? AND code = ?",
            (timestamp, refund["refund_no"], order["order_no"], code),
        )
        remaining = connection.execute(
            "SELECT COUNT(*) AS total FROM activation_codes WHERE order_no = ? AND revoked_at IS NULL",
            (order["order_no"],),
        ).fetchone()["total"]
        primary = connection.execute(
            "SELECT code FROM activation_codes WHERE order_no = ? AND revoked_at IS NULL ORDER BY slot LIMIT 1",
            (order["order_no"],),
        ).fetchone()
        if remaining == 0:
            connection.execute(
                "UPDATE orders SET status = 'refunded', activation_code = NULL, updated_at = ? WHERE id = ?",
                (timestamp, order["id"]),
            )
        else:
            connection.execute(
                "UPDATE orders SET activation_code = ?, updated_at = ? WHERE id = ?",
                (primary["code"] if primary else None, timestamp, order["id"]),
            )
        connection.execute(
            "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'code_refunded', ?, ?)",
            (str(uuid.uuid4()), order["id"], refund["refund_no"], timestamp),
        )
    else:
        connection.execute(
            "UPDATE orders SET status = 'refunded', activation_code = NULL, updated_at = ? WHERE id = ?",
            (timestamp, order["id"]),
        )
        connection.execute(
            "UPDATE activation_codes SET revoked_at = ?, refund_no = ? WHERE order_no = ? AND revoked_at IS NULL",
            (timestamp, refund["refund_no"], order["order_no"]),
        )
        connection.execute(
            "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'refunded', ?, ?)",
            (str(uuid.uuid4()), order["id"], refund["refund_no"], timestamp),
        )


def auto_refund(connection: sqlite3.Connection, order: sqlite3.Row, refund: sqlite3.Row,
                revoke: bool = True) -> tuple[bool, str]:
    """7 天内且未激活的订单走支付宝原路自动退款；失败则保留 pending 转人工"""
    if ALIPAY_CLIENT is None:
        return False, "支付宝未配置，已转人工审核"
    if order["payment_provider"] != "alipay" or not order["payment_ref"]:
        return False, "缺少支付宝交易信息，已转人工审核"
    try:
        body = ALIPAY_CLIENT.refund(
            order_no=order["order_no"],
            amount=f"{refund['amount_cents'] / 100:.2f}",
            refund_no=refund["refund_no"],
            reason=refund["reason"] or "",
        )
    except AlipayError as exc:
        LOGGER.warning("自动退款失败 %s：%s (%s)", refund["refund_no"], exc, exc.code)
        return False, f"自动退款失败，已转人工审核（{exc}）"
    except Exception as exc:
        LOGGER.warning("自动退款异常 %s：%s", refund["refund_no"], exc)
        return False, "自动退款异常，已转人工审核"
    if str(body.get("fund_change", "")).upper() != "Y":
        LOGGER.warning("自动退款未产生资金变动 %s：%s", refund["refund_no"], body.get("msg"))
        return False, "支付宝未确认退款，已转人工审核"
    timestamp = now_iso()
    with connection:
        connection.execute(
            "UPDATE refund_requests SET status = 'approved', handled_at = ?, handled_note = ?, updated_at = ? WHERE id = ?",
            (timestamp, "系统自动原路退款", timestamp, refund["id"]),
        )
        if revoke:
            apply_refund_success(connection, order, refund, timestamp)
    return True, f"已通过支付宝原路退款 ¥{refund['amount_cents'] / 100:.2f}"


@app.post("/api/v1/admin/refunds/{refund_no}")
def decide_refund(
    refund_no: str,
    payload: RefundDecision,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    if not ADMIN_TOKEN or bearer_token(authorization) != ADMIN_TOKEN:
        raise HTTPException(status_code=401, detail="unauthorized")
    clean_no = compact(refund_no, 40).upper()
    timestamp = now_iso()
    connection = connect_db()
    try:
        refund = connection.execute("SELECT * FROM refund_requests WHERE refund_no = ?", (clean_no,)).fetchone()
        if refund is None:
            raise HTTPException(status_code=404, detail="未找到退款申请")
        if refund["status"] != "pending":
            raise HTTPException(status_code=409, detail="该退款申请已处理，不可重复操作")
        order = connection.execute("SELECT * FROM orders WHERE id = ?", (refund["order_id"],)).fetchone()
        if payload.status == "approved" and order is not None:
            if refund["activation_code"]:
                used = connection.execute(
                    "SELECT COUNT(*) AS total FROM activations WHERE order_no = ? AND activation_code = ?",
                    (order["order_no"], refund["activation_code"]),
                ).fetchone()["total"]
            else:
                used = connection.execute(
                    "SELECT COUNT(DISTINCT machine_id) AS total FROM activations WHERE order_no = ?",
                    (order["order_no"],),
                ).fetchone()["total"]
            if used:
                raise HTTPException(
                    status_code=409,
                    detail="该激活码已激活设备，不能批准退款；如需拒绝请填写原因后驳回",
                )
        with connection:
            connection.execute(
                "UPDATE refund_requests SET status = ?, handled_at = ?, handled_note = ?, updated_at = ? WHERE id = ?",
                (payload.status, timestamp, compact(payload.note, 300) or None, timestamp, refund["id"]),
            )
            if payload.status == "approved" and order is not None:
                apply_refund_success(connection, order, refund, timestamp)
        updated = connection.execute("SELECT * FROM refund_requests WHERE id = ?", (refund["id"],)).fetchone()
    finally:
        connection.close()
    return {"refund": public_refund(updated)}


@app.post("/api/activate")
def client_activate(payload: ClientActivateRequest) -> dict[str, Any]:
    """客户端激活：签发离线可校验的 Ed25519 许可证，并记录激活设备"""
    code = payload.code.strip().upper()
    machine = compact(payload.machine_code, 120)
    if not code or not machine:
        raise HTTPException(status_code=400, detail="请提供激活码与机器码")
    connection = connect_db()
    try:
        code_row = connection.execute(
            "SELECT * FROM activation_codes WHERE code = ?", (code,)
        ).fetchone()
        if code_row is not None:
            order = connection.execute(
                "SELECT * FROM orders WHERE order_no = ? AND status = 'paid'", (code_row["order_no"],)
            ).fetchone()
        else:
            order = connection.execute(
                "SELECT * FROM orders WHERE activation_code = ? AND status = 'paid'", (code,)
            ).fetchone()
        if code_row is not None and code_row["revoked_at"]:
            raise HTTPException(status_code=400, detail="该激活码已退款，无法激活")
        if order is None:
            # 试用码：绑定单机，重复激活幂等
            trial = connection.execute(
                "SELECT * FROM trial_requests WHERE code = ? AND status IN ('issued', 'activated')", (code,)
            ).fetchone()
            if trial is None:
                raise HTTPException(status_code=404, detail="激活码无效或订单未支付")
            if trial["activated_machine"] and trial["activated_machine"] != machine:
                raise HTTPException(status_code=409, detail="试用码已绑定其他设备，请联系支持邮箱解绑")
            already_activated = trial["activated_machine"] == machine
            if not already_activated:
                timestamp = now_iso()
                expires_at = trial_expires_at(timestamp, int(trial["duration_days"] or TRIAL_DAYS))
                with connection:
                    connection.execute(
                        "UPDATE trial_requests SET status = 'activated', activated_at = ?, activated_machine = ?, "
                        "expires_at = ? WHERE id = ?",
                        (timestamp, machine, expires_at, trial["id"]),
                    )
                trial = connection.execute("SELECT * FROM trial_requests WHERE id = ?", (trial["id"],)).fetchone()
            return {"license": issue_trial_license(trial, machine), "already_activated": already_activated}
        if has_pending_refund(connection, order["order_no"]):
            raise HTTPException(status_code=409, detail="该订单正在退款审核中，请等待审核结果后再激活")
        limit = int(code_row["device_limit"]) if code_row is not None else max(1, int(plan_meta(order["plan"]).get("devices", 1)))
        machines = {
            row["machine_id"]
            for row in connection.execute(
                "SELECT machine_id FROM activations WHERE order_no = ? AND activation_code = ?",
                (order["order_no"], code),
            )
        }
        already_activated = machine in machines
        if not already_activated and len(machines) >= limit:
            raise HTTPException(status_code=409, detail=f"该激活码已绑定 {limit} 台设备，如需换机请先解绑")
        # 先签发再落库：签发失败（如私钥未配置）不应留下「已激活」记录
        license_data = issue_license(order, machine, connection)
        if not already_activated:
            timestamp = now_iso()
            try:
                with connection:
                    connection.execute(
                        """INSERT INTO activations (id, order_id, order_no, activation_code, machine_id, version, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), order["id"], order["order_no"], code, machine,
                         compact(payload.app_version, 40) or None, timestamp),
                    )
                    used = connection.execute(
                        "SELECT COUNT(*) AS total FROM activations WHERE order_no = ? AND activation_code = ?",
                        (order["order_no"], code),
                    ).fetchone()["total"]
                    if used > limit:
                        raise DeviceLimitExceeded()
                    connection.execute(
                        "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'activated', ?, ?)",
                        (str(uuid.uuid4()), order["id"], machine, timestamp),
                    )
            except DeviceLimitExceeded:
                raise HTTPException(status_code=409, detail=f"该激活码已绑定 {limit} 台设备，如需换机请先解绑")
            except sqlite3.IntegrityError:
                pass  # 并发下同一机器已写入，视为已激活
        return {"license": license_data, "already_activated": already_activated}
    finally:
        connection.close()


@app.post("/api/heartbeat")
def client_heartbeat(payload: HeartbeatRequest) -> dict[str, Any]:
    """客户端心跳：校验许可证与设备绑定，返回续签许可证"""
    connection = connect_db()
    try:
        order_no = compact(payload.license_id, 40).upper()
        machine = compact(payload.machine_code, 120)
        order = connection.execute(
            "SELECT * FROM orders WHERE order_no = ?", (order_no,)
        ).fetchone()
        if order is None:
            trial = connection.execute(
                "SELECT * FROM trial_requests WHERE code = ? AND status IN ('issued', 'activated') AND activated_machine = ?",
                (order_no, machine),
            ).fetchone()
            if trial is None:
                raise HTTPException(status_code=404, detail="订单不存在或未支付")
            return {"license": issue_trial_license(trial, machine)}
        bound = connection.execute(
            "SELECT 1 FROM activations WHERE order_no = ? AND machine_id = ?", (order_no, machine)
        ).fetchone()
        if bound is None:
            raise HTTPException(status_code=403, detail="许可证与设备不匹配")
        machine_codes = connection.execute(
            "SELECT code, revoked_at FROM activation_codes WHERE order_no = ? AND code IN "
            "(SELECT activation_code FROM activations WHERE order_no = ? AND machine_id = ?)",
            (order_no, order_no, machine),
        ).fetchall()
        if order["status"] != "paid" or (machine_codes and all(row["revoked_at"] for row in machine_codes)):
            # 订单已退款或该设备使用的激活码已作废：若本机试用仍有效则回退到试用，否则下发已过期许可证
            trial = connection.execute(
                "SELECT * FROM trial_requests WHERE activated_machine = ? AND status IN ('issued', 'activated') "
                "ORDER BY expires_at DESC LIMIT 1",
                (machine,),
            ).fetchone()
            trial_expires = parse_iso(trial["expires_at"]) if trial is not None else None
            if trial is not None and trial_expires is not None and trial_expires > datetime.now(timezone.utc):
                return {"license": issue_trial_license(trial, machine), "fallback": "trial"}
            return {"license": issue_expired_license(order, machine), "revoked": True}
        return {"license": issue_license(order, machine, connection)}
    finally:
        connection.close()


@app.post("/api/v1/payments/alipay/notify", include_in_schema=False)
async def alipay_notify(request: Request) -> Response:
    try:
        form = await request.form()
    except Exception as exc:
        LOGGER.warning("支付宝异步通知解析失败：%s", exc)
        return PlainTextResponse("failure", status_code=400)
    params = {key: str(value) for key, value in form.items()}
    if ALIPAY_CLIENT is None or not ALIPAY_CLIENT.verify(params):
        LOGGER.warning("支付宝异步通知验签失败")
        return PlainTextResponse("failure", status_code=400)
    if params.get("app_id") != ALIPAY_CLIENT.app_id:
        LOGGER.warning("支付宝异步通知 app_id 不匹配")
        return PlainTextResponse("failure", status_code=400)
    if params.get("trade_status") not in {"TRADE_SUCCESS", "TRADE_FINISHED"}:
        return PlainTextResponse("success")
    order_no = (params.get("out_trade_no") or "").strip().upper()
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (order_no,)).fetchone()
        if order is None:
            LOGGER.warning("支付宝异步通知未找到订单 %s", order_no)
            return PlainTextResponse("failure", status_code=404)
        if order["status"] == "paid":
            return PlainTextResponse("success")
        try:
            paid_amount = Decimal(params.get("total_amount") or "0")
        except InvalidOperation:
            return PlainTextResponse("failure", status_code=400)
        if paid_amount != Decimal(order["amount_cents"]) / 100:
            LOGGER.warning("支付宝异步通知金额不符 %s: %s", order_no, params.get("total_amount"))
            return PlainTextResponse("failure", status_code=400)
        updated = confirm_order_paid(connection, order, "alipay", params.get("trade_no"))
    finally:
        connection.close()
    try:
        await send_email(updated["email"], f"遂新脱敏 订单确认 {updated['order_no']}", order_email_content(updated))
    except Exception as exc:
        LOGGER.error("%s", exc)
    return PlainTextResponse("success")


@app.get("/api/v1/payments/alipay/return", include_in_schema=False)
def alipay_return(request: Request) -> Response:
    params = dict(request.query_params)
    order_no = (params.get("out_trade_no") or "").strip().upper()
    if ALIPAY_CLIENT is None or not ALIPAY_CLIENT.verify(params):
        LOGGER.warning("支付宝同步返回验签失败 %s", order_no)
    target = f"/buy?order={quote(order_no)}" if order_no else "/buy"
    return RedirectResponse(url=target, status_code=303)


@app.get("/api/v1/orders/mine")
def my_orders(authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT * FROM orders WHERE (user_id = ? OR email = ?) AND status != 'pending' ORDER BY created_at DESC LIMIT 100",
            (session["user_id"], session["email"]),
        ).fetchall()
        orders = []
        for row in rows:
            item = public_order(row, connection)
            item.update(order_state(connection, row["order_no"]))
            orders.append(item)
    finally:
        connection.close()
    return {"orders": orders}


@app.get("/api/v1/trials/me")
def my_trial(authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    connection = connect_db()
    try:
        trial = connection.execute(
            "SELECT * FROM trial_requests WHERE user_id = ? OR email = ? ORDER BY created_at DESC LIMIT 1",
            (session["user_id"], session["email"]),
        ).fetchone()
    finally:
        connection.close()
    return {"trial": public_trial(trial) if trial else None}


@app.post("/api/v1/trials/request")
def request_trial(authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    timestamp = now_iso()
    connection = connect_db()
    try:
        existing = connection.execute(
            "SELECT * FROM trial_requests WHERE user_id = ? OR email = ? ORDER BY created_at DESC LIMIT 1",
            (session["user_id"], session["email"]),
        ).fetchone()
        with connection:
            trial = ensure_trial(connection, session["user_id"], session["email"], timestamp)
    finally:
        connection.close()
    return {"trial": public_trial(trial), "created": existing is None}


@app.post("/api/v1/user-feedback")
def submit_user_feedback(
    payload: UserFeedbackRequest,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="请先登录")
    content = payload.content.strip()
    if len(content) < 5:
        raise HTTPException(status_code=400, detail="反馈内容至少 5 个字")
    feedback_no = f"FB-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
    timestamp = now_iso()
    connection = connect_db()
    try:
        with connection:
            connection.execute(
                """INSERT INTO user_feedback
                   (feedback_no, user_id, email, category, content, contact, app_version, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?)""",
                (feedback_no, session["user_id"], session["email"], payload.category, content,
                 compact(payload.contact, 100) or None, compact(payload.app_version, 40) or None, timestamp),
            )
        row = connection.execute("SELECT * FROM user_feedback WHERE feedback_no = ?", (feedback_no,)).fetchone()
    finally:
        connection.close()
    return {"feedback": public_user_feedback(row)}


@app.get("/api/v1/user-feedback/mine")
def my_user_feedback(authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="请先登录")
    connection = connect_db()
    try:
        rows = connection.execute(
            """SELECT * FROM user_feedback
               WHERE user_id = ? OR email = ? ORDER BY created_at DESC LIMIT 20""",
            (session["user_id"], session["email"]),
        ).fetchall()
    finally:
        connection.close()
    return {"feedbacks": [public_user_feedback(row) for row in rows]}


@app.post("/api/v1/admin/user-feedback/{feedback_no}")
def handle_user_feedback(
    feedback_no: str,
    payload: AdminUserFeedbackRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    normalized = compact(feedback_no, 40)
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid feedback number")
    handled_at = now_iso() if payload.status == "handled" else None
    connection = connect_db()
    try:
        with connection:
            cursor = connection.execute(
                "UPDATE user_feedback SET status = ?, admin_note = ?, handled_at = ? WHERE feedback_no = ?",
                (payload.status, compact(payload.admin_note, 500) or None, handled_at, normalized),
            )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="feedback not found")
    finally:
        connection.close()
    return {"accepted": True, "feedback_no": normalized, "status": payload.status}


@app.post("/api/v1/invoices")
async def request_invoice(payload: InvoiceRequest, authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    receive_email = normalize_email(payload.receive_email or email)
    if not is_valid_email(email) or not is_valid_email(receive_email):
        raise HTTPException(status_code=400, detail="请填写有效的下单邮箱和接收邮箱")
    if payload.title_type not in {"personal", "company"}:
        raise HTTPException(status_code=400, detail="发票抬头类型无效")
    if payload.title_type == "company" and not re.fullmatch(r"[0-9A-Z]{18}", payload.taxpayer_id.strip().upper() or ""):
        raise HTTPException(status_code=400, detail="单位抬头必须填写 18 位纳税人识别号")
    if payload.agree is not True:
        raise HTTPException(status_code=400, detail="请确认发票信息准确")
    order_no = compact(payload.order_no, 40).upper()
    invoice_no = f"INV-{datetime.now(timezone.utc).date().strftime('%Y%m%d')}-{random.randrange(100000):06d}"
    resubmitted = False
    connection = connect_db()
    try:
        order = connection.execute(
            "SELECT * FROM orders WHERE order_no = ? AND email = ?", (order_no, email)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到匹配订单")
        if order["status"] != "paid":
            raise HTTPException(status_code=400, detail="仅已支付订单可申请开票")
        state = invoice_state(connection, order)
        if state["has_pending_invoice"]:
            raise HTTPException(status_code=409, detail="该订单有开票申请正在处理，请等待处理结果")
        if state["invoiceable_cents"] <= 0:
            raise HTTPException(status_code=400, detail="激活码未使用（下载客户端后可激活使用），不支持开票")
        amount_cents = state["invoice_remaining_cents"]
        if amount_cents <= 0:
            raise HTTPException(status_code=409, detail="当前已激活的激活码已全部开票，如需重新开票请联系支持邮箱")
        latest_invoice = connection.execute(
            "SELECT * FROM invoices WHERE order_no = ? ORDER BY created_at DESC, updated_at DESC LIMIT 1",
            (order_no,),
        ).fetchone()
        if latest_invoice is not None and latest_invoice["status"] == "rejected":
            # 驳回后允许修改信息重新提交，但只允许再提交一次（驳回两次后不再接受）
            if int(latest_invoice["reject_count"] or 0) >= 2:
                raise HTTPException(status_code=400, detail="该发票申请已驳回两次，不再支持重新提交，请联系支持邮箱")
            invoice_no = latest_invoice["invoice_no"]
            resubmitted = True
            with connection:
                connection.execute(
                    """UPDATE invoices SET title_type = ?, title = ?, taxpayer_id = ?, receive_email = ?,
                       phone = ?, remark = ?, amount_cents = ?, activation_code = NULL, slot = NULL,
                       status = 'pending', reject_reason = NULL, provider = NULL,
                       invoice_number = NULL, invoice_url = NULL, issued_at = NULL, updated_at = ?
                       WHERE id = ?""",
                    (
                        payload.title_type, compact(payload.title, 200), payload.taxpayer_id.strip().upper() or None,
                        receive_email, compact(payload.phone, 40) or None, compact(payload.remark, 300) or None,
                        amount_cents, now_iso(), latest_invoice["id"],
                    ),
                )
        else:
            with connection:
                connection.execute(
                    """INSERT INTO invoices
                       (id, invoice_no, order_no, activation_code, slot, user_id, email, amount_cents, currency,
                        title_type, title, taxpayer_id, receive_email, phone, remark, status, created_at, updated_at)
                       VALUES (?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                    (
                        str(uuid.uuid4()), invoice_no, order_no, order["user_id"], email,
                        amount_cents, order["currency"], payload.title_type, compact(payload.title, 200),
                        payload.taxpayer_id.strip().upper() or None, receive_email,
                        compact(payload.phone, 40) or None, compact(payload.remark, 300) or None,
                        timestamp := now_iso(), timestamp,
                    ),
                )
        invoice = connection.execute(
            "SELECT * FROM invoices WHERE invoice_no = ?", (invoice_no,)
        ).fetchone()
    finally:
        connection.close()
    try:
        await send_email(
            receive_email,
            f"遂新脱敏 发票申请确认 {invoice_no}",
            f"订单 {order_no} 的数电票申请已{'重新' if resubmitted else ''}提交。\n"
            f"开票金额：¥{invoice['amount_cents'] / 100:.2f}\n"
            f"申请编号：{invoice_no}\n状态：待开具。\n我们会在开具完成后发送发票链接。",
        )
    except Exception as exc:
        LOGGER.error("invoice email failed: %s", exc)
    return {"invoice": public_invoice(invoice)}


@app.post("/api/v1/invoices/{invoice_no}/cancel")
def cancel_invoice(
    invoice_no: str,
    payload: InvoiceCancelRequest,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    """撤销尚未开具的发票申请"""
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    clean_no = compact(invoice_no, 40).upper()
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="请填写申请开票时使用的邮箱")
    connection = connect_db()
    try:
        invoice = connection.execute("SELECT * FROM invoices WHERE invoice_no = ?", (clean_no,)).fetchone()
        if invoice is None:
            raise HTTPException(status_code=404, detail="未找到发票申请")
        if normalize_email(invoice["email"]) != email:
            raise HTTPException(status_code=403, detail="邮箱与开票申请不匹配")
        if invoice["status"] != "pending":
            raise HTTPException(status_code=409, detail="仅待开具的发票申请可以撤销")
        timestamp = now_iso()
        with connection:
            connection.execute(
                "UPDATE invoices SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (timestamp, invoice["id"]),
            )
        updated = connection.execute("SELECT * FROM invoices WHERE id = ?", (invoice["id"],)).fetchone()
    finally:
        connection.close()
    return {"invoice": public_invoice(updated)}


@app.get("/api/v1/invoices/mine")
def my_invoices(authorization: str = Header(default="")) -> dict[str, Any]:
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT * FROM invoices WHERE user_id = ? OR email = ? ORDER BY created_at DESC LIMIT 100",
            (session["user_id"], session["email"]),
        ).fetchall()
    finally:
        connection.close()
    return {"invoices": [public_invoice(row) for row in rows]}


@app.get("/api/v1/notifications")
def my_notifications(authorization: str = Header(default="")) -> dict[str, Any]:
    """个人中心与意见反馈的红点数量：发票状态变化、反馈处理变化"""
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    email = normalize_email(session["email"])
    connection = connect_db()
    try:
        user = connection.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        invoice_seen = user["invoice_seen_at"] if user is not None else None
        feedback_seen = user["feedback_seen_at"] if user is not None else None
        invoice_rows = connection.execute(
            """SELECT invoice_no, order_no FROM invoices
               WHERE email = ? COLLATE NOCASE AND status IN ('issued', 'rejected')
                 AND (? IS NULL OR updated_at > ?)""",
            (email, invoice_seen, invoice_seen),
        ).fetchall()
        feedback_rows = connection.execute(
            """SELECT feedback_no FROM user_feedback
               WHERE email = ? COLLATE NOCASE AND status = 'handled'
                 AND (? IS NULL OR handled_at > ?)""",
            (email, feedback_seen, feedback_seen),
        ).fetchall()
    finally:
        connection.close()
    return {
        "invoice_count": len(invoice_rows),
        "feedback_count": len(feedback_rows),
        "total": len(invoice_rows) + len(feedback_rows),
        "invoice_nos": [row["invoice_no"] for row in invoice_rows],
        "invoice_order_nos": sorted({row["order_no"] for row in invoice_rows}),
        "feedback_nos": [row["feedback_no"] for row in feedback_rows],
    }


@app.post("/api/v1/notifications/{kind}/read")
def mark_notifications_read(kind: str, authorization: str = Header(default="")) -> dict[str, Any]:
    if kind not in {"invoice", "feedback"}:
        raise HTTPException(status_code=400, detail="通知类型无效")
    session = read_session(authorization)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    column = "invoice_seen_at" if kind == "invoice" else "feedback_seen_at"
    timestamp = now_iso()
    connection = connect_db()
    try:
        with connection:
            updated = connection.execute(
                f"UPDATE users SET {column} = ? WHERE id = ?", (timestamp, session["user_id"])
            )
        if updated.rowcount == 0:
            raise HTTPException(status_code=404, detail="未找到用户")
    finally:
        connection.close()
    return {"ok": True, "kind": kind, "seen_at": timestamp}


@app.get("/api/v1/admin/invoices/export.csv")
def export_pending_invoices(_: None = Depends(require_admin_token)) -> Response:
    connection = connect_db()
    try:
        rows = connection.execute(
            """SELECT invoice_no, order_no, amount_cents, currency, title_type,
                      title, taxpayer_id, receive_email, phone, remark, created_at
               FROM invoices WHERE status = 'pending'
               ORDER BY created_at ASC LIMIT 500"""
        ).fetchall()
    finally:
        connection.close()
    headers = ["申请编号", "订单号", "金额(元)", "抬头类型", "抬头名称",
               "纳税人识别号", "接收邮箱", "手机号", "备注", "申请时间"]
    lines = [",".join(headers)]
    for row in rows:
        amount = f"{row['amount_cents'] / 100:.2f}"
        lines.append(",".join([
            csv_safe_cell(row["invoice_no"]), csv_safe_cell(row["order_no"]), csv_safe_cell(amount),
            csv_safe_cell("企业单位" if row["title_type"] == "company" else "个人"),
            csv_safe_cell(row["title"]), csv_safe_cell(row["taxpayer_id"] or ""),
            csv_safe_cell(row["receive_email"]), csv_safe_cell(row["phone"] or ""),
            csv_safe_cell(row["remark"] or ""), csv_safe_cell(row["created_at"]),
        ]))
    body = "\ufeff" + "\r\n".join(lines) + "\r\n"
    filename = f"bidredact-invoices-{datetime.now(timezone.utc).date().isoformat()}.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": attachment_disposition(filename), "Cache-Control": "no-store"},
    )


@app.post("/api/v1/admin/invoices/{invoice_no}")
async def update_invoice(
    invoice_no: str,
    payload: AdminInvoiceRequest,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    require_admin_token(authorization)
    clean_no = compact(invoice_no, 40).upper()
    timestamp = now_iso()
    connection = connect_db()
    try:
        invoice = connection.execute("SELECT * FROM invoices WHERE invoice_no = ?", (clean_no,)).fetchone()
        if invoice is None:
            raise HTTPException(status_code=404, detail="invoice not found")
        if payload.status == "issued" and not payload.invoice_number.strip():
            raise HTTPException(status_code=400, detail="开具时必须填写数电票号码")
        if payload.status == "rejected" and not payload.note.strip():
            raise HTTPException(status_code=400, detail="驳回时必须填写驳回原因")
        with connection:
            connection.execute(
                """UPDATE invoices SET status = ?, provider = ?, invoice_number = ?, invoice_url = ?,
                   reject_reason = CASE WHEN ? = 'rejected' THEN ? ELSE NULL END,
                   reject_count = CASE WHEN ? = 'rejected' AND status != 'rejected' THEN reject_count + 1 ELSE reject_count END,
                   updated_at = ?, issued_at = CASE WHEN ? = 'issued' THEN ? ELSE issued_at END
                   WHERE invoice_no = ?""",
                (payload.status, compact(payload.provider, 60) or None, compact(payload.invoice_number, 80) or None,
                 compact(payload.invoice_url, 500) or None, payload.status, compact(payload.note, 300) or None,
                 payload.status, timestamp, payload.status, timestamp, clean_no),
            )
        updated = connection.execute("SELECT * FROM invoices WHERE invoice_no = ?", (clean_no,)).fetchone()
    finally:
        connection.close()
    if payload.status == "issued" and invoice["status"] != "issued":
        try:
            await send_email(
                updated["receive_email"],
                f"遂新脱敏 电子发票已开具 {updated['invoice_no']}",
                f"您的发票已开具完成。\n订单号：{updated['order_no']}\n数电票号码：{updated['invoice_number']}\n"
                + (f"发票链接：{updated['invoice_url']}\n" if updated["invoice_url"] else "")
                + "电子发票已由税务系统同步发送至本邮箱，也可登录电子税务局 App「税务数字账户」下载。",
            )
        except Exception as exc:
            LOGGER.error("invoice issued email failed: %s", exc)
    if payload.status == "rejected" and invoice["status"] != "rejected":
        try:
            await send_email(
                updated["receive_email"],
                f"遂新脱敏 发票申请需修改 {updated['invoice_no']}",
                f"您的发票申请未通过审核。\n订单号：{updated['order_no']}\n申请编号：{updated['invoice_no']}\n"
                f"驳回原因：{updated['reject_reason'] or '开票信息不完整'}\n"
                "请登录官网「个人中心 - 我的订单」修改开票信息后重新提交。",
            )
        except Exception as exc:
            LOGGER.error("invoice rejected email failed: %s", exc)
    return {"invoice": public_invoice(updated)}


@app.post("/api/v1/admin/trials/{trial_id}")
async def update_trial(
    trial_id: str,
    payload: AdminTrialRequest,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    require_admin_token(authorization)
    clean_id = compact(trial_id, 64)
    timestamp = now_iso()
    connection = connect_db()
    try:
        trial = connection.execute("SELECT * FROM trial_requests WHERE id = ?", (clean_id,)).fetchone()
        if trial is None:
            raise HTTPException(status_code=404, detail="trial not found")
        with connection:
            connection.execute(
                """UPDATE trial_requests SET status = ?, code = ?, duration_days = ?, expires_at = ?,
                   issued_at = CASE WHEN ? = 'issued' THEN ? ELSE issued_at END WHERE id = ?""",
                (payload.status, compact(payload.code, 60) or None, payload.duration_days,
                 compact(payload.expires_at, 40) or None, payload.status, timestamp, clean_id),
            )
        updated = connection.execute("SELECT * FROM trial_requests WHERE id = ?", (clean_id,)).fetchone()
    finally:
        connection.close()
    return {"trial": public_trial(updated)}


@app.post("/api/v1/admin/orders/{order_no}")
async def mark_order_paid(
    order_no: str,
    request: Request,
    authorization: str = Header(default=""),
    x_payment_provider: str = Header(default="", alias="X-Payment-Provider"),
    x_payment_ref: str = Header(default="", alias="X-Payment-Ref"),
) -> dict[str, Any]:
    if not ADMIN_TOKEN or bearer_token(authorization) != ADMIN_TOKEN:
        raise HTTPException(status_code=401, detail="unauthorized")
    clean_no = compact(order_no, 40).upper()
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (clean_no,)).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="order not found")
        updated = confirm_order_paid(
            connection, order,
            compact(x_payment_provider, 40) or "manual",
            compact(x_payment_ref, 100) or None,
        )
    finally:
        connection.close()
    try:
        await send_email(updated["email"], f"遂新脱敏 订单确认 {updated['order_no']}", order_email_content(updated))
    except Exception as exc:
        LOGGER.error("%s", exc)
    return {"order": public_order(updated)}


@app.get("/api/v1/admin/orders/{order_no}/refund-info")
def admin_refund_info(order_no: str, authorization: str = Header(default="")) -> dict[str, Any]:
    """手动退款弹窗所需的订单与激活码状态"""
    require_admin_token(authorization)
    clean_no = compact(order_no, 40).upper()
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (clean_no,)).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到订单")
        codes = order_activation_codes(connection, order)
        refund_status_by_code = {
            str(row["activation_code"]): str(row["status"])
            for row in connection.execute(
                "SELECT activation_code, status FROM refund_requests WHERE order_no = ? AND activation_code IS NOT NULL",
                (clean_no,),
            )
        }
        for item in codes:
            item["refund_status"] = refund_status_by_code.get(item["code"])
        invoice_blocked = connection.execute(
            "SELECT 1 FROM invoices WHERE order_no = ? AND status IN ('pending', 'issued') LIMIT 1",
            (clean_no,),
        ).fetchone() is not None
        pending_refund = connection.execute(
            "SELECT 1 FROM refund_requests WHERE order_no = ? AND status = 'pending' LIMIT 1",
            (clean_no,),
        ).fetchone() is not None
    finally:
        connection.close()
    return {
        "order": {
            "order_no": order["order_no"],
            "email": order["email"],
            "amount_cents": order["amount_cents"],
            "currency": order["currency"],
            "status": order["status"],
        },
        "codes": codes,
        "invoice_blocked": invoice_blocked,
        "pending_refund": pending_refund,
    }


@app.post("/api/v1/admin/orders/{order_no}/refund")
def admin_refund_order(
    order_no: str,
    payload: AdminOrderRefundRequest,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    """管理员手动退款：对已使用且未退款的激活码调用支付宝原路退款，成功后才作废激活码"""
    require_admin_token(authorization)
    clean_no = compact(order_no, 40).upper()
    code = compact(payload.activation_code, 80).upper()
    connection = connect_db()
    try:
        order = connection.execute("SELECT * FROM orders WHERE order_no = ?", (clean_no,)).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到订单")
        if order["status"] != "paid":
            raise HTTPException(status_code=400, detail="仅已支付订单可退款")
        invoice = connection.execute(
            "SELECT 1 FROM invoices WHERE order_no = ? AND status IN ('pending', 'issued') LIMIT 1",
            (clean_no,),
        ).fetchone()
        if invoice is not None:
            raise HTTPException(status_code=409, detail="该订单已开票或开票处理中，不能退款")
        pending = connection.execute(
            "SELECT 1 FROM refund_requests WHERE order_no = ? AND status = 'pending' LIMIT 1",
            (clean_no,),
        ).fetchone()
        if pending is not None:
            raise HTTPException(status_code=409, detail="该订单已有待审核退款申请，请先到退款申请中处理")
        codes = order_activation_codes(connection, order)
        refunded_codes = {
            str(row["activation_code"])
            for row in connection.execute(
                "SELECT activation_code FROM refund_requests WHERE order_no = ? AND activation_code IS NOT NULL "
                "AND status IN ('pending', 'approved')",
                (clean_no,),
            )
        }
        if code:
            target = next((item for item in codes if item["code"] == code), None)
            if target is None:
                raise HTTPException(status_code=404, detail="激活码不属于该订单")
            if target["activated_devices"] == 0:
                raise HTTPException(status_code=400, detail="该激活码未使用，请由用户自行申请退款")
            if target["refunded"] or code in refunded_codes:
                raise HTTPException(status_code=400, detail="该激活码已退款")
            targets = [target]
        else:
            # 双设备订单中未使用的激活码跳过，仅处理已使用且未退款的激活码
            targets = [
                item for item in codes
                if item["activated_devices"] > 0 and not item["refunded"] and item["code"] not in refunded_codes
            ]
        if not targets:
            raise HTTPException(status_code=400, detail="没有可退款的已使用激活码")
        timestamp = now_iso()
        note = compact(payload.note, 300) or "管理员手动退款"
        refund_ids: list[str] = []
        failures: list[str] = []
        for target in targets:
            refund_no = f"RF-{datetime.now(timezone.utc).date().strftime('%Y%m%d')}-{random.randrange(100000):06d}"
            refund_id = str(uuid.uuid4())
            with connection:
                connection.execute(
                    """INSERT INTO refund_requests
                       (id, refund_no, order_id, order_no, activation_code, slot, email, amount_cents, reason,
                        status, handled_at, handled_note, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, ?, ?)""",
                    (refund_id, refund_no, order["id"], clean_no, target["code"], target["slot"],
                     order["email"], target["amount_cents"], "管理员手动退款", timestamp, timestamp),
                )
                connection.execute(
                    "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'refund_manual', ?, ?)",
                    (str(uuid.uuid4()), order["id"],
                     f"{target['code']} · {refund_no} · ¥{target['amount_cents'] / 100:.2f}", timestamp),
                )
            refund_row = connection.execute(
                "SELECT * FROM refund_requests WHERE id = ?", (refund_id,)
            ).fetchone()
            refunded, message = auto_refund(connection, order, refund_row, revoke=payload.revoke_codes)
            if refunded:
                with connection:
                    connection.execute(
                        "UPDATE refund_requests SET handled_note = ? WHERE id = ?",
                        (f"{note}；{message}", refund_id),
                    )
            else:
                with connection:
                    connection.execute(
                        "UPDATE refund_requests SET handled_note = ? WHERE id = ?",
                        (message, refund_id),
                    )
                failures.append(f"{target['code']}：{message}")
            refund_ids.append(refund_id)
        refunds = [
            public_refund(connection.execute("SELECT * FROM refund_requests WHERE id = ?", (rid,)).fetchone())
            for rid in refund_ids
        ]
        updated = connection.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()
    finally:
        connection.close()
    if failures:
        raise HTTPException(status_code=502, detail="；".join(failures))
    return {"refunds": refunds, "order": public_order(updated), "revoked": payload.revoke_codes}
