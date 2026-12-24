from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import math
import os
import random
import re
import secrets
import sqlite3
import urllib.error
import urllib.request
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.utils import formatdate
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterator, Literal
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
# 过渡期兜底：修复版客户端（标记落在记录指定的出现位置，webapp.py 用 span_start 而非 find 重定位）
# 已在 b9c0cb9 合入源码但尚未打包发版；线上 ≤1.0.30 的安装包都不含该修复，故门槛必须 > 1.0.30。
# 下个发版版本号（预期 1.0.31）发布时，与此处同步：修复版客户端发版时与 webapp.APP_VERSION 对齐。
CLIENT_MARKER_FIX_VERSION = (1, 0, 31)
# 两类被跳过的云端样本分开计数：truncated=标记切片与实体不同串；misaligned=旧版客户端重复实体错位
MARKER_TRUNCATED_SKIPS = 0
MARKER_MISALIGNED_SKIPS = 0
# 观察期计数：偏移式导入里被自动修正的 span 数（严格口径切换前先观察一个周期）
AUTO_REPAIRED_SPANS = 0


def _version_tuple(value: Any) -> tuple[int, ...]:
    """把 "1.0.20" 解析成 (1,0,20)；空串或非法值按 (0,) 处理（一律视作旧版）。"""
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(part) for part in parts[:3]) or (0,)


def marker_skip_reason(context: str, entity: str, recorded: str, app_version: Any) -> str | None:
    """判断云端标记是否可信：truncated=切片与记录实体不同串，misaligned=旧版客户端标错位置。

    同一实体在上下文出现多次时，旧版客户端的 find() 会把标记标到第一次出现处，
    此时标记切片与记录实体仍同串，内容比较恒为真、兜底失效；只能按「旧版本 + 多次出现」丢弃。
    出现次数在去掉标记后的 plain 上统计，与客户端 find() 的作用域一致。
    """
    if not recorded:
        return None
    if entity != recorded:
        return "truncated"
    if _version_tuple(app_version) >= CLIENT_MARKER_FIX_VERSION:
        return None
    start = context.find("⟦")
    end = context.find("⟧", start + 1) if start >= 0 else -1
    if start < 0 or end <= start + 1:
        return None
    plain = context[:start] + entity + context[end + 1:]
    return "misaligned" if plain.count(recorded) > 1 else None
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
# 与 redactor.CATEGORIES 的 30 个类别 key 保持一致；后台独立部署，不依赖客户端代码
VALID_CATEGORIES = {
    "COMPANY", "PERSON", "PHONE", "IDCARD", "BANK", "EMAIL", "ADDRESS",
    "AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST", "FINANCE_METRIC",
    "REG_CAPITAL", "AMOUNT_DEPOSIT", "MATERIAL_SPEC", "GOV_UNIT", "PUBLIC_PLACE",
    "CODE", "CREDITCODE", "IDENTITY", "CONTACT", "ORGCODE", "DOCNO",
    "PROJECTNAME", "FINANCE", "CERT", "VEHICLE", "DATE", "BRAND", "BANK_BRANCH",
}
VALID_DECISIONS = {"accept", "reject"}
FEEDBACK_CONTEXT_MODES = {"hash", "result", "short", "full"}
# 高风险领域禁止上传原文与上下文，服务端强制降级为 hash 模式
FEEDBACK_HIGH_RISK_DOMAINS = {"legal", "finance_audit", "trade_cross_border", "medical_health"}
# 手动导入训练样本：实体位置标记符与单次导入文件大小上限（30MB）
TRAINING_SAMPLE_MARKER_OPEN = "⟦"
TRAINING_SAMPLE_MARKER_CLOSE = "⟧"
TRAINING_SAMPLE_IMPORT_MAX = 30 * 1024 * 1024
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
# 可售套餐固定为 单/双设备 × 4 档期限，后台只允许改原价与折扣价
SELLABLE_PLAN_KEYS = tuple(PLANS)

# 官网首页轮播 Banner 与客户端公告
SITE_MEDIA_DIR = DATA_DIR / "site-banners"
MAX_SITE_BANNERS = 8
SITE_BANNER_MAX_BYTES = 4 * 1024 * 1024
SITE_BANNER_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
}
ANNOUNCEMENT_LEVELS = {"info", "warning", "important"}


def _detect_image_suffix(head: bytes) -> str | None:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None


def _seed_site_plans(connection: sqlite3.Connection) -> None:
    timestamp = now_iso()
    for index, (key, meta) in enumerate(PLANS.items()):
        connection.execute(
            """INSERT INTO site_plans
               (plan_key, label, devices, days, original_cents, price_cents, sort_order, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(plan_key) DO NOTHING""",
            (key, meta["label"], meta["devices"], meta["days"],
             meta["amount_cents"], meta["amount_cents"], index, timestamp),
        )


def plan_meta(plan_key: str, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
    """套餐元数据以数据库为准（后台可改价），未配置时回退到内置默认值。"""
    if plan_key in LEGACY_PLANS:
        return LEGACY_PLANS[plan_key]
    owned = connection is None
    if connection is None:
        connection = connect_db()
    try:
        row = connection.execute(
            "SELECT * FROM site_plans WHERE plan_key = ?", (plan_key,)
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    finally:
        if owned:
            connection.close()
    if row is not None:
        return {
            "label": row["label"],
            "amount_cents": int(row["price_cents"]),
            "original_cents": int(row["original_cents"]),
            "devices": int(row["devices"]),
            "days": int(row["days"]),
        }
    return PLANS.get(plan_key) or {}


GIFT_PLAN_PATTERN = re.compile(r"^gift_(\d{1,4})d$")
GIFT_MAX_DAYS = 3650


def gift_plan_key(days: int) -> str:
    return f"gift_{int(days)}d"


def gift_days_from_plan(plan_key: str) -> int | None:
    match = GIFT_PLAN_PATTERN.match(plan_key or "")
    return int(match.group(1)) if match else None


def plan_label(plan_key: str) -> str:
    days = gift_days_from_plan(plan_key)
    if days is not None:
        return f"管理员赠送 · {days} 天"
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


def issue_expired_license(order: sqlite3.Row | dict[str, Any], machine: str) -> dict[str, Any]:
    """退款、解绑或删除授权时签发已过期许可证，让客户端联网后立即失效"""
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
    existing = connection.execute(
        "SELECT * FROM subscriptions WHERE order_no = ?", (order["order_no"],)
    ).fetchone()
    if existing is not None:
        return existing
    meta = PLANS.get(order["plan"]) or {}
    days = int(meta.get("days") or 0)
    if not days:
        # 管理员自定义赠送按 gift_<天数>d 计价，天数直接来自订单套餐标识
        days = gift_days_from_plan(order["plan"]) or 0
    if not days:
        return None  # 买断老订单保持永久授权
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
    expires = base + timedelta(days=days + bonus)
    timestamp = now_iso()
    try:
        with connection:
            connection.execute(
                """INSERT INTO subscriptions
                   (id, order_id, order_no, user_id, email, plan, duration_days, bonus_days, starts_at, expires_at, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), order["id"], order["order_no"], order["user_id"], order["email"],
                 order["plan"], days, bonus,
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
    SITE_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    connection = connect_db()
    try:
        for schema_file in ("schema.sql", "schema-auth-orders.sql", "schema-feedback-privacy.sql"):
            connection.executescript((ROOT / schema_file).read_text(encoding="utf-8"))
        _seed_site_plans(connection)
        invoice_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(invoices)").fetchall()
        }
        for column, ddl in (("reject_reason", "TEXT"), ("reject_count", "INTEGER NOT NULL DEFAULT 0"),
                            ("activation_code", "TEXT"), ("slot", "INTEGER"),
                            ("invoice_type", "TEXT NOT NULL DEFAULT 'normal'")):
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
            ("progress", "REAL NOT NULL DEFAULT 0"),
            ("progress_note", "TEXT"),
            ("source_job_nos", "TEXT NOT NULL DEFAULT '[]'"),
            ("sample_ids", "TEXT NOT NULL DEFAULT '[]'"),
            ("preview_at", "TEXT"),
            ("preview_note", "TEXT"),
        ):
            if training_columns and column not in training_columns:
                connection.execute(f"ALTER TABLE training_jobs ADD COLUMN {column} {ddl}")
        release_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(release_jobs)").fetchall()
        }
        for column, ddl in (
            ("progress", "REAL NOT NULL DEFAULT 0"),
            ("progress_note", "TEXT"),
            ("platform", "TEXT NOT NULL DEFAULT 'macos'"),
            ("group_no", "TEXT"),
        ):
            if release_columns and column not in release_columns:
                connection.execute(f"ALTER TABLE release_jobs ADD COLUMN {column} {ddl}")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS preview_tasks (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   task_no TEXT NOT NULL UNIQUE,
                   job_no TEXT NOT NULL,
                   status TEXT NOT NULL DEFAULT 'pending',
                   port INTEGER,
                   note TEXT,
                   created_at TEXT NOT NULL,
                   started_at TEXT,
                   finished_at TEXT
               )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_preview_tasks_status ON preview_tasks(status, id)"
        )
        sample_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(training_samples)").fetchall()
        }
        for column in ("deleted_at", "delete_batch"):
            if sample_columns and column not in sample_columns:
                connection.execute(f"ALTER TABLE training_samples ADD COLUMN {column} TEXT")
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
            # 导入批次审计：修正/跳过计数必须落库，否则"观察一个周期"无从谈起
            connection.execute(
                """CREATE TABLE IF NOT EXISTS training_import_stats (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       created_at TEXT NOT NULL,
                       parsed INTEGER NOT NULL DEFAULT 0,
                       inserted INTEGER NOT NULL DEFAULT 0,
                       restored INTEGER NOT NULL DEFAULT 0,
                       skipped_duplicate INTEGER NOT NULL DEFAULT 0,
                       auto_repaired INTEGER NOT NULL DEFAULT 0,
                       error_lines INTEGER NOT NULL DEFAULT 0
                   )"""
            )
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


ANNOUNCEMENT_FONT_SIZES = {12, 14, 16, 18, 20, 24, 28, 32}
ANNOUNCEMENT_FONT_WEIGHTS = {"400", "500", "600", "700", "800"}


def announcement_span_style(attributes: list[tuple[str, str | None]]) -> str:
    declarations = dict(attributes).get("style") or ""
    size: int | None = None
    weight = ""
    for declaration in declarations.split(";"):
        name, separator, value = declaration.partition(":")
        if not separator:
            continue
        name = name.strip().lower()
        value = value.strip().lower()
        if name == "font-size":
            match = re.fullmatch(r"(\d{1,2})(?:px)?", value)
            if match and int(match.group(1)) in ANNOUNCEMENT_FONT_SIZES:
                size = int(match.group(1))
        elif name == "font-weight":
            if value == "normal":
                value = "400"
            elif value == "bold":
                value = "700"
            if value in ANNOUNCEMENT_FONT_WEIGHTS:
                weight = value
    styles = []
    if size is not None:
        styles.append(f"font-size:{size}px")
    if weight:
        styles.append(f"font-weight:{weight}")
    return ";".join(styles)


class AnnouncementSanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.stack: list[str] = []
        self.suppressed = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "iframe", "object", "embed"}:
            self.suppressed += 1
            return
        if self.suppressed:
            return
        if tag in {"p", "div"}:
            self.parts.append("<p>")
            self.stack.append("p")
        elif tag == "br":
            self.parts.append("<br>")
        elif tag in {"strong", "b"}:
            self.parts.append("<strong>")
            self.stack.append("strong")
        elif tag == "span":
            style = announcement_span_style(attrs)
            if style:
                self.parts.append(f'<span style="{style}">')
                self.stack.append("span")
            else:
                self.stack.append("")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "iframe", "object", "embed"}:
            if self.suppressed:
                self.suppressed -= 1
            return
        if self.suppressed:
            return
        expected = "p" if tag in {"p", "div"} else "strong" if tag in {"strong", "b"} else "span" if tag == "span" else ""
        if not expected or expected not in self.stack:
            return
        while self.stack:
            current = self.stack.pop()
            if current:
                self.parts.append(f"</{current}>")
            if current == expected:
                break

    def handle_data(self, data: str) -> None:
        if self.suppressed:
            return
        text = html.escape(data, quote=False).replace("\r\n", "\n").replace("\r", "\n")
        self.parts.append(text.replace("\n", "<br>"))

    def close(self) -> None:
        super().close()
        while self.stack:
            current = self.stack.pop()
            if current:
                self.parts.append(f"</{current}>")


def normalize_announcement_body(value: Any) -> str:
    parser = AnnouncementSanitizer()
    parser.feed(str(value or ""))
    parser.close()
    result = "".join(parser.parts).strip()
    if len(result) > 4000:
        raise HTTPException(status_code=400, detail="公告正文排版后不能超过 4000 个字符，请适当精简")
    return result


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
        "payment_provider": order["payment_provider"],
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
        "invoice_type": invoice["invoice_type"],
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


class TrainingJobProgressRequest(BaseModel):
    """worker 上报训练进度（0-100，保留一位小数）与当前阶段说明。"""

    progress: float = Field(ge=0, le=100)
    note: str = Field(default="", max_length=200)


class TrainingSampleBulkDeleteRequest(BaseModel):
    """批量删除手动导入样本：ids 指定多条，或 delete_all 清空整个样本池。"""

    ids: list[int] = Field(default_factory=list)
    delete_all: bool = False


class TrainingSampleRestoreRequest(BaseModel):
    """按删除批次撤销软删除。"""

    batch: str = Field(min_length=1, max_length=80)


class TrainingJobBulkCancelRequest(BaseModel):
    """批量取消训练任务：job_nos 指定多个，或 cancel_all 取消全部可取消任务。"""

    job_nos: list[str] = Field(default_factory=list)
    cancel_all: bool = False


class TrainingJobMergeRequest(BaseModel):
    """选择多个已完成任务，合并其样本重新训练并重新执行发布门禁。"""

    job_nos: list[str] = Field(default_factory=list)


class ReleaseRequest(BaseModel):
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    notes: str = Field(default="", max_length=1000)
    # 指定平台（macos / windows）。不填则自动补发尚未发布的平台
    platforms: list[str] = Field(default_factory=list)


class PreviewStatusRequest(BaseModel):
    """preview_worker 上报候选模型预览状态：running 起服务中，completed 已就绪。"""

    status: Literal["running", "completed", "failed"]
    port: int | None = Field(default=None, ge=1, le=65535)
    note: str = Field(default="", max_length=1000)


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


class SitePlanPriceRequest(BaseModel):
    key: str = Field(max_length=40)
    original_cents: int = Field(ge=0, le=10_000_000)
    price_cents: int = Field(ge=0, le=10_000_000)


class SitePlansUpdateRequest(BaseModel):
    plans: list[SitePlanPriceRequest] = Field(default_factory=list)


class SiteBannerUpdateRequest(BaseModel):
    title: str = Field(default="", max_length=120)
    sort_order: int = 0
    active: bool = True


class AnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=12000)
    level: Literal["info", "warning", "important"] = "info"
    active: bool = True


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


class DeviceTransferRequest(BaseModel):
    order_no: str = Field(default="", max_length=40)
    activation_code: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=254)
    reason: str = Field(default="", max_length=300)


class DeviceTransferDecision(BaseModel):
    status: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=300)


class InvoiceRequest(BaseModel):
    order_no: str = Field(max_length=40)
    activation_code: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=254)
    title_type: str = Field(default="company", max_length=20)
    invoice_type: str = Field(default="normal", max_length=20)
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
    "device_transfer_requests": "换机申请",
    "trial_requests": "试用资格",
    "feedback_submissions": "识别反馈提交",
    "feedback_records": "识别反馈记录",
    "training_samples": "训练样本",
    "feedback_submission_privacy": "识别反馈隐私",
    "training_jobs": "模型训练",
    "release_jobs": "发版任务",
    "user_feedback": "用户反馈",
    "site_plans": "价格配置",
    "site_banners": "Banner 管理",
    "announcements": "客户端公告",
}

ADMIN_MANAGED_TABLES = {
    "orders", "subscriptions", "activation_codes", "activations", "trial_requests",
    "invoices", "refund_requests", "order_events", "auth_codes",
    "users", "user_feedback",
}
# 试用激活码不单独删除，只在删除用户时随订单、发票等一并级联清理
ADMIN_DELETABLE_TABLES = ADMIN_MANAGED_TABLES - {"trial_requests"}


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
        "title_type": "抬头类型", "invoice_type": "发票类型", "title": "抬头", "taxpayer_id": "纳税人识别号",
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
    "activations": {
        "id": "记录 ID", "order_id": "订单 ID", "order_no": "订单号",
        "activation_code": "激活码", "machine_id": "设备机器码", "version": "客户端版本",
        "created_at": "激活时间", "duration_days": "授权时长", "expires_at": "到期时间",
        "remaining_days": "剩余时间",
    },
    "device_transfer_requests": {
        "id": "记录 ID", "transfer_no": "申请编号", "order_no": "订单号",
        "activation_code": "激活码", "email": "下单邮箱", "old_machines": "原设备机器码",
        "reason": "申请说明", "status": "状态", "admin_note": "处理说明",
        "created_at": "申请时间", "handled_at": "处理时间", "updated_at": "更新时间",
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
    "training_samples": {
        "id": "样本 ID", "domain": "领域", "text": "文本", "spans": "标注",
        "decision": "判定", "hard_negative_reason": "负例原因", "note": "备注",
        "training_job_no": "训练任务", "created_at": "导入时间",
    },
    "training_jobs": {
        "id": "记录 ID", "job_no": "任务编号", "status": "状态", "requested_by": "发起人",
        "submission_ids": "反馈提交", "sample_count": "样本数", "model_output": "模型输出",
        "metrics": "评估指标", "gate_status": "门禁", "gate_report": "门禁报告",
        "artifact_key": "模型产物", "progress": "训练进度", "progress_note": "进度说明",
        "source_job_nos": "合并来源", "note": "备注", "created_at": "创建时间",
        "started_at": "开始时间", "finished_at": "完成时间",
        "preview_at": "最近预览", "preview_note": "预览地址",
    },
    "release_jobs": {
        "id": "记录 ID", "release_no": "发版编号", "job_no": "训练任务", "version": "版本号",
        "platform": "平台", "group_no": "发版批次",
        "notes": "更新说明", "status": "状态", "model_output": "模型目录", "package_key": "安装包", "sha256": "SHA256",
        "size": "大小（字节）", "progress": "发版进度", "progress_note": "进度说明", "note": "备注", "created_at": "创建时间",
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
    "device_transfer_requests": {
        "status": {"待审核": "pending", "已通过": "approved", "已驳回": "rejected"},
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
  <link rel="icon" href="/favicon.ico" sizes="any">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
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
    /* 创建时间范围选择：单个控件，先点起始日期再点结束日期 */
    .range-picker { position: relative; flex: none; }
    .range-trigger { display: inline-flex; align-items: center; gap: 6px; padding: 8px 12px; border: 1px solid #c9d7e6; border-radius: 8px; background: #fff; color: #24364b; font: inherit; cursor: pointer; white-space: nowrap; }
    .range-trigger:hover { border-color: #1664ff; }
    .range-trigger.active { border-color: #1664ff; color: #1664ff; background: #f2f7ff; }
    .range-clear { display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px; border-radius: 50%; background: #dbe6f5; color: #40536f; font-size: 12px; line-height: 1; }
    .range-clear:hover { background: #c7d7ec; }
    .range-pop { position: absolute; top: calc(100% + 6px); left: 0; z-index: 60; width: 520px; max-width: min(92vw, 520px); background: #fff; border: 1px solid #e3ebf5; border-radius: 12px; box-shadow: 0 16px 40px rgba(23,43,77,.14); padding: 12px; }
    .range-pop-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
    .range-pop-head > button { width: 26px; height: 26px; border: 1px solid #e3ebf5; border-radius: 6px; background: #fff; color: #40536f; cursor: pointer; }
    .range-pop-head > button:hover { border-color: #1664ff; color: #1664ff; }
    .range-pop-title { font-weight: 700; color: #172b4d; }
    .range-pop-hint { margin-left: auto; color: #7b8aa0; font-size: 12px; }
    .range-cal { display: flex; gap: 16px; }
    .range-cal .cal { flex: 1 1 0; min-width: 0; }
    .cal-title { text-align: center; font-weight: 700; color: #40536f; margin-bottom: 6px; }
    .cal-week, .cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; }
    .cal-week span { text-align: center; color: #8b9ab0; font-size: 11.5px; padding: 2px 0; }
    .cal-day { border: 0; background: transparent; border-radius: 6px; padding: 6px 0; font: inherit; color: #24364b; cursor: pointer; }
    .cal-day:hover { background: #eef4ff; color: #1664ff; }
    .cal-day.muted { color: #c3cedd; }
    .cal-day.in-range { background: #e8f1ff; border-radius: 0; }
    .cal-day.range-cap { background: #1664ff; color: #fff; font-weight: 700; }
    .cal-day.today { box-shadow: inset 0 0 0 1px #9dbcff; }
    .range-pop-foot { display: flex; align-items: center; gap: 8px; margin-top: 10px; padding-top: 10px; border-top: 1px solid #edf2f8; }
    .range-pop-foot .status { flex: 1; color: #52657d; font-size: 12.5px; }
    @media (max-width: 760px) { .range-pop { position: fixed; left: 12px; right: 12px; top: 50%; transform: translateY(-50%); width: auto; max-width: none; } .range-cal { flex-direction: column; } .range-cal .cal:nth-child(2) { display: none; } }
    .fw-steps { flex: none; display: flex; gap: 6px; align-items: stretch; margin: 0 0 8px; padding: 6px 10px; border: 1px solid #e8eef7; border-radius: 12px; background: linear-gradient(180deg, #fbfdff, #f6f9fe); overflow-x: auto; }
    .fw-step { flex: 1 1 0; min-width: 130px; position: relative; padding: 5px 9px 5px 28px; border-radius: 9px; cursor: pointer; background: #fff; border: 1px solid #e8eef7; transition: border-color .15s, box-shadow .15s; }
    .fw-step:hover { border-color: #bcd3ff; }
    .fw-num { position: absolute; left: 7px; top: 5px; width: 16px; height: 16px; border-radius: 50%; display: grid; place-items: center; font-size: 10px; font-weight: 800; background: #eef2f8; color: #64748b; }
    .fw-title { font-size: 12px; font-weight: 700; color: #24435c; line-height: 1.4; }
    .fw-desc { font-size: 11px; color: #7b8aa1; margin-top: 1px; overflow-wrap: anywhere; line-height: 1.4; }
    .fw-step.done { border-color: #cdebd7; background: #f6fdf9; }
    .fw-step.done .fw-num { background: #16a34a; color: #fff; }
    .fw-step.current { border-color: #bcd3ff; background: #f3f8ff; box-shadow: 0 0 0 2px rgba(22,100,255,.08); }
    .fw-step.current .fw-num { background: #1664ff; color: #fff; }
    .fw-step.error { border-color: #f5c2c2; background: #fdf3f3; }
    .fw-step.error .fw-num { background: #c0392b; color: #fff; }
    .fw-hint { flex: none; margin: 0 0 8px; padding: 7px 11px; border-radius: 9px; background: #eef4ff; color: #1f5fd0; font-size: 12px; font-weight: 700; }
    .fw-progress { display: flex; flex-direction: column; gap: 5px; }
    .fw-progress-track { height: 6px; border-radius: 999px; background: #dce8f8; overflow: hidden; }
    .fw-progress-track span { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #1664ff, #4f9bff); transition: width .4s ease; }
    .fw-progress.running .fw-progress-track span { animation: fw-pulse 1.6s ease-in-out infinite; }
    .fw-progress-text { font-size: 12px; color: #1f5fd0; font-weight: 600; }
    .fw-progress.pending .fw-progress-text { color: #8a6d1a; }
    @keyframes fw-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .62; } }
    .fw-banner { position: fixed; top: 70px; right: 18px; z-index: 50; max-width: 420px; padding: 12px 14px; border-radius: 12px; background: #fff; border: 1px solid #cdebd7; box-shadow: 0 18px 48px rgba(15,35,60,.18); font-size: 13px; color: #14532d; display: flex; gap: 10px; align-items: flex-start; }
    .fw-banner.error { border-color: #f5c2c2; color: #b91c1c; }
    .fw-banner button { flex: none; }
    /* hidden 属性必须能压过上面的 display:flex，否则横幅/步骤条无法关闭或隐藏 */
    .fw-banner[hidden], .fw-steps[hidden], .fw-hint[hidden] { display: none !important; }
    .drop-zone { flex: none; margin: 0 0 10px; padding: 16px; border: 2px dashed #bcd3ff; border-radius: 14px; background: #f7faff; color: #3b5b7a; font-size: 13px; text-align: center; cursor: pointer; transition: background .15s, border-color .15s; }
    .drop-zone strong { display: block; font-size: 14px; margin-bottom: 4px; color: #1f4f8f; }
    .drop-zone.dragging { background: #e8f1ff; border-color: #1664ff; }
    .drop-zone .link-btn { min-width: 0; }
    .import-progress { flex: none; margin: 0 0 10px; padding: 12px 14px; border: 1px solid #bcd3ff; border-radius: 12px; background: #f7faff; }
    .import-progress[hidden] { display: none !important; }
    .import-progress-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; font-size: 13px; font-weight: 700; color: #1f4f8f; margin-bottom: 8px; }
    .import-progress-head span { flex: none; font-variant-numeric: tabular-nums; color: #1664ff; }
    .import-progress-track { height: 8px; border-radius: 999px; background: #dce8f8; overflow: hidden; }
    .import-progress-track i { display: block; height: 100%; width: 0; border-radius: 999px; background: linear-gradient(90deg, #1664ff, #4f9bff); transition: width .3s ease; }
    .import-progress-text { margin-top: 8px; font-size: 12px; color: #4b6d8f; overflow-wrap: anywhere; }
    .import-progress-text.error { color: #b91c1c; }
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
    .overlay { position: fixed; inset: 0; z-index: 30; background: rgba(10,23,38,.62); backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px); display: grid; place-items: center; padding: 20px; }
    .dialog { position: relative; background: linear-gradient(180deg, #fff 0%, #fbfdff 100%); border: 1px solid rgba(229,234,241,.9); border-radius: 22px; padding: 0; width: min(560px, 100%); max-width: 960px; max-height: min(720px, calc(100vh - 40px)); display: flex; flex-direction: column; overflow: hidden; box-shadow: 0 32px 88px rgba(8,18,31,.34); animation: modal-in .18s ease; }
    @keyframes modal-in { from { opacity: 0; transform: translateY(12px) scale(.98); } to { opacity: 1; transform: translateY(0) scale(1); } }
    .dialog h3 { margin: 0; font-size: 19px; padding: 26px 30px 10px; flex: none; }
    .dialog-body { padding: 0 30px; overflow-y: auto; flex: 1 1 auto; min-height: 0; }
    .dialog .modal-close { position: absolute; top: 14px; right: 16px; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 8px; background: transparent; color: #64748b; font-size: 24px; line-height: 1; cursor: pointer; }
    .dialog .modal-close:hover { background: #f3f4f6; color: #0f172a; }
    .dialog .modal-eyebrow { padding: 26px 30px 0; color: #1664ff; font-size: 12px; font-weight: 800; letter-spacing: .08em; }
    .dialog.has-eyebrow h3 { padding-top: 4px; }
    .dialog-subtitle { margin: 0 0 4px; color: #5b6b82; font-size: 14px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
    .dialog.confirm-dialog { width: min(460px, 100%); }
    .dialog label { display: block; font-size: 13px; color: #40536f; margin-bottom: 12px; }
    .dialog input, .dialog select, .dialog textarea { display: block; width: 100%; min-width: 0; margin-top: 6px; padding: 8px 12px; border: 1px solid #dbe5f2; border-radius: 8px; background: #fff; font: inherit; }
    .dialog textarea { resize: vertical; min-height: 70px; }
    .dialog input[readonly] { background: #f5f8fc; color: #5b6b82; }
    .dialog .actions { display: flex; gap: 10px; justify-content: flex-end; margin: 0; padding: 16px 30px 22px; border-top: 1px solid #edf2f8; flex: none; background: #fff; }
    .dialog .actions button { padding: 10px 20px; border-radius: 10px; font-size: 14px; }
    .dialog .actions button.danger { background: #c0392b; }
    .error { color: #c0392b; font-size: 13px; margin: 4px 0 0; }
    th.actions, td.actions { position: sticky; right: 0; background: #fff; box-shadow: -10px 0 16px rgba(15,35,60,.05); white-space: nowrap; }
    th.actions { background: #f7faff; z-index: 1; }
    tr:hover td.actions { background: #fafcff; }
    .link-btn { background: none; padding: 0; border-radius: 0; color: #1664ff; font-weight: 700; }
    .link-btn + .link-btn { margin-left: 12px; }
    .link-btn.danger { color: #c0392b; }
    .select-col { width: 40px; text-align: center; padding-left: 12px; padding-right: 4px; }
    .select-col input { min-width: 0; width: 16px; height: 16px; margin: 0; padding: 0; accent-color: #1664ff; cursor: pointer; }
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
    /* 官网配置：价格 / Banner / 客户端公告 */
    .custom-actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 12px 0 4px; }
    .price-edit { width: 130px; min-width: 0; }
    .price-cut { color: #b45309; font-weight: 700; }
    .table-note { color: #64748b; font-size: 12.5px; line-height: 1.7; margin: 0 0 10px; }
    .banner-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 14px; padding: 2px 0 14px; }
    .banner-card { border: 1px solid #e8eef7; border-radius: 14px; overflow: hidden; background: #fff; margin: 0; }
    .banner-card img { display: block; width: 100%; aspect-ratio: 16 / 7; object-fit: cover; background: #f3f6fb; }
    .banner-card figcaption { display: grid; gap: 8px; padding: 12px; }
    .banner-card label { display: flex; gap: 8px; align-items: center; font-size: 12.5px; color: #40536f; margin: 0; }
    .banner-card label input { min-width: 0; }
    .banner-card label input[type="number"] { width: 80px; }
    .banner-card label input[type="text"] { width: 100%; }
    .banner-line { display: flex; gap: 14px; align-items: center; }
    .banner-upload { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; padding: 14px; border: 1px dashed #bcd3ff; border-radius: 12px; background: #f7faff; }
    .banner-upload input[type="file"] { min-width: 0; max-width: 260px; background: #fff; }
    .banner-upload input[type="text"] { min-width: 0; width: 200px; }
    .announce-list { display: grid; gap: 10px; padding: 2px 0 10px; }
    .announce-item { border: 1px solid #e8eef7; border-radius: 12px; padding: 12px 14px; background: #fff; }
    .announce-item header { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .announce-item header b { font-size: 14px; }
    .announce-item p { margin: 8px 0 0; color: #4a5b74; white-space: pre-wrap; overflow-wrap: anywhere; }
    .announce-meta { color: #94a3b8; font-size: 12px; }
    .chip.info { background: #eef4ff; color: #1664ff; }
    .chip.warning { background: #fef4e6; color: #b45309; }
    .chip.important { background: #fdecec; color: #b91c1c; }
    .dialog select { display: block; width: 100%; margin-top: 6px; padding: 9px 12px; border: 1px solid #c9d7e6; border-radius: 10px; background: #fff; font: inherit; }
    .announce-preview { margin-top: 10px; color: #4a5b74; line-height: 1.75; white-space: pre-wrap; overflow-wrap: anywhere; }
    .announce-preview p { margin: 0 0 8px; white-space: normal; }
    .announce-editor-label { margin-top: 12px; color: #24435c; font-size: 13px; font-weight: 700; }
    .announce-editor-toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 6px; padding: 8px; border: 1px solid #d8e3ef; border-bottom: 0; border-radius: 10px 10px 0 0; background: #f7faff; }
    .dialog .announce-editor-toolbar select { display: inline-block; width: auto; min-width: 104px; margin: 0; padding: 7px 28px 7px 10px; font-size: 13px; }
    .announce-editor-toolbar button { padding: 7px 12px; font-size: 13px; }
    .announce-editor-toolbar > span { color: #7b8aa0; font-size: 12px; }
    .announce-editor { min-height: 190px; max-height: 320px; overflow-y: auto; padding: 12px 14px; border: 1px solid #c9d7e6; border-radius: 0 0 10px 10px; background: #fff; color: #1f2937; line-height: 1.75; white-space: pre-wrap; overflow-wrap: anywhere; outline: none; }
    .announce-editor:focus { border-color: #2b6fff; box-shadow: 0 0 0 3px rgba(43,111,255,.1); }
    .announce-editor p { margin: 0 0 8px; white-space: normal; }
    .announce-editor-hint { margin: 8px 0 0; color: #b45309; font-size: 12px; }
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
      { key: "site", label: "官网业务", tables: ["site_plans", "site_banners", "announcements", "orders", "subscriptions", "activation_codes", "activations", "device_transfer_requests", "trial_requests", "invoices", "refund_requests"] },
      { key: "users", label: "用户与反馈", tables: ["users", "user_feedback"] },
      { key: "model", label: "模型飞轮", tables: ["feedback_submissions", "feedback_records", "feedback_submission_privacy", "training_jobs"] },
      { key: "system", label: "系统审计", tables: ["order_events", "auth_codes"] },
    ];
    const CUSTOM_TABLES = ["site_plans", "site_banners", "announcements"];
    // 「模型训练」tab 聚合的视图：训练任务、训练样本、发版任务统一由五个步骤块切换
    const MODEL_TRAINING_VIEWS = ["training_jobs", "training_samples", "release_jobs"];
    const MANAGED_TABLES = ["orders", "subscriptions", "activation_codes", "activations", "trial_requests", "invoices", "refund_requests", "order_events", "auth_codes", "users", "user_feedback"];
    // 试用激活码不单独删除，随用户删除级联清理；时间筛选仍按 MANAGED_TABLES 开放
    const DELETABLE_TABLES = MANAGED_TABLES.filter((table) => table !== "trial_requests");
    const GIFT_MAX_DAYS = 3650;
    let activeTable = "users";
    let activeGroup = "users";
    let searchTerm = "";
    let currentPage = 0;
    let pageSize = 20;
    let selectedSamples = new Set();
    let selectedJobs = new Set();
    let selectedMergeJobs = new Set();
    let selectedRecords = new Map();
    let adminRowsById = new Map();
    let recordCreatedFrom = "";
    let recordCreatedTo = "";
    // 日期范围选择器状态：rangeStart/rangeEnd 为本地零点 Date
    let rangeStart = null;
    let rangeEnd = null;
    let rangeHover = null;
    let pickerView = null;
    let rangePicking = false;
    let deletingRecords = false;
    let giftingLicense = false;
    let flywheelTimer = null;
    let flywheelLastJob = null;
    let flywheelLastRelease = null;
    let flywheelBannerTimer = null;

    async function api(path) {
      const response = await fetch(path, {
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) throw new Error("unauthorized");
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "加载失败");
      return response.json();
    }

    function groupFor(table) {
      // 训练样本、发版任务都并入「模型训练」tab，通过五个步骤块切换，不再单独占 tab
      // 这里必须映射回 tab 名（training_jobs），否则会去分组表里找不到对应分组
      const tabKey = MODEL_TRAINING_VIEWS.includes(table) ? "training_jobs" : table;
      const found = GROUPS.find((group) => group.tables.includes(tabKey));
      return found ? found.key : GROUPS[0].key;
    }

    function groupTables(groupKey) {
      const group = GROUPS.find((item) => item.key === groupKey) || GROUPS[0];
      return group.tables.filter((key) => TABLES[key]);
    }

    function selectGroup(groupKey) {
      activeGroup = groupKey;
      const tables = groupTables(groupKey);
      // 训练样本 / 发版任务视图挂在「模型训练」tab 下，切到模型飞轮分组时保持当前视图
      const keepSampleView = groupKey === "model" && MODEL_TRAINING_VIEWS.includes(activeTable);
      activeTable = tables.includes(activeTable) || keepSampleView ? activeTable : tables[0];
      searchTerm = "";
      clearDateRangeState();
      selectedRecords.clear();
      currentPage = 0;
      shell();
      refresh();
    }

    function syncFlywheelPoll() {
      if (activeGroup === "model") {
        if (!flywheelTimer) {
          flywheelTimer = setInterval(function () {
            if (!document.hidden) loadFlywheelSummary();
          }, 2000);
        }
        loadFlywheelSummary();
      } else if (flywheelTimer) {
        clearInterval(flywheelTimer);
        flywheelTimer = null;
      }
    }

    async function loadFlywheelSummary() {
      let summary;
      try {
        summary = await api("/api/v1/admin/flywheel/summary");
      } catch (error) {
        if (error.message === "unauthorized") { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); }
        return;
      }
      renderFlywheel(summary);
      detectFlywheelTransition(summary);
    }

    function detectFlywheelTransition(summary) {
      const job = summary.training_job;
      const prevJob = flywheelLastJob;
      if (prevJob && job && prevJob.job_no === job.job_no && prevJob.status !== job.status) {
        if (job.status === "completed") {
          if (job.gate_status === "passed") {
            showFlywheelBanner("训练任务 " + job.job_no + " 已完成并通过门禁，可以提交发版。", false);
          } else {
            showFlywheelBanner("训练任务 " + job.job_no + " 已完成，但发布门禁未通过。", true);
          }
        } else if (job.status === "failed") {
          showFlywheelBanner("训练任务 " + job.job_no + " 训练失败，请查看任务备注。", true);
        } else if (job.status === "running") {
          showFlywheelBanner("训练任务 " + job.job_no + " 已开始训练…", false);
        }
      }
      flywheelLastJob = job ? { job_no: job.job_no, status: job.status, gate_status: job.gate_status } : null;
      const rel = summary.release_job;
      const prevRel = flywheelLastRelease;
      if (prevRel && rel && prevRel.release_no === rel.release_no && prevRel.status !== rel.status && rel.status === "completed") {
        showFlywheelBanner("版本 " + rel.version + " 已发布，客户端检查更新即可获取。", false);
      }
      flywheelLastRelease = rel ? { release_no: rel.release_no, status: rel.status, version: rel.version } : null;
    }

    function showFlywheelBanner(text, isError) {
      const el = document.getElementById("flywheelBanner");
      if (!el) return;
      el.className = "fw-banner" + (isError ? " error" : "");
      el.innerHTML = `<span>${escapeHtml(text)}</span><button class="secondary" type="button" onclick="dismissFlywheelBanner()">知道了</button>`;
      el.hidden = false;
      if (flywheelBannerTimer) clearTimeout(flywheelBannerTimer);
      flywheelBannerTimer = setTimeout(function () { el.hidden = true; }, 15000);
    }

    function dismissFlywheelBanner() {
      const el = document.getElementById("flywheelBanner");
      if (el) el.hidden = true;
    }

    function renderFlywheel(summary) {
      const wrap = document.getElementById("flywheelSteps");
      const hint = document.getElementById("flywheelHint");
      if (!wrap) return;
      // 五个训练步骤只在「模型训练」tab 内展示，其它 tab 不显示
      if (!MODEL_TRAINING_VIEWS.includes(activeTable)) {
        wrap.hidden = true;
        if (hint) hint.hidden = true;
        return;
      }
      wrap.hidden = false;
      if (hint) hint.hidden = false;
      const job = summary.training_job;
      const rel = summary.release_job;
      const jStatus = job ? job.status : "";
      const gate = job ? job.gate_status : "";
      const samplesReady = (summary.samples_total || 0) + (summary.approved_unused || 0) > 0;
      const pendingSamples = (summary.samples_unused || 0) + (summary.approved_unused || 0);
      const sampleDesc = (summary.samples_total || 0)
        ? `样本池 ${summary.samples_total} 条${summary.pending_reviews ? ` · 待审 ${summary.pending_reviews}` : ""}`
        : "等待导入样本";
      const previewAt = job && job.preview_at ? String(job.preview_at).replace("T", " ").slice(0, 16) : "";
      const steps = [
        { table: "training_samples", title: "导入训练样本", state: samplesReady ? "done" : "current", desc: sampleDesc },
        {
          table: "training_jobs", title: "开始训练",
          state: !samplesReady ? "todo" : (!job ? "current" : ((jStatus === "pending" || jStatus === "running") ? "current" : "done")),
          desc: !job ? "点击「开始训练」" : (jStatus === "running"
            ? `训练中 ${Number(job.progress || 0).toFixed(1)}%`
            : ({ pending: "等待 worker 领取", completed: "已训练", failed: "训练失败" }[jStatus] || jStatus))
        },
        {
          table: "training_jobs", title: "训练完成 · 门禁",
          state: !job ? "todo" : (jStatus === "completed" ? (gate === "passed" ? "done" : "error") : "todo"),
          desc: !job ? "待训练" : ({ passed: "门禁通过", failed: "门禁未通过", skipped: "未执行门禁", pending: "待执行" }[gate] || "待执行")
        },
        {
          table: "training_jobs", title: "浏览器验证",
          state: !job ? "todo" : (previewAt ? "done" : (jStatus === "completed" && gate === "passed" ? "current" : "todo")),
          desc: previewAt ? `最近验证 ${previewAt}` : "用候选模型在浏览器试用，可多次验证"
        },
        {
          table: "release_jobs", title: "提交发版",
          state: rel ? (rel.status === "completed" ? "done" : "current") : (jStatus === "completed" && gate === "passed" ? "current" : "todo"),
          desc: rel ? (rel.status === "running"
            ? `打包中 ${Number(rel.progress || 0).toFixed(1)}%`
            : ({ pending: "待发版", completed: "已发布", failed: "发版失败" }[rel.status] || rel.status)) : "验证满意后提交发版"
        },
        {
          table: "release_jobs", title: "客户端更新",
          state: rel && rel.status === "completed" ? "done" : "todo",
          desc: summary.online_version ? `线上版本 ${summary.online_version}` : "暂无版本"
        }
      ];
      wrap.innerHTML = steps.map(function (step, index) {
        const mark = step.state === "done" ? "✓" : step.state === "error" ? "!" : String(index + 1);
        return `<div class="fw-step ${step.state}" onclick="selectTable('${step.table}')"><span class="fw-num">${mark}</span><div class="fw-title">${step.title}</div><div class="fw-desc">${escapeHtml(step.desc)}</div></div>`;
      }).join("");
      let hintHtml = "";
      if (job && jStatus === "running") {
        const percent = Math.max(0, Math.min(100, Number(job.progress) || 1));
        const percentText = percent.toFixed(1);
        hintHtml = `<div class="fw-progress running"><div class="fw-progress-track"><span style="width:${percent}%"></span></div><div class="fw-progress-text">训练中 ${percentText}%${job.progress_note ? ` · ${escapeHtml(job.progress_note)}` : ""}</div></div>`;
      } else if (rel && rel.status === "running") {
        const relPercent = Math.max(0, Math.min(100, Number(rel.progress) || 1));
        hintHtml = `<div class="fw-progress running"><div class="fw-progress-track"><span style="width:${relPercent}%"></span></div><div class="fw-progress-text">发版中 ${relPercent.toFixed(1)}%${rel.progress_note ? ` · ${escapeHtml(rel.progress_note)}` : ""}</div></div>`;
      } else if (rel && rel.status === "pending") {
        hintHtml = `<div class="fw-progress pending"><div class="fw-progress-text">发版任务已创建，等待本机 release_worker 领取（在 Mac 上启动 tools/release_worker.py 后开始打包）</div></div>`;
      } else if (job && jStatus === "pending") {
        hintHtml = `<div class="fw-progress pending"><div class="fw-progress-text">任务已创建，尚未开始：等待本机 training_worker 领取（在 Mac 上启动 tools/training_worker.py 后自动开始）</div></div>`;
      }
      if (hint) { hint.innerHTML = hintHtml; hint.hidden = !hintHtml; }
      const trainBtn = document.getElementById("trainingBtn");
      if (trainBtn) {
        const busy = !!job && (jStatus === "pending" || jStatus === "running");
        const blocked = busy && pendingSamples === 0;
        trainBtn.disabled = blocked;
        if (blocked && jStatus === "running") {
          trainBtn.textContent = "训练进行中…";
          trainBtn.title = "模型正在本机训练，请等待完成";
        } else if (blocked && jStatus === "pending") {
          trainBtn.textContent = "等待 worker 领取…";
          trainBtn.title = "任务已创建但尚未开始，需在本机启动 training_worker 领取";
        } else {
          trainBtn.textContent = "开始训练（已审核样本）";
          trainBtn.title = "";
        }
      }
    }

    function shell() {
      document.getElementById("app").innerHTML = `
        <header>
          <div class="brand"><h1>遂新脱敏</h1><span class="muted">管理后台</span></div>
          <nav class="group-tabs">${GROUPS.map((group) => `<button class="group-tab ${group.key === activeGroup ? "active" : ""}" onclick="selectGroup('${group.key}')">${group.label}</button>`).join("")}</nav>
          <div class="header-actions"><button class="secondary" onclick="refresh()">刷新</button> <button class="secondary" onclick="exitAdmin()">退出</button></div>
        </header>
        <div class="tabs">${groupTables(activeGroup).map((key) => `<button class="tab ${(key === activeTable || (key === "training_jobs" && MODEL_TRAINING_VIEWS.includes(activeTable))) ? "active" : ""}" data-key="${key}" onclick="selectTable('${key}')">${TABLES[key]}</button>`).join("")}</div>
        <main>
          <div id="flywheelBanner" class="fw-banner" hidden></div>
          <div id="flywheelSteps" class="fw-steps" hidden></div>
          <div id="flywheelHint" class="fw-hint" hidden></div>
          <div class="toolbar">
            <div id="recordTimeFilters" class="range-picker" hidden>
              <button type="button" id="dateRangeBtn" class="range-trigger" onclick="toggleDateRange(event)">
                <span>创建时间：</span><span id="dateRangeLabel">全部</span>
                <span id="dateRangeClear" class="range-clear" onclick="clearDateRange(event)" hidden>×</span>
              </button>
              <div id="dateRangePop" class="range-pop" hidden>
                <div class="range-pop-head">
                  <button type="button" onclick="shiftPickerMonth(-1)" aria-label="上个月">‹</button>
                  <button type="button" onclick="shiftPickerMonth(1)" aria-label="下个月">›</button>
                  <span class="range-pop-hint" id="rangePopHint">先选开始日期，再选结束日期</span>
                </div>
                <div class="range-cal" id="rangeCalendars"></div>
                <div class="range-pop-foot">
                  <span class="status" id="rangePopStatus">未选择时间范围</span>
                  <button type="button" class="secondary" onclick="clearDateRange(event)">清空</button>
                </div>
              </div>
            </div>
            <input id="search" placeholder="搜索本表全部字段..." value="${searchTerm}" onkeydown="if(event.key==='Enter'){applyRecordFilters()}">
            <button id="searchBtn" onclick="applyRecordFilters()">搜索</button>
            <button id="bulkDeleteRecordsBtn" class="secondary" onclick="deleteSelectedRecords()" hidden disabled>批量删除</button>
            <button id="exportBtn" onclick="exportInvoices()" ${activeTable === "invoices" ? "" : "hidden"}>导出待开票 CSV</button>
            <button id="trainingBtn" onclick="startTraining()" ${activeTable === "feedback_submissions" || activeTable === "training_jobs" || activeTable === "training_samples" || activeTable === "release_jobs" ? "" : "hidden"}>开始训练（已审核样本）</button>
            <button id="bulkDeleteSamplesBtn" class="secondary" onclick="deleteSelectedSamples()" ${activeTable === "training_samples" ? "" : "hidden"}>批量删除选中</button>
            <button id="deleteAllSamplesBtn" class="secondary" onclick="deleteAllSamples()" ${activeTable === "training_samples" ? "" : "hidden"}>全部删除</button>
            <button id="bulkCancelJobsBtn" class="secondary" onclick="cancelSelectedJobs()" ${activeTable === "training_jobs" ? "" : "hidden"}>批量取消选中</button>
            <button id="mergeJobsBtn" onclick="mergeSelectedJobs()" ${activeTable === "training_jobs" ? "" : "hidden"} title="合并所选任务的样本重新训练，生成一个模型后再一次发版">合并样本重训</button>
            <button id="cancelAllJobsBtn" class="secondary" onclick="cancelAllJobs()" ${activeTable === "training_jobs" ? "" : "hidden"}>全部取消</button>
            <input type="file" id="sampleFile" accept=".jsonl,.json,text/plain" multiple hidden onchange="uploadTrainingSamples(this)">
            <span class="muted" id="count"></span>
          </div>
          <div id="sampleDropZone" class="drop-zone" hidden>
            <strong>拖拽导入训练样本</strong>
            <span>把 .jsonl 文件拖到这里（可一次拖入多个），或 <button type="button" class="link-btn" onclick="document.getElementById('sampleFile').click()">点击选择文件</button>（单次 ≤ 30MB）</span>
          </div>
          <div id="importProgress" class="import-progress" hidden>
            <div class="import-progress-head"><b id="importProgressTitle">正在导入训练样本</b><span id="importProgressPct">0%</span></div>
            <div class="import-progress-track"><i id="importProgressBar"></i></div>
            <div id="importProgressText" class="import-progress-text">准备上传…</div>
          </div>
          <div id="result" class="card"></div>
          <div id="pager" class="pager"></div>
        </main>`;
      setActiveTab();
      setupSampleDropZone();
      syncFlywheelPoll();
    }

    function setActiveTab() {
      document.querySelectorAll(".tab").forEach(item => item.classList.toggle(
        "active",
        item.dataset.key === activeTable || (item.dataset.key === "training_jobs" && MODEL_TRAINING_VIEWS.includes(activeTable))
      ));
      const custom = isCustomTable(activeTable);
      const searchInput = document.getElementById("search");
      if (searchInput) searchInput.hidden = custom;
      const searchBtn = document.getElementById("searchBtn");
      if (searchBtn) searchBtn.hidden = custom;
      const exportBtn = document.getElementById("exportBtn");
      if (exportBtn) exportBtn.hidden = activeTable !== "invoices";
      const trainingBtn = document.getElementById("trainingBtn");
      if (trainingBtn) trainingBtn.hidden = !(activeTable === "feedback_submissions" || activeTable === "training_jobs" || activeTable === "training_samples" || activeTable === "release_jobs");
      const bulkBtn = document.getElementById("bulkDeleteSamplesBtn");
      if (bulkBtn) bulkBtn.hidden = activeTable !== "training_samples";
      const allBtn = document.getElementById("deleteAllSamplesBtn");
      if (allBtn) allBtn.hidden = activeTable !== "training_samples";
      const dropZone = document.getElementById("sampleDropZone");
      if (dropZone) dropZone.hidden = activeTable !== "training_samples";
      const bulkCancelBtn = document.getElementById("bulkCancelJobsBtn");
      if (bulkCancelBtn) bulkCancelBtn.hidden = activeTable !== "training_jobs";
      const mergeJobsBtn = document.getElementById("mergeJobsBtn");
      if (mergeJobsBtn) mergeJobsBtn.hidden = activeTable !== "training_jobs";
      const cancelAllBtn = document.getElementById("cancelAllJobsBtn");
      if (cancelAllBtn) cancelAllBtn.hidden = activeTable !== "training_jobs";
      // 训练步骤条只在「模型训练」tab（含训练样本、发版任务视图）展示，切走时立即隐藏
      const flywheelSteps = document.getElementById("flywheelSteps");
      if (flywheelSteps && !MODEL_TRAINING_VIEWS.includes(activeTable)) flywheelSteps.hidden = true;
      const flywheelHint = document.getElementById("flywheelHint");
      if (flywheelHint && !MODEL_TRAINING_VIEWS.includes(activeTable)) flywheelHint.hidden = true;
      const search = document.getElementById("search");
      if (search) search.placeholder = "搜索本表全部字段，支持中文状态（如 已支付）";
      const managed = MANAGED_TABLES.includes(activeTable);
      const timeFilters = document.getElementById("recordTimeFilters");
      if (timeFilters) timeFilters.hidden = !managed;
      const bulkDelete = document.getElementById("bulkDeleteRecordsBtn");
      if (bulkDelete) {
        bulkDelete.hidden = !DELETABLE_TABLES.includes(activeTable);
        bulkDelete.disabled = deletingRecords || !selectedRecords.size;
        bulkDelete.textContent = selectedRecords.size ? `批量删除（${selectedRecords.size}）` : "批量删除";
      }
      renderDateRangeLabel();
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

    // ===== 创建时间范围选择器：单个控件，先点起始日期，再点结束日期 =====
    function fmtDateKey(d) {
      return `${d.getFullYear()}/${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")}`;
    }

    function startOfDay(d) {
      return new Date(d.getFullYear(), d.getMonth(), d.getDate());
    }

    function clearDateRangeState() {
      rangeStart = null;
      rangeEnd = null;
      rangeHover = null;
      rangePicking = false;
      recordCreatedFrom = "";
      recordCreatedTo = "";
      const pop = document.getElementById("dateRangePop");
      if (pop) pop.hidden = true;
      renderDateRangeLabel();
    }

    function renderDateRangeLabel() {
      const label = document.getElementById("dateRangeLabel");
      const clearBtn = document.getElementById("dateRangeClear");
      const trigger = document.getElementById("dateRangeBtn");
      if (!label) return;
      if (rangeStart && rangeEnd) {
        label.textContent = `${fmtDateKey(rangeStart)} 至 ${fmtDateKey(rangeEnd)}`;
      } else if (rangeStart) {
        label.textContent = `${fmtDateKey(rangeStart)} 至 选择结束日期…`;
      } else {
        label.textContent = "全部";
      }
      if (clearBtn) clearBtn.hidden = !(rangeStart || rangeEnd);
      if (trigger) trigger.classList.toggle("active", Boolean(rangeStart));
    }

    function toggleDateRange(event) {
      event.stopPropagation();
      const pop = document.getElementById("dateRangePop");
      if (!pop) return;
      if (!pop.hidden) { pop.hidden = true; return; }
      const anchor = rangeStart || new Date();
      if (!pickerView) pickerView = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      renderRangeCalendar();
      pop.hidden = false;
    }

    function shiftPickerMonth(delta) {
      if (!pickerView) pickerView = new Date();
      pickerView = new Date(pickerView.getFullYear(), pickerView.getMonth() + delta, 1);
      renderRangeCalendar();
    }

    function buildMonth(monthDate) {
      const year = monthDate.getFullYear();
      const month = monthDate.getMonth();
      const startOffset = new Date(year, month, 1).getDay();
      const days = new Date(year, month + 1, 0).getDate();
      const today = startOfDay(new Date()).getTime();
      const cells = [];
      for (let i = 0; i < startOffset; i += 1) cells.push(`<button type="button" class="cal-day muted" disabled></button>`);
      for (let d = 1; d <= days; d += 1) {
        const ts = new Date(year, month, d).getTime();
        const classes = ["cal-day"];
        if (ts === today) classes.push("today");
        cells.push(`<button type="button" class="${classes.join(" ")}" data-ts="${ts}">${d}</button>`);
      }
      return `
        <div class="cal">
          <div class="cal-title">${year} 年 ${month + 1} 月</div>
          <div class="cal-week">${["日", "一", "二", "三", "四", "五", "六"].map((w) => `<span>${w}</span>`).join("")}</div>
          <div class="cal-grid">${cells.join("")}</div>
        </div>`;
    }

    function paintRange() {
      const wrap = document.getElementById("rangeCalendars");
      if (!wrap) return;
      const previewStart = rangeStart ? rangeStart.getTime() : 0;
      const previewEnd = rangePicking && rangeHover
        ? rangeHover.getTime()
        : (rangeEnd ? rangeEnd.getTime() : 0);
      wrap.querySelectorAll(".cal-day[data-ts]").forEach((btn) => {
        const ts = Number(btn.dataset.ts);
        btn.classList.remove("range-cap", "in-range");
        if ((rangeStart && ts === previewStart) || (rangeEnd && ts === previewEnd && !rangePicking)) btn.classList.add("range-cap");
        else if (previewStart && previewEnd && ts > Math.min(previewStart, previewEnd) && ts < Math.max(previewStart, previewEnd)) btn.classList.add("in-range");
        if (rangePicking && previewEnd && ts === previewEnd) btn.classList.add("range-cap");
      });
    }

    function renderRangeCalendar() {
      const wrap = document.getElementById("rangeCalendars");
      if (!wrap || !pickerView) return;
      wrap.innerHTML = buildMonth(pickerView) + buildMonth(new Date(pickerView.getFullYear(), pickerView.getMonth() + 1, 1));
      const status = document.getElementById("rangePopStatus");
      if (status) {
        if (rangeStart && rangeEnd) status.textContent = `已选：${fmtDateKey(rangeStart)} 至 ${fmtDateKey(rangeEnd)}（含首尾两天）`;
        else if (rangeStart) status.textContent = `已选开始：${fmtDateKey(rangeStart)}，请再选结束日期`;
        else status.textContent = "未选择时间范围";
      }
      wrap.querySelectorAll(".cal-day[data-ts]").forEach((btn) => {
        btn.addEventListener("click", (event) => {
          event.stopPropagation();
          pickRangeDay(Number(btn.dataset.ts));
        });
        btn.addEventListener("mouseenter", () => {
          if (!rangePicking) return;
          rangeHover = startOfDay(new Date(Number(btn.dataset.ts)));
          paintRange();
        });
      });
      paintRange();
    }

    function pickRangeDay(ts) {
      const day = startOfDay(new Date(ts));
      if (!rangeStart || rangeEnd) {
        rangeStart = day;
        rangeEnd = null;
        rangePicking = true;
        rangeHover = null;
      } else {
        if (day.getTime() < rangeStart.getTime()) {
          rangeEnd = rangeStart;
          rangeStart = day;
        } else {
          rangeEnd = day;
        }
        rangePicking = false;
        rangeHover = null;
        renderDateRangeLabel();
        applyDateRange();
        return;
      }
      renderDateRangeLabel();
      renderRangeCalendar();
    }

    function applyDateRange() {
      const pop = document.getElementById("dateRangePop");
      if (pop) pop.hidden = true;
      if (!rangeStart) { recordCreatedFrom = ""; recordCreatedTo = ""; return; }
      const endBase = rangeEnd || rangeStart;
      // 起始取当天 00:00，结束取次日 00:00（后端用 < 比较，含结束当天）
      recordCreatedFrom = new Date(rangeStart.getFullYear(), rangeStart.getMonth(), rangeStart.getDate()).toISOString();
      recordCreatedTo = new Date(endBase.getFullYear(), endBase.getMonth(), endBase.getDate() + 1).toISOString();
      selectedRecords.clear();
      currentPage = 0;
      refresh();
    }

    function clearDateRange(event) {
      if (event) event.stopPropagation();
      clearDateRangeState();
      selectedRecords.clear();
      currentPage = 0;
      refresh();
    }

    document.addEventListener("click", (event) => {
      const pop = document.getElementById("dateRangePop");
      const picker = document.getElementById("recordTimeFilters");
      if (!pop || pop.hidden || !picker) return;
      if (!picker.contains(event.target)) pop.hidden = true;
    });

    function applyRecordFilters() {
      selectedRecords.clear();
      currentPage = 0;
      refresh();
    }

    function resetRecordFilters() {
      clearDateRangeState();
      selectedRecords.clear();
      searchTerm = "";
      currentPage = 0;
      const input = document.getElementById("search");
      if (input) input.value = "";
      setActiveTab();
      refresh();
    }

    function selectTable(key) {
      activeTable = key;
      activeGroup = groupFor(key);
      searchTerm = "";
      clearDateRangeState();
      selectedRecords.clear();
      currentPage = 0;
      selectedSamples.clear();
      selectedJobs.clear();
      selectedMergeJobs.clear();
      document.getElementById("search").value = "";
      setActiveTab();
      syncFlywheelPoll();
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
      const isDeviceTransfer = data.table === "device_transfer_requests";
      const isOrders = data.table === "orders";
      const isUsers = data.table === "users";
      const isFeedbackSubmission = data.table === "feedback_submissions";
      const isTrainingJob = data.table === "training_jobs";
      const isReleaseJob = data.table === "release_jobs";
      const isTrainingSample = data.table === "training_samples";
      const isDeletable = DELETABLE_TABLES.includes(data.table);
      adminRowsById = new Map(rows.map((row) => [String(row.id), row]));
      const STATUS_LABELS = {
        orders: { pending: "待支付", paid: "已支付", refunded: "已退款", cancelled: "已取消" },
        invoices: { pending: "待开具", issued: "已开具", rejected: "已驳回", cancelled: "已撤销" },
        refund_requests: { pending: "待审核", approved: "已退款", rejected: "已驳回" },
        device_transfer_requests: { pending: "待审核", approved: "已通过", rejected: "已驳回" },
        user_feedback: { new: "待处理", handled: "已处理" },
        trial_requests: { pending: "待发放", issued: "已发放", activated: "已激活" },
        training_jobs: { pending: "待领取", running: "训练中", completed: "已完成", failed: "失败" },
        release_jobs: { pending: "待发版", running: "打包中", completed: "已发布", failed: "失败" },
      };
      const VALUE_LABELS = {
        payment_provider: { alipay: "支付宝", manual: "人工", wechat: "微信" },
        currency: { CNY: "人民币", USD: "美元" },
        title_type: { personal: "个人", company: "单位" },
        invoice_type: { normal: "普通发票", special: "专用发票" },
        purpose: { login: "登录", signup: "注册" },
        category: { suggestion: "功能建议", bug: "问题反馈", other: "其他", PERSON: "人名", COMPANY: "公司", ADDRESS: "地址" },
        plan: { trial: "试用" },
        event: {
          order_created: "创建订单", paid: "支付成功", activated: "激活",
          refund_requested: "申请退款", refunded: "整单退款", code_refunded: "激活码退款",
          refund_manual: "管理员手动退款",
          device_transfer_requested: "申请换机", device_transfer_approved: "换机通过",
        },
        decision: { accept: "采纳", reject: "不采纳" },
        requested_by: { admin: "后台", admin_merge: "合并重训" },
        gate_status: { passed: "通过", failed: "未通过", skipped: "未执行", pending: "待执行" },
        context_mode: { hash: "哈希", result: "脱敏结果", short: "短上下文", full: "完整上下文" },
        domain: {
          bidding_finance: "招投标财务", legal: "法律", finance_audit: "财务审计",
          trade_cross_border: "跨境贸易", medical_health: "医疗健康",
          hr_organization: "人力资源", intellectual_property: "知识产权", government_it: "政府信息化",
        },
        platform: { darwin: "macOS", win32: "Windows", linux: "Linux", macos: "macOS", windows: "Windows" },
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
        if (column === "progress") return value === null || value === undefined ? "0.0%" : `${Number(value).toFixed(1)}%`;
        if (column === "source_job_nos") {
          try {
            const sources = JSON.parse(value || "[]");
            return sources.length ? sources.join("、") : "—";
          } catch (e) { return value || "—"; }
        }
        if (isTrainingSample && column === "spans") {
          try {
            const list = JSON.parse(value || "[]");
            if (!Array.isArray(list) || !list.length) return "（无）";
            return list.map((s) => `${s.label || ""}:${s.entity || ""}`).join("；");
          } catch (e) { return value; }
        }
        const labels = VALUE_LABELS[column];
        if (labels && labels[value] !== undefined) return labels[value];
        return value;
      };
      const isFeedback = data.table === "user_feedback";
      const actionHead = isDeletable || isInvoice || isRefund || isDeviceTransfer || isFeedback || isOrders || isFeedbackSubmission || isTrainingJob || isReleaseJob || isTrainingSample ? '<th class="actions">操作</th>' : "";
      const baseActionCell = (row) => isInvoice
        ? `<td class="actions">${row.status === "pending" ? `<button class="link-btn" onclick="issueInvoice('${row.invoice_no}')">开具</button><button class="link-btn" onclick="rejectInvoice('${row.invoice_no}')">驳回</button>` : ""}</td>`
        : isRefund
          ? `<td class="actions">${row.status === "pending" ? `<button class="link-btn" onclick="decideRefund('${row.refund_no}','approved')">批准</button><button class="link-btn danger" onclick="decideRefund('${row.refund_no}','rejected')">驳回</button>` : ""}</td>`
          : isDeviceTransfer
            ? `<td class="actions">${row.status === "pending" ? `<button class="link-btn" onclick="decideDeviceTransfer('${row.transfer_no}','approved')">通过换机</button><button class="link-btn danger" onclick="decideDeviceTransfer('${row.transfer_no}','rejected')">驳回</button>` : ""}</td>`
          : isFeedback
            ? `<td class="actions">${row.status === "new" ? `<button class="link-btn" onclick="handleFeedback('${row.feedback_no}')">标记已处理</button>` : ""}</td>`
            : isFeedbackSubmission
              ? `<td class="actions">${row.review_status === "pending" ? `<button class="link-btn" onclick="reviewFeedbackSubmission('${row.submission_id}','approved')">通过</button><button class="link-btn danger" onclick="reviewFeedbackSubmission('${row.submission_id}','rejected')">拒绝</button>` : ""}</td>`
              : isTrainingJob
                ? `<td class="actions">${(() => {
                    if (row.status !== "completed") {
                      const reset = row.status === "running" || row.status === "failed"
                        ? `<button class="link-btn" onclick="resetJob('training','${row.job_no}')">重置</button>`
                        : "";
                      const cancel = row.status === "pending" || row.status === "failed"
                        ? `<button class="link-btn danger" onclick="cancelTrainingJob('${row.job_no}')">取消任务</button>`
                        : "";
                      return reset + cancel;
                    }
                    if (row.gate_status !== "passed") return `<span class="muted">门禁未通过</span>`;
                    const releases = (() => { try { return JSON.parse(row.release_platforms || "[]"); } catch (err) { return []; } })();
                    const platformName = (value) => (value === "windows" ? "Windows" : "macOS");
                    const usableReleases = releases.filter((item) => item.status !== "failed");
                    const doneReleases = usableReleases.filter((item) => item.status === "completed");
                    const activeReleases = usableReleases.filter((item) => item.status === "pending" || item.status === "running");
                    const doneNames = [...new Set(doneReleases.map((item) => platformName(item.platform)))];
                    const activeNames = [...new Set(activeReleases.map((item) => platformName(item.platform)))];
                    const missingNames = ["macos", "windows"]
                      .filter((platform) => !doneReleases.some((item) => item.platform === platform))
                      .map(platformName);
                    const releasedHint = doneNames.length
                      ? `<span class="muted">已发版 ${doneNames.join("、")} · v${escapeHtml(String(doneReleases[0].version || ""))}</span> `
                      : "";
                    if (activeReleases.length) {
                      const running = activeReleases.some((item) => item.status === "running");
                      return `${releasedHint}<span class="muted">${activeNames.join("、")} 发版${running ? "打包中" : "排队中"}</span>`;
                    }
                    if (!missingNames.length) {
                      return `<span class="muted">已发版 ${doneNames.join("、")} · v${escapeHtml(String(doneReleases[0].version || ""))}</span>`;
                    }
                    const retryHint = usableReleases.length && !doneReleases.length ? `<span class="muted">上次发版失败，可重新提交</span> ` : "";
                    const actionLabel = doneNames.length ? `补发 ${missingNames.join("、")}` : "提交发版";
                    const restore = row.requested_by === "admin_merge" ? "" : `<button class="link-btn" onclick="restoreJobSamples('${row.job_no}')">恢复样本</button>`;
                    const previewHint = row.preview_at
                      ? `<span class="muted">已预览 ${escapeHtml(String(row.preview_at).replace("T", " ").slice(0, 16))}</span> `
                      : "";
                    return `${releasedHint}${retryHint}${previewHint}<button class="link-btn" onclick="startPreview('${row.job_no}')">浏览器预览</button> <button class="link-btn" onclick="submitRelease('${row.job_no}')">${actionLabel}</button> ${restore}`;
                  })()}</td>`
                : isReleaseJob
                  ? `<td class="actions">${row.status === "running" || row.status === "failed"
                      ? `<button class="link-btn" onclick="resetJob('release','${row.release_no}')">重置</button>`
                      : ""}</td>`
                  : isTrainingSample
                    ? `<td class="actions"><button class="link-btn danger" onclick="deleteTrainingSample(${row.id})">删除</button></td>`
                  : isOrders
                ? `<td class="actions">${row.status === "paid" ? (String(row.payment_provider || "") === "gift"
                    ? `<span class="muted">赠送订单，无可退款项</span>`
                    : `<button class="link-btn" onclick="manualRefund('${row.order_no}')">手动退款</button>`) : ""}</td>`
                : isUsers
                ? `<td class="actions"><button class="link-btn" data-user-email="${escapeHtml(String(row.email))}" onclick="openGiftDialog(this.dataset.userEmail)">赠送激活码</button></td>`
                : "";
      const actionCell = (row) => {
        const base = baseActionCell(row);
        if (!isDeletable) return base;
        const id = escapeHtml(String(row.id));
        const deleteButton = `<button class="link-btn danger" data-record-id="${id}" onclick="deleteAdminRecord(this.dataset.recordId)">删除</button>`;
        return base ? base.replace("</td>", `${deleteButton}</td>`) : `<td class="actions">${deleteButton}</td>`;
      };
      const filterRow = "";
      const selectable = isTrainingSample || isTrainingJob || isDeletable;
      const selectHead = isDeletable
        ? '<th class="select-col"><input type="checkbox" id="adminRecordSelectAll" aria-label="全选当前页"></th>'
        : isTrainingSample || isTrainingJob
          ? `<th class="select-col"><input type="checkbox" id="${isTrainingJob ? "jobSelectAll" : "sampleSelectAll"}" aria-label="全选本页"></th>`
          : "";
      const bodyRows = rows.length
        ? rows.map((row) => {
            let selectCell = "";
            if (isDeletable) {
              const id = escapeHtml(String(row.id));
              selectCell = `<td class="select-col"><input type="checkbox" class="admin-record-check" data-id="${id}" ${selectedRecords.has(String(row.id)) ? "checked" : ""} aria-label="选择记录 ${id}"></td>`;
            } else if (isTrainingSample) {
              selectCell = `<td class="select-col"><input type="checkbox" class="sample-check" data-id="${row.id}" ${selectedSamples.has(row.id) ? "checked" : ""} aria-label="选择样本 ${row.id}"></td>`;
            } else if (isTrainingJob) {
              const cancellable = row.status === "pending" || row.status === "failed";
              const mergeable = row.status === "completed";
              const kind = mergeable ? "merge" : "cancel";
              const selected = mergeable ? selectedMergeJobs.has(row.job_no) : selectedJobs.has(row.job_no);
              selectCell = `<td class="select-col"><input type="checkbox" class="job-check" data-job="${row.job_no}" data-kind="${kind}" ${selected ? "checked" : ""} ${cancellable || mergeable ? "" : "disabled"} aria-label="选择任务 ${row.job_no}"></td>`;
            }
            return `<tr>${selectCell}${columns.map((c) => `<td>${escapeHtml(cellValue(row, c))}</td>`).join("")}${actionCell(row)}</tr>`;
          }).join("")
        : `<tr><td class="empty" colspan="${columns.length + (actionHead ? 1 : 0) + (selectable ? 1 : 0)}">暂无数据</td></tr>`;
      document.getElementById("result").innerHTML = `<table><thead><tr>${selectHead}${columns.map(c => `<th>${labels[c] || c}</th>`).join("")}${actionHead}</tr>${filterRow}</thead><tbody>${bodyRows}</tbody></table>`;
      if (isTrainingSample || isTrainingJob) bindTableSelection();
      if (isDeletable) bindAdminRecordSelection();
    }

    function bindAdminRecordSelection() {
      const checks = Array.from(document.querySelectorAll(".admin-record-check"));
      const selectAll = document.getElementById("adminRecordSelectAll");
      const sync = () => {
        const button = document.getElementById("bulkDeleteRecordsBtn");
        if (button) {
          button.disabled = deletingRecords || !selectedRecords.size;
          button.textContent = selectedRecords.size ? `批量删除（${selectedRecords.size}）` : "批量删除";
        }
        if (selectAll) {
          const count = checks.filter((box) => box.checked).length;
          selectAll.checked = checks.length > 0 && count === checks.length;
          selectAll.indeterminate = count > 0 && count < checks.length;
        }
      };
      checks.forEach((box) => {
        box.addEventListener("change", () => {
          const id = String(box.dataset.id);
          if (box.checked) selectedRecords.set(id, adminRowsById.get(id));
          else selectedRecords.delete(id);
          sync();
        });
      });
      if (selectAll) {
        selectAll.addEventListener("change", () => {
          checks.forEach((box) => {
            box.checked = selectAll.checked;
            const id = String(box.dataset.id);
            if (box.checked) selectedRecords.set(id, adminRowsById.get(id));
            else selectedRecords.delete(id);
          });
          sync();
        });
      }
      sync();
    }

    function bindTableSelection() {
      const isJobs = activeTable === "training_jobs";
      const selector = isJobs ? ".job-check:not([disabled])" : ".sample-check";
      const checks = Array.from(document.querySelectorAll(selector));
      const selectAll = document.getElementById(isJobs ? "jobSelectAll" : "sampleSelectAll");
      const selected = isJobs ? selectedJobs : selectedSamples;
      const btn = document.getElementById(isJobs ? "bulkCancelJobsBtn" : "bulkDeleteSamplesBtn");
      const mergeBtn = document.getElementById("mergeJobsBtn");
      const baseLabel = isJobs ? "批量取消选中" : "批量删除选中";
      const readKey = (box) => isJobs ? box.dataset.job : Number(box.dataset.id);
      const targetSet = (box) => isJobs && box.dataset.kind === "merge" ? selectedMergeJobs : selected;
      const sync = () => {
        if (btn) btn.textContent = selected.size ? `${baseLabel}（${selected.size}）` : baseLabel;
        if (mergeBtn && isJobs) mergeBtn.textContent = selectedMergeJobs.size ? `合并样本重训（${selectedMergeJobs.size}）` : "合并样本重训";
        if (selectAll) {
          const checkedCount = checks.filter((box) => box.checked).length;
          selectAll.checked = checks.length > 0 && checkedCount === checks.length;
          selectAll.indeterminate = checkedCount > 0 && checkedCount < checks.length;
        }
      };
      checks.forEach((box) => {
        box.addEventListener("change", () => {
          const key = readKey(box);
          if (box.checked) targetSet(box).add(key); else targetSet(box).delete(key);
          sync();
        });
      });
      if (selectAll) {
        selectAll.addEventListener("change", () => {
          checks.forEach((box) => {
            box.checked = selectAll.checked;
            const key = readKey(box);
            if (selectAll.checked) targetSet(box).add(key); else targetSet(box).delete(key);
          });
          sync();
        });
      }
      sync();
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
      if (status === "approved" && !window.confirm(`确认批准 ${refundNo}？\n将通过支付宝原路退款，成功后订单置为已退款、激活码作废。余额不足等原因会导致退款失败，申请会保留待处理。`)) return;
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
      alert(status === "approved" ? "已通过支付宝原路退款，激活码已作废" : "已驳回退款申请");
      refresh();
    }

    async function decideDeviceTransfer(transferNo, status) {
      const label = status === "approved" ? "通过换机" : "驳回换机";
      const hint = status === "approved"
        ? `${label} ${transferNo}\n备注（选填）：`
        : `${label} ${transferNo}\n请填写驳回原因（会展示给用户）：`;
      const note = window.prompt(hint, "");
      if (note === null) return;
      if (status === "approved" && !window.confirm(`确认通过 ${transferNo}？\n将解除该激活码在原设备上的绑定并加入黑名单，原设备联网后立即失效；用户在新设备输入同一激活码即可继续使用剩余天数。`)) return;
      const response = await fetch(`/api/v1/admin/device-transfers/${encodeURIComponent(transferNo)}`, {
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
      alert(status === "approved" ? "已解除旧设备绑定，用户可在新设备重新激活" : "已驳回换机申请");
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
        await noticeDialog({ title: "读取反馈详情失败", message: err.message, tone: "error" });
        return;
      }
      const modeLabels = { hash: "仅哈希", result: "判定+实体", short: "短上下文", full: "完整片段" };
      const lines = (detail.records || []).slice(0, 8).map((r) =>
        `· [${r.category}] ${r.decision === "accept" ? "真实" : "误报"}：${(r.context || r.entity || "").replace(/[⟦⟧]/g, "")}`);
      const label = status === "approved" ? "通过" : "拒绝";
      const trainable = detail.trainable
        ? ""
        : "\n\n⚠ 该提交为「" + (modeLabels[detail.context_mode] || detail.context_mode) + "」，没有可用于训练的上下文，只能作为判定统计。";
      const confirmMessage = `${label}反馈 ${submissionId}\n隐私粒度：${modeLabels[detail.context_mode] || detail.context_mode}\n记录数：${(detail.records || []).length}\n\n${lines.join("\n")}${trainable}\n\n确认${label}？`;
      if (!(await confirmDialog({
        title: `${label}反馈`,
        eyebrow: "模型飞轮 · 反馈审核",
        message: confirmMessage,
        confirmText: label,
        danger: status !== "approved"
      }))) return;
      const note = await promptDialog({
        title: `${label}反馈 ${submissionId}`,
        eyebrow: "模型飞轮 · 反馈审核",
        label: "审核备注（选填）",
        confirmText: label,
        defaultValue: ""
      });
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
      if (!response.ok) { await noticeDialog({ title: "审核失败", message: payload.error || payload.detail || "审核失败", tone: "error" }); return; }
      refresh();
    }

    async function resetJob(kind, id) {
      const url = kind === "training"
        ? `/api/v1/admin/training/jobs/${encodeURIComponent(id)}/reset`
        : `/api/v1/admin/release/jobs/${encodeURIComponent(id)}/reset`;
      if (!(await confirmDialog({
        title: "重置任务",
        eyebrow: "模型飞轮",
        message: `确认重置 ${id}？任务会回到待处理状态，由 worker 重新领取。`,
        confirmText: "重置"
      }))) return;
      const response = await fetch(url, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { await noticeDialog({ title: "重置失败", message: payload.error || payload.detail || "重置失败", tone: "error" }); return; }
      refresh();
    }

    async function cancelTrainingJob(jobNo) {
      if (!(await confirmDialog({
        title: "取消训练任务",
        eyebrow: "模型飞轮 · 训练任务",
        message: `确定取消任务 ${jobNo}？该任务占用的训练样本会被释放，可重新发起训练。`,
        confirmText: "取消任务",
        danger: true
      }))) return;
      const response = await fetch(`/api/v1/admin/training/jobs/${encodeURIComponent(jobNo)}/cancel`, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { await noticeDialog({ title: "取消失败", message: payload.error || payload.detail || "取消失败", tone: "error" }); return; }
      refresh();
    }

    async function startTraining() {
      if (!(await confirmDialog({
        title: "开始训练",
        eyebrow: "模型飞轮 · 训练任务",
        message: "将把所有已审核通过、尚未进入训练的反馈，以及样本池中未使用的手动导入样本，创建为训练任务。\n本机训练 worker 运行时会自动领取任务并开始训练，是否继续？",
        confirmText: "开始训练"
      }))) return;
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
      if (!response.ok) { await noticeDialog({ title: "创建训练任务失败", message: payload.error || payload.detail || "创建训练任务失败", tone: "error" }); return; }
      let tip = `已创建训练任务 ${payload.job_no}，样本 ${payload.sample_count} 条`;
      if (payload.manual_count) tip += `（含手动导入 ${payload.manual_count} 条）`;
      tip += "。\n本机训练 worker 领取后会自动开始训练。";
      await noticeDialog({ title: "训练任务已创建", message: tip, tone: "success" });
      activeTable = "training_jobs";
      activeGroup = "model";
      searchTerm = "";
      currentPage = 0;
      shell();
      refresh();
    }

    async function uploadTrainingSamples(input) {
      const files = Array.from(input.files || []);
      input.value = "";
      if (files.length) await uploadSamplesFiles(files);
    }

    const importUi = {
      show(title) {
        const panel = document.getElementById("importProgress");
        if (!panel) return;
        panel.hidden = false;
        const titleEl = document.getElementById("importProgressTitle");
        if (titleEl) titleEl.textContent = title;
        this.percent(0);
        this.text("准备上传…", false);
      },
      percent(value) {
        const pct = Math.max(0, Math.min(100, Math.round(value)));
        const pctEl = document.getElementById("importProgressPct");
        const bar = document.getElementById("importProgressBar");
        if (pctEl) pctEl.textContent = `${pct}%`;
        if (bar) bar.style.width = `${pct}%`;
      },
      text(message, isError) {
        const el = document.getElementById("importProgressText");
        if (!el) return;
        el.textContent = message;
        el.classList.toggle("error", Boolean(isError));
      },
      hide() {
        const panel = document.getElementById("importProgress");
        if (panel) panel.hidden = true;
      }
    };

    const IMPORT_STAGE_LABELS = { parsing: "解析样本", validating: "校验样本", writing: "写入样本", done: "导入完成", error: "导入失败" };

    function newImportId() {
      if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
      return `imp-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
    }

    function describeImportProgress(progress) {
      const stage = progress.stage || "parsing";
      const parsed = Number(progress.parsed || 0);
      const done = Number(progress.done || 0);
      const total = Number(progress.total || 0);
      if (stage === "parsing") return `上传完成，正在解析（已识别 ${parsed} 条有效样本）`;
      if (stage === "validating") return `正在校验 ${parsed} 条样本（负例占比、标签冲突、实体边界）`;
      if (stage === "writing") return `正在写入 ${done}/${total} 条 · 新增 ${progress.inserted || 0} · 恢复 ${progress.restored || 0} · 重复 ${progress.skipped || 0}`;
      if (stage === "done") return `完成：解析 ${parsed} 条，新增 ${progress.inserted || 0} 条，恢复 ${progress.restored || 0} 条，重复跳过 ${progress.skipped || 0} 条`;
      if (stage === "error") return progress.message || "导入失败";
      return IMPORT_STAGE_LABELS[stage] || "处理中";
    }

    function trackImportProgress(importId, onUpdate) {
      let stopped = false;
      const token = sessionStorage.getItem("bidredact_admin_token") || "";
      const tick = async () => {
        if (stopped) return;
        try {
          const response = await fetch(`/api/v1/admin/training/samples/import/progress?import_id=${encodeURIComponent(importId)}`, {
            headers: { Authorization: `Bearer ${token}` }
          });
          if (response.ok) onUpdate(await response.json());
        } catch (err) {
          /* 轮询失败不影响导入本身，下一次继续 */
        }
        if (!stopped) window.setTimeout(tick, 500);
      };
      tick();
      return () => { stopped = true; };
    }

    function postSampleFile(file, importId, onUpload) {
      return new Promise((resolve, reject) => {
        const form = new FormData();
        form.append("file", file);
        form.append("import_id", importId);
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/v1/admin/training/samples/import");
        xhr.setRequestHeader("Authorization", `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`);
        xhr.upload.onprogress = event => {
          if (event.lengthComputable && event.total) onUpload(event.loaded / event.total);
        };
        xhr.onload = () => {
          let payload = {};
          try { payload = JSON.parse(xhr.responseText || "{}"); } catch (err) { payload = {}; }
          resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status, payload });
        };
        xhr.onerror = () => reject(new Error("网络异常，导入中断"));
        xhr.send(form);
      });
    }

    async function uploadSamplesFiles(files) {
      const list = Array.from(files || []).filter(Boolean);
      if (!list.length) return;
      const totals = { files: 0, parsed: 0, inserted: 0, restored: 0, skipped: 0, errors: [], stats: null };
      let index = 0;
      for (const file of list) {
        index += 1;
        if (file.size > 30 * 1024 * 1024) {
          totals.errors.push(`${file.name}：超过 30MB，已跳过`);
          continue;
        }
        const importId = newImportId();
        importUi.show(list.length > 1 ? `正在导入 ${file.name}（${index}/${list.length}）` : `正在导入 ${file.name}`);
        const stopTrack = trackImportProgress(importId, progress => {
          const stage = progress.stage || "parsing";
          const serverPercent = Number(progress.percent || 0);
          importUi.percent(25 + serverPercent * 0.75);
          importUi.text(describeImportProgress(progress), stage === "error");
        });
        try {
          const result = await postSampleFile(file, importId, ratio => {
            importUi.percent(ratio * 25);
            importUi.text(`正在上传 ${Math.round(ratio * 100)}%（${(file.size / 1024 / 1024).toFixed(1)}MB）`, false);
          });
          stopTrack();
          if (result.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
          const payload = result.payload;
          if (!result.ok) {
            const reason = payload.detail || payload.error || "导入失败";
            totals.errors.push(`${file.name}：${reason}`);
            importUi.percent(100);
            importUi.text(`${file.name} 导入失败：${reason}`, true);
            continue;
          }
          totals.files += 1;
          totals.parsed += payload.parsed || 0;
          totals.inserted += payload.inserted || 0;
          totals.restored += payload.restored || 0;
          totals.skipped += payload.skipped_duplicate || 0;
          if (payload.stats) {
            if (!totals.stats) totals.stats = { positive: 0, negative: 0, negative_with_company: 0, negative_with_person: 0, negative_with_address: 0, conflict_count: 0 };
            for (const k of Object.keys(totals.stats)) totals.stats[k] += payload.stats[k] || 0;
          }
          (payload.errors || []).forEach((item) => totals.errors.push(list.length > 1 ? `${file.name}｜${item}` : item));
          importUi.percent(100);
          importUi.text(`${file.name} 导入完成：新增 ${payload.inserted || 0} 条，恢复 ${payload.restored || 0} 条`, false);
        } catch (err) {
          stopTrack();
          totals.errors.push(`${file.name}：${err.message}`);
          importUi.percent(100);
          importUi.text(`${file.name} 导入失败：${err.message}`, true);
        }
      }
      let msg = `文件 ${totals.files} 个，解析 ${totals.parsed} 条，成功导入 ${totals.inserted} 条`;
      if (totals.restored) msg += `，恢复已删除样本 ${totals.restored} 条`;
      if (totals.skipped) msg += `，重复跳过 ${totals.skipped} 条`;
      if (totals.stats) {
        const s = totals.stats;
        const ratio = (s.positive + s.negative) ? (s.negative / (s.positive + s.negative) * 100).toFixed(1) : 0;
        msg += `\n\n样本构成：正例 ${s.positive} 条，负例 ${s.negative} 条（占比 ${ratio}%）`;
        // 只有确实存在可疑负例时才提示，全部为 0 不再显示这一行
        const suspects = [];
        if (s.negative_with_company) suspects.push(`含公司名 ${s.negative_with_company} 条`);
        if (s.negative_with_person) suspects.push(`含人名 ${s.negative_with_person} 条`);
        if (s.negative_with_address) suspects.push(`含地址 ${s.negative_with_address} 条`);
        if (s.conflict_count) suspects.push(`标签冲突 ${s.conflict_count} 条`);
        if (suspects.length) msg += `\n可疑负例（建议人工复核）：${suspects.join('、')}`;
        if (ratio > 30) msg += `\n⚠ 负例占比超过 30%，可能导致模型学成漏识别，请谨慎发起训练。`;
      }
      if (totals.errors.length) {
        msg += `\n\n错误（共 ${totals.errors.length} 条，仅显示前 10 条）：\n`;
        msg += totals.errors.slice(0, 10).join("\n");
      }
      await noticeDialog({
        title: "导入完成",
        message: msg,
        tone: totals.errors.length ? "warning" : "success"
      });
      importUi.hide();
      refresh();
    }

    function setupSampleDropZone() {
      const zone = document.getElementById("sampleDropZone");
      if (!zone) return;
      ["dragenter", "dragover"].forEach((evt) => zone.addEventListener(evt, (event) => {
        if (activeTable !== "training_samples") return;
        event.preventDefault();
        event.stopPropagation();
        zone.classList.add("dragging");
      }));
      ["dragleave", "dragend"].forEach((evt) => zone.addEventListener(evt, () => zone.classList.remove("dragging")));
      zone.addEventListener("drop", (event) => {
        event.preventDefault();
        event.stopPropagation();
        zone.classList.remove("dragging");
        if (activeTable !== "training_samples") return;
        const files = event.dataTransfer && event.dataTransfer.files;
        if (files && files.length) uploadSamplesFiles(files);
      });
      zone.addEventListener("click", (event) => {
        if (event.target.closest("button")) return;
        const input = document.getElementById("sampleFile");
        if (input) input.click();
      });
      if (!window.__sampleDropGuard) {
        window.__sampleDropGuard = true;
        ["dragover", "drop"].forEach((evt) => document.addEventListener(evt, (event) => {
          if (activeTable === "training_samples") event.preventDefault();
        }));
      }
    }

    async function deleteTrainingSample(id) {
      if (!(await confirmDialog({
        title: "删除训练样本",
        eyebrow: "模型飞轮 · 训练样本",
        message: "确定删除这条训练样本？已用于训练的模型不受影响。",
        confirmText: "删除",
        danger: true
      }))) return;
      try {
        const response = await fetch(`/api/v1/admin/training/samples/${id}`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
        });
        if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) { await noticeDialog({ title: "删除失败", message: payload.error || payload.detail || "删除失败", tone: "error" }); return; }
        if (payload.undo_batch) {
          const undo = await confirmDialog({
            title: "已删除 1 条样本",
            eyebrow: "可撤销",
            message: "样本已移入回收站、不再参与训练；如需找回可点击「撤销删除」。",
            confirmText: "撤销删除",
            cancelText: "关闭"
          });
          if (undo) { await restoreSamples(payload.undo_batch); return; }
        }
        selectedSamples.delete(Number(id));
        refresh();
      } catch (err) {
        await noticeDialog({ title: "删除失败", message: err.message, tone: "error" });
      }
    }

    async function bulkDeleteTrainingSamples(body, title, message) {
      if (!(await confirmDialog({ title, eyebrow: "模型飞轮 · 训练样本", message, confirmText: "删除", danger: true }))) return;
      try {
        const response = await fetch("/api/v1/admin/training/samples/bulk-delete", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
          },
          body: JSON.stringify(body)
        });
        if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) { await noticeDialog({ title: "删除失败", message: payload.error || payload.detail || "删除失败", tone: "error" }); return; }
        if (payload.undo_batch) {
          const undo = await confirmDialog({
            title: `已删除 ${payload.deleted} 条样本`,
            eyebrow: "可撤销",
            message: "样本已移入回收站、不再参与训练；如需找回可点击「撤销删除」。",
            confirmText: "撤销删除",
            cancelText: "关闭"
          });
          if (undo) { await restoreSamples(payload.undo_batch); return; }
        }
        selectedSamples.clear();
        refresh();
      } catch (err) {
        await noticeDialog({ title: "删除失败", message: err.message, tone: "error" });
      }
    }

    async function restoreSamples(batch) {
      try {
        const response = await fetch("/api/v1/admin/training/samples/restore", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
          },
          body: JSON.stringify({ batch })
        });
        if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) { await noticeDialog({ title: "撤销失败", message: payload.error || payload.detail || "撤销失败", tone: "error" }); return; }
        selectedSamples.clear();
        await noticeDialog({ title: "已撤销删除", message: `已恢复 ${payload.restored} 条训练样本。`, tone: "success" });
        refresh();
      } catch (err) {
        await noticeDialog({ title: "撤销失败", message: err.message, tone: "error" });
      }
    }

    async function restoreJobSamples(jobNo) {
      if (!(await confirmDialog({
        title: "恢复训练样本",
        eyebrow: "模型飞轮 · 训练样本",
        message: `训练完成后样本已自动清理。确定恢复任务 ${jobNo} 使用的样本？恢复后它们会重新进入样本池。`,
        confirmText: "恢复样本",
        cancelText: "取消"
      }))) return;
      await restoreSamples(`auto-${jobNo}`);
    }

    async function bulkCancelTrainingJobs(body, title, message) {
      if (!(await confirmDialog({ title, eyebrow: "模型飞轮 · 训练任务", message, confirmText: "取消任务", danger: true }))) return;
      try {
        const response = await fetch("/api/v1/admin/training/jobs/bulk-cancel", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
          },
          body: JSON.stringify(body)
        });
        if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) { await noticeDialog({ title: "取消失败", message: payload.error || payload.detail || "取消失败", tone: "error" }); return; }
        selectedJobs.clear();
        await noticeDialog({ title: "已取消", message: `已取消 ${payload.cancelled} 个训练任务，占用的样本已释放。`, tone: "success" });
        refresh();
      } catch (err) {
        await noticeDialog({ title: "取消失败", message: err.message, tone: "error" });
      }
    }

    async function cancelSelectedJobs() {
      const jobNos = Array.from(selectedJobs);
      if (!jobNos.length) {
        await noticeDialog({ title: "未选择任务", message: "请先勾选「待领取」或「失败」的训练任务；已完成任务用于合并重训。", tone: "warning" });
        return;
      }
      await bulkCancelTrainingJobs(
        { job_nos: jobNos },
        "批量取消训练任务",
        `确定取消选中的 ${jobNos.length} 个任务？其占用的样本会被释放，可重新发起训练。`
      );
    }

    async function cancelAllJobs() {
      await bulkCancelTrainingJobs(
        { cancel_all: true },
        "取消全部可取消任务",
        "确定取消所有「待领取/失败」的训练任务？占用样本会释放；已完成的任务不受影响。"
      );
    }

    async function mergeSelectedJobs() {
      const jobNos = Array.from(selectedMergeJobs);
      if (jobNos.length < 2) {
        await noticeDialog({ title: "至少选择两个任务", message: "请勾选两个或更多「已完成」的训练任务，再合并样本重训；原任务门禁未通过的也可以合并，新模型会重新检查质量。", tone: "warning" });
        return;
      }
      if (!(await confirmDialog({
        title: "合并样本重训",
        eyebrow: "模型飞轮 · 训练任务",
        message: `将合并 ${jobNos.length} 个任务的训练样本，创建一个新的训练任务。\n\n原任务和已有发版记录不受影响。新任务训练完成且门禁通过后，在该任务行点击「提交发版」，即可只发布一个整合后的模型安装包。`,
        confirmText: "创建合并任务"
      }))) return;
      try {
        const response = await fetch("/api/v1/admin/training/jobs/merge", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
          },
          body: JSON.stringify({ job_nos: jobNos })
        });
        if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) { await noticeDialog({ title: "合并重训创建失败", message: payload.error || payload.detail || "创建失败", tone: "error" }); return; }
        selectedMergeJobs.clear();
        await noticeDialog({
          title: "合并训练任务已创建",
          message: `新任务 ${payload.job_no}，合并样本 ${payload.sample_count} 条。\n\n本机 training_worker 领取后会自动训练；完成且门禁通过后，再点击该任务的「提交发版」。`,
          tone: "success"
        });
        refresh();
      } catch (err) {
        await noticeDialog({ title: "合并重训创建失败", message: err.message, tone: "error" });
      }
    }

    async function deleteSelectedSamples() {
      const ids = Array.from(selectedSamples);
      if (!ids.length) {
        await noticeDialog({ title: "未选择样本", message: "请先勾选要删除的训练样本。", tone: "warning" });
        return;
      }
      await bulkDeleteTrainingSamples(
        { ids },
        "批量删除训练样本",
        `确定删除选中的 ${ids.length} 条训练样本？已用于训练的模型不受影响。`
      );
    }

    async function deleteAllSamples() {
      await bulkDeleteTrainingSamples(
        { delete_all: true },
        "清空训练样本池",
        "确定删除全部手动导入的训练样本？被待领取/训练中任务占用的样本会自动跳过；删除后可在弹窗中点击「撤销删除」找回。"
      );
    }

    function confirmDialog({ title, message, eyebrow = "确认操作", confirmText = "确定", cancelText = "取消", danger = false }) {
      return new Promise((resolve) => {
        const overlay = document.createElement("div");
        overlay.className = "overlay";
        overlay.innerHTML = `
          <div class="dialog has-eyebrow confirm-dialog" role="dialog" aria-modal="true">
            <button class="modal-close" type="button" aria-label="关闭">×</button>
            <div class="modal-eyebrow">${escapeHtml(eyebrow)}</div>
            <h3>${escapeHtml(title)}</h3>
            <div class="dialog-body"><p class="dialog-subtitle">${escapeHtml(message)}</p></div>
            <div class="actions">
              <button class="secondary" type="button" data-act="cancel">${escapeHtml(cancelText)}</button>
              <button class="${danger ? "danger" : ""}" type="button" data-act="confirm">${escapeHtml(confirmText)}</button>
            </div>
          </div>`;
        document.body.appendChild(overlay);
        const done = (result) => {
          document.removeEventListener("keydown", onKey);
          overlay.remove();
          resolve(result);
        };
        const onKey = (event) => { if (event.key === "Escape") done(false); };
        overlay.querySelector(".modal-close").addEventListener("click", () => done(false));
        overlay.querySelector('[data-act="cancel"]').addEventListener("click", () => done(false));
        overlay.querySelector('[data-act="confirm"]').addEventListener("click", () => done(true));
        overlay.addEventListener("click", (event) => { if (event.target === overlay) done(false); });
        document.addEventListener("keydown", onKey);
        overlay.querySelector('[data-act="confirm"]').focus();
      });
    }

    function adminRecordDescription(row, id) {
      if (!row) return id;
      const identity = row.order_no || row.code || row.activation_code || row.invoice_no || row.refund_no || row.feedback_no || row.email || row["邮箱"] || row.id;
      const details = [];
      if (row.email && row.email !== identity) details.push(`邮箱 ${row.email}`);
      if (row.order_no && row.order_no !== identity) details.push(`订单 ${row.order_no}`);
      if (row.machine_id) details.push(`设备 ${row.machine_id}`);
      if (row.event) details.push(`事件 ${row.event}`);
      return `${identity}${details.length ? `（${details.join(" · ")}）` : ""}`;
    }

    function adminDeleteImpact(table) {
      const impacts = {
        orders: "将同步删除该订单的订阅、全部激活码、设备绑定、退款/开票记录及订单事件。不会自动执行支付宝退款或撤销真实发票；客户端联网心跳后对应付费授权失效。",
        subscriptions: "将连同所属订单一起删除，并同步清理全部激活码、设备绑定、退款/开票记录及订单事件。不会自动退款或撤销真实发票；客户端联网心跳后对应付费授权失效。",
        activation_codes: "将同步删除该激活码的设备绑定及关联退款/开票记录，同订单其他激活码保留。不会自动退款或撤销真实发票；对应设备联网心跳后授权失效。",
        activations: "只解除所选设备绑定，订单和激活码保留，可重新激活；对应设备联网心跳后当前授权失效。",
        invoices: "只删除官网和后台中的开票申请记录，不会撤销已经开具的真实发票，也不会执行退款。",
        refund_requests: "只删除退款申请记录，不会执行或撤回支付宝退款；已作废的激活码不会因此恢复。删除待审核申请后，对应激活限制会解除。",
        order_events: "只删除所选订单事件，不删除订单，也不影响客户端授权。",
        auth_codes: "删除后对应邮箱验证码立即不可用，用户仍可重新获取验证码；不会删除账号或订单。",
        users: "将删除该账号及其全部订单、订阅、激活码、设备绑定、退款与发票记录、试用激活码、邮箱验证码与用户反馈；不会自动执行支付宝退款或撤销真实发票，客户端联网心跳后对应授权失效。账号删除后该邮箱可重新注册，并按新用户规则重新获得试用。",
        user_feedback: "只删除所选用户反馈记录，不影响账号、订单或客户端授权；删除后不可恢复。",
      };
      return impacts[table] || "删除后不可恢复。";
    }

    function formatImpactPreview(preview) {
      if (!preview || !Array.isArray(preview.cascade)) return "";
      if (!preview.cascade.length) {
        return `将删除 ${preview.target_count || 0} 条${preview.label || ""}记录，不影响其他关联数据。`;
      }
      const lines = ["将同步删除以下关联数据："];
      for (const c of preview.cascade) {
        const items = (c.items || []).join("、");
        const truncated = c.count > (c.items || []).length;
        const sample = items ? `（${items}${truncated ? " 等" : ""}）` : "";
        lines.push(`· ${c.label} ${c.count} 条${sample}`);
      }
      return lines.join("\n");
    }

    async function deleteAdminRecords(ids) {
      if (deletingRecords || !ids.length) return;
      const rows = ids.map((id) => selectedRecords.get(String(id)) || adminRowsById.get(String(id)));
      const details = rows.slice(0, 8).map((row, index) => `${index + 1}. ${adminRecordDescription(row, ids[index])}`);
      if (ids.length > 8) details.push(`… 另有 ${ids.length - 8} 条记录`);
      const tableLabel = TABLES[activeTable] || activeTable;
      const token = sessionStorage.getItem("bidredact_admin_token") || "";
      let impactText = adminDeleteImpact(activeTable);
      try {
        const previewResp = await fetch("/api/v1/admin/db/delete/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ table: activeTable, ids: ids.map(String) }),
        });
        if (previewResp.status === 401) {
          sessionStorage.removeItem("bidredact_admin_token");
          location.reload();
          return;
        }
        if (previewResp.ok) {
          const dynamic = formatImpactPreview(await previewResp.json());
          if (dynamic) impactText = `${dynamic}\n\n说明：${adminDeleteImpact(activeTable)}`;
        }
      } catch (e) {
        // 预览失败时回退到静态说明，不阻塞删除确认
      }
      const message = `数据类型：${tableLabel}\n删除数量：${ids.length} 条\n\n删除信息：\n${details.join("\n")}\n\n影响范围：\n${impactText}\n\n此操作不可撤销，请再次核对。`;
      const confirmed = await confirmDialog({
        title: ids.length > 1 ? `确认批量删除 ${ids.length} 条记录？` : "确认删除这条记录？",
        message,
        eyebrow: "高风险操作 · 二次确认",
        confirmText: `确认删除 ${ids.length} 条`,
        danger: true,
      });
      if (!confirmed) return;
      deletingRecords = true;
      setActiveTab();
      try {
        const response = await fetch("/api/v1/admin/db/delete", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`,
          },
          body: JSON.stringify({ table: activeTable, ids: ids.map(String) }),
        });
        if (response.status === 401) {
          sessionStorage.removeItem("bidredact_admin_token");
          location.reload();
          return;
        }
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(payload.detail || payload.error || "删除失败");
        ids.forEach((id) => selectedRecords.delete(String(id)));
        await refresh();
        const missing = (payload.missing || []).length;
        await noticeDialog({
          title: "删除完成",
          message: `已删除 ${payload.deleted || 0} 条${tableLabel}记录。${missing ? `另有 ${missing} 条已不存在。` : ""}`,
          tone: "success",
        });
      } catch (error) {
        await noticeDialog({ title: "删除失败", message: error.message || "操作未完成，请稍后重试。", tone: "error" });
      } finally {
        deletingRecords = false;
        setActiveTab();
      }
    }

    function deleteAdminRecord(id) {
      deleteAdminRecords([String(id)]);
    }

    function deleteSelectedRecords() {
      deleteAdminRecords(Array.from(selectedRecords.keys()));
    }

    async function openGiftDialog(email) {
      if (giftingLicense || !email) return;
      const token = sessionStorage.getItem("bidredact_admin_token") || "";
      const overlay = document.createElement("div");
      overlay.className = "overlay";
      overlay.innerHTML = `
        <div class="dialog has-eyebrow confirm-dialog" role="dialog" aria-modal="true" style="width:min(520px,100%)">
          <button class="modal-close" type="button" aria-label="关闭">×</button>
          <div class="modal-eyebrow">管理员操作</div>
          <h3>赠送激活码</h3>
          <div class="dialog-body">
            <p class="dialog-subtitle">将直接为该用户生成一笔已支付订单并发放 1 个激活码，同时邮件通知用户。</p>
            <label>用户邮箱<input value="${escapeHtml(email)}" readonly /></label>
            <label>授权天数<input type="number" data-gift-days min="1" max="${GIFT_MAX_DAYS}" step="1" value="30" /></label>
            <p class="hint">1 个激活码绑定 1 台设备，有效期自用户首次激活起算；可填 1–${GIFT_MAX_DAYS} 天。</p>
            <label>备注（可选，会写入邮件）<textarea data-gift-note rows="3" maxlength="300" placeholder="例如：补偿授权"></textarea></label>
          </div>
          <div class="actions">
            <button class="secondary" type="button" data-act="cancel">取消</button>
            <button type="button" data-act="confirm">确认赠送</button>
          </div>
        </div>`;
      document.body.appendChild(overlay);
      const onKey = (event) => { if (event.key === "Escape") close(); };
      function close() {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
      }
      document.addEventListener("keydown", onKey);
      overlay.querySelector(".modal-close").addEventListener("click", close);
      overlay.querySelector('[data-act="cancel"]').addEventListener("click", close);
      overlay.addEventListener("click", (event) => { if (event.target === overlay) close(); });
      const confirmBtn = overlay.querySelector('[data-act="confirm"]');
      confirmBtn.addEventListener("click", async () => {
        if (giftingLicense) return;
        const daysInput = overlay.querySelector("[data-gift-days]");
        const days = Number.parseInt(daysInput.value, 10);
        if (!Number.isInteger(days) || days < 1 || days > GIFT_MAX_DAYS) {
          await noticeDialog({ title: "天数不正确", message: `请填写 1 到 ${GIFT_MAX_DAYS} 之间的整数天数。`, tone: "warning" });
          return;
        }
        giftingLicense = true;
        confirmBtn.disabled = true;
        confirmBtn.textContent = "赠送中…";
        const note = overlay.querySelector("[data-gift-note]").value.trim();
        try {
          const response = await fetch("/api/v1/admin/users/gift", {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
            body: JSON.stringify({ email, days, note: note || null }),
          });
          if (response.status === 401) {
            sessionStorage.removeItem("bidredact_admin_token");
            location.reload();
            return;
          }
          const payload = await response.json().catch(() => ({}));
          if (!response.ok) throw new Error(payload.detail || payload.error || "赠送失败");
          close();
          const codeLines = (payload.codes || []).map((c, i) => `${i + 1}. ${c}`).join("\n") || "（无）";
          const emailLine = payload.email_sent
            ? "已向用户发送通知邮件。"
            : `⚠ 邮件未发送（${payload.email_error || "邮件服务未配置"}），但激活码已发放，请手动告知用户。`;
          await noticeDialog({
            title: "赠送成功",
            message: `已为 ${email} 生成订单 ${payload.order_no}（${payload.plan_label}，有效期 ${payload.days} 天）。\n\n激活码：\n${codeLines}\n\n${emailLine}\n用户登录官网账号页也可查看订单与激活码。`,
            tone: "success",
          });
          await refresh();
        } catch (error) {
          confirmBtn.disabled = false;
          confirmBtn.textContent = "确认赠送";
          await noticeDialog({ title: "赠送失败", message: error.message || "操作未完成，请稍后重试。", tone: "error" });
        } finally {
          giftingLicense = false;
        }
      });
    }

    function noticeDialog({ title, message, eyebrow = "提示", tone = "info", okText = "知道了" }) {
      return new Promise((resolve) => {
        const overlay = document.createElement("div");
        overlay.className = "overlay";
        const color = tone === "error" ? "#c0392b" : tone === "success" ? "#15803d" : tone === "warning" ? "#b45309" : "#1664ff";
        overlay.innerHTML = `
          <div class="dialog has-eyebrow confirm-dialog" role="dialog" aria-modal="true">
            <button class="modal-close" type="button" aria-label="关闭">×</button>
            <div class="modal-eyebrow" style="color:${color}">${escapeHtml(eyebrow)}</div>
            <h3>${escapeHtml(title)}</h3>
            <div class="dialog-body"><p class="dialog-subtitle">${escapeHtml(message)}</p></div>
            <div class="actions"><button type="button" data-act="ok">${escapeHtml(okText)}</button></div>
          </div>`;
        document.body.appendChild(overlay);
        const done = () => {
          document.removeEventListener("keydown", onKey);
          overlay.remove();
          resolve();
        };
        const onKey = (event) => { if (event.key === "Escape" || event.key === "Enter") done(); };
        overlay.querySelector(".modal-close").addEventListener("click", done);
        overlay.querySelector('[data-act="ok"]').addEventListener("click", done);
        overlay.addEventListener("click", (event) => { if (event.target === overlay) done(); });
        document.addEventListener("keydown", onKey);
        overlay.querySelector('[data-act="ok"]').focus();
      });
    }

    function promptDialog({ title, message = "", label = "", defaultValue = "", eyebrow = "填写", confirmText = "确定", multiline = false }) {
      return new Promise((resolve) => {
        const overlay = document.createElement("div");
        overlay.className = "overlay";
        const field = multiline
          ? `<textarea data-field rows="3">${escapeHtml(defaultValue)}</textarea>`
          : `<input data-field value="${escapeHtml(defaultValue)}">`;
        overlay.innerHTML = `
          <div class="dialog has-eyebrow confirm-dialog" role="dialog" aria-modal="true">
            <button class="modal-close" type="button" aria-label="关闭">×</button>
            <div class="modal-eyebrow">${escapeHtml(eyebrow)}</div>
            <h3>${escapeHtml(title)}</h3>
            <div class="dialog-body">
              ${message ? `<p class="dialog-subtitle">${escapeHtml(message)}</p>` : ""}
              <label style="display:block;font-size:13px;color:#40536f;margin-bottom:12px">${escapeHtml(label)}${field}</label>
            </div>
            <div class="actions">
              <button class="secondary" type="button" data-act="cancel">取消</button>
              <button type="button" data-act="confirm">${escapeHtml(confirmText)}</button>
            </div>
          </div>`;
        document.body.appendChild(overlay);
        const input = overlay.querySelector("[data-field]");
        const done = (value) => {
          document.removeEventListener("keydown", onKey);
          overlay.remove();
          resolve(value);
        };
        const onKey = (event) => {
          if (event.key === "Escape") done(null);
          if (event.key === "Enter" && !multiline) done(input.value);
        };
        overlay.querySelector(".modal-close").addEventListener("click", () => done(null));
        overlay.querySelector('[data-act="cancel"]').addEventListener("click", () => done(null));
        overlay.querySelector('[data-act="confirm"]').addEventListener("click", () => done(input.value));
        overlay.addEventListener("click", (event) => { if (event.target === overlay) done(null); });
        document.addEventListener("keydown", onKey);
        input.focus();
        input.select && input.select();
      });
    }

    async function startPreview(jobNo) {
      const response = await fetch(`/api/v1/admin/training/jobs/${encodeURIComponent(jobNo)}/preview`, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        await noticeDialog({ title: "预览任务创建失败", message: payload.error || payload.detail || "创建失败", tone: "error" });
        return;
      }
      await noticeDialog({
        title: "预览任务已创建",
        message: `任务 ${payload.task_no} 已排队。\n本机 preview_worker 领取后会下载候选模型，并自动打开 http://127.0.0.1:8767 供你在浏览器验证。\n可以反复点击，每次都以最新候选模型为准。`,
        tone: "success"
      });
      refresh();
    }

    async function submitRelease(jobNo) {
      const version = await promptDialog({
        title: "提交发版",
        eyebrow: "模型飞轮 · 发版",
        message: `训练任务 ${jobNo}`,
        label: "新版本号（例如 1.0.21）",
        defaultValue: "",
        confirmText: "下一步"
      });
      if (version === null) return;
      if (!/^\d+\.\d+\.\d+$/.test(version.trim())) {
        await noticeDialog({ title: "版本号格式错误", message: "版本号格式应为 x.y.z，例如 1.0.21。", tone: "warning" });
        return;
      }
      const notes = await promptDialog({
        title: "更新说明",
        eyebrow: "模型飞轮 · 发版",
        label: "更新说明（会展示给客户端用户）",
        defaultValue: "识别模型更新",
        confirmText: "提交发版",
        multiline: true
      });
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
      if (!response.ok) { await noticeDialog({ title: "提交发版失败", message: payload.error || payload.detail || "提交发版失败", tone: "error" }); return; }
      await noticeDialog({
        title: "发版任务已创建",
        message: `已创建发版任务：${(payload.release_nos || []).map((item) => `${item.platform === "windows" ? "Windows" : "macOS"} ${item.release_no}`).join("、") || payload.release_no}（版本 ${payload.version}）。${(payload.release_nos || []).length > 1 ? "macOS 用 release_worker 本地打包上传；Windows 已自动触发 GitHub 构建，完成后自动上传。" : "该平台打包上传完成后，对应平台的官网入口与客户端即可更新。"}`,
        tone: "success"
      });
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

    function isCustomTable(table) {
      return CUSTOM_TABLES.indexOf(table) >= 0;
    }

    function formatAdminDate(value) {
      if (!value) return "";
      const text = String(value);
      const normalized = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(text) ? text.replace(" ", "T") + "Z" : text;
      const date = new Date(normalized);
      if (Number.isNaN(date.getTime())) return text;
      const pad = (n) => String(n).padStart(2, "0");
      return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
    }

    function centsToYuan(cents) {
      return (Number(cents || 0) / 100).toFixed(2);
    }

    async function refreshCustom() {
      const result = document.getElementById("result");
      const countEl = document.getElementById("count");
      try {
        if (activeTable === "site_plans") await renderPlanConfig(result, countEl);
        else if (activeTable === "site_banners") await renderBannerConfig(result, countEl);
        else await renderAnnouncementConfig(result, countEl);
      } catch (error) {
        if (error.message === "unauthorized") { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        result.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
      }
    }

    async function renderPlanConfig(result, countEl) {
      const data = await api("/api/v1/admin/site/plans");
      const plans = data.plans || [];
      countEl.textContent = `共 ${plans.length} 个套餐`;
      result.innerHTML = `<div style="padding:0 12px 16px">
        <p class="table-note">可修改每个套餐的原价与折扣价，实际收款与官网展示均以「折扣价」为准；设备数量与期限固定，调整价格后官网约 1 分钟内生效。</p>
        <table>
          <thead><tr><th>套餐</th><th>设备数</th><th>期限</th><th>原价（元）</th><th>折扣价（元 · 实际收款）</th><th>立减（元）</th></tr></thead>
          <tbody>${plans.map((plan) => `<tr>
            <td>${escapeHtml(plan.label)}</td>
            <td>${plan.devices}</td>
            <td>${plan.days} 天</td>
            <td><input class="price-input price-edit" data-key="${plan.key}" data-field="original" type="number" min="0" step="0.01" value="${centsToYuan(plan.original_cents)}"></td>
            <td><input class="price-input price-edit" data-key="${plan.key}" data-field="price" type="number" min="0" step="0.01" value="${centsToYuan(plan.price_cents)}"></td>
            <td class="price-cut plan-cut" data-key="${plan.key}">¥${centsToYuan(Math.max(0, plan.original_cents - plan.price_cents))}</td>
          </tr>`).join("")}</tbody>
        </table>
        <div class="custom-actions"><button type="button" onclick="savePlans()">保存价格</button></div>
      </div>`;
      result.querySelectorAll(".price-input").forEach((input) => {
        input.addEventListener("input", () => updatePlanCut(input.dataset.key));
      });
    }

    function updatePlanCut(key) {
      const original = document.querySelector(`.price-input[data-key="${key}"][data-field="original"]`);
      const price = document.querySelector(`.price-input[data-key="${key}"][data-field="price"]`);
      const cell = document.querySelector(`.plan-cut[data-key="${key}"]`);
      if (!original || !price || !cell) return;
      const diff = Number(original.value || 0) - Number(price.value || 0);
      cell.textContent = `¥${Math.max(0, diff).toFixed(2)}`;
    }

    async function savePlans() {
      const items = [];
      document.querySelectorAll(".price-input[data-field='original']").forEach((input) => {
        const key = input.dataset.key;
        const priceInput = document.querySelector(`.price-input[data-key="${key}"][data-field="price"]`);
        items.push({
          key,
          original_cents: Math.round(Number(input.value || 0) * 100),
          price_cents: Math.round(Number(priceInput ? priceInput.value : 0) * 100),
        });
      });
      if (!items.length) return;
      if (items.some((item) => item.price_cents > item.original_cents)) {
        alert("折扣价不能高于原价");
        return;
      }
      const response = await fetch("/api/v1/admin/site/plans", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ plans: items })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.detail || payload.error || "保存失败"); return; }
      alert("价格已保存，官网约 1 分钟内生效");
      refresh();
    }

    async function renderBannerConfig(result, countEl) {
      const data = await api("/api/v1/admin/site/banners");
      const banners = data.banners || [];
      const limit = data.limit || 8;
      countEl.textContent = `共 ${banners.length} / ${limit} 张`;
      result.innerHTML = `<div style="padding:0 12px 16px">
        <p class="table-note">官网首页按「排序」从小到大轮播，仅启用的 Banner 会展示；建议 1920×860 的 JPG / PNG / WebP，单张 ≤ 4MB，最多 ${limit} 张。移动端沿用纯文字首屏，不展示 Banner。</p>
        <div class="banner-grid">${banners.map((banner) => `<figure class="banner-card">
          <img src="${banner.url}" alt="">
          <figcaption>
            <label>标题<input class="banner-title" data-id="${banner.id}" type="text" maxlength="120" value="${escapeHtml(banner.title || "")}"></label>
            <div class="banner-line">
              <label>排序<input class="banner-sort" data-id="${banner.id}" type="number" value="${banner.sort_order}"></label>
              <label><input class="banner-active" data-id="${banner.id}" type="checkbox" ${banner.active ? "checked" : ""}> 启用</label>
            </div>
            <div class="custom-actions">
              <button type="button" onclick="saveBanner(${banner.id})">保存</button>
              <button type="button" class="secondary" onclick="deleteBanner(${banner.id})">删除</button>
            </div>
          </figcaption>
        </figure>`).join("") || '<p class="muted">还没有 Banner，先上传一张吧。</p>'}</div>
        <div class="banner-upload">
          <input type="file" id="bannerFile" accept="image/jpeg,image/png,image/webp">
          <input type="text" id="bannerNewTitle" placeholder="标题（可选）" maxlength="120">
          <button type="button" onclick="uploadBanner()" ${banners.length >= limit ? "disabled" : ""}>上传 Banner</button>
          <span class="muted" id="bannerUploadMsg">${banners.length >= limit ? "已达上限，请先删除旧图" : ""}</span>
        </div>
      </div>`;
    }

    async function uploadBanner() {
      const fileInput = document.getElementById("bannerFile");
      const titleInput = document.getElementById("bannerNewTitle");
      const msg = document.getElementById("bannerUploadMsg");
      if (!fileInput || !fileInput.files || !fileInput.files.length) {
        if (msg) msg.textContent = "请先选择图片文件";
        return;
      }
      const form = new FormData();
      form.append("file", fileInput.files[0]);
      form.append("title", titleInput ? titleInput.value.trim() : "");
      if (msg) msg.textContent = "上传中…";
      const response = await fetch("/api/v1/admin/site/banners", {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` },
        body: form
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { if (msg) msg.textContent = payload.detail || payload.error || "上传失败"; return; }
      refresh();
    }

    async function saveBanner(id) {
      const title = document.querySelector(`.banner-title[data-id="${id}"]`);
      const sort = document.querySelector(`.banner-sort[data-id="${id}"]`);
      const active = document.querySelector(`.banner-active[data-id="${id}"]`);
      const response = await fetch(`/api/v1/admin/site/banners/${id}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({
          title: title ? title.value.trim() : "",
          sort_order: sort ? Number(sort.value || 0) : 0,
          active: active ? active.checked : true
        })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { alert(payload.detail || payload.error || "保存失败"); return; }
      refresh();
    }

    async function deleteBanner(id) {
      if (!(await confirmDialog({
        title: "删除 Banner",
        eyebrow: "官网业务 · Banner 管理",
        message: "删除后该图片不可恢复，官网将不再展示。确认删除？",
        confirmText: "删除",
        danger: true
      }))) return;
      const response = await fetch(`/api/v1/admin/site/banners/${id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        alert(payload.detail || payload.error || "删除失败");
        return;
      }
      refresh();
    }

    let announcementCache = {};
    let announcementSavedRange = null;

    function announcementSafeStyle(style) {
      let size = "";
      let weight = "";
      String(style || "").split(";").forEach((declaration) => {
        const separator = declaration.indexOf(":");
        if (separator < 0) return;
        const name = declaration.slice(0, separator).trim().toLowerCase();
        const value = declaration.slice(separator + 1).trim().toLowerCase();
        if (name === "font-size") {
          const match = /^(\d{1,2})(?:px)?$/.exec(value);
          if (match && [12, 14, 16, 18, 20, 24, 28, 32].includes(Number(match[1]))) size = `${Number(match[1])}px`;
        } else if (name === "font-weight") {
          const normalized = value === "normal" ? "400" : value === "bold" ? "700" : value;
          if (["400", "500", "600", "700", "800"].includes(normalized)) weight = normalized;
        }
      });
      return `${size ? `font-size:${size}` : ""}${size && weight ? ";" : ""}${weight ? `font-weight:${weight}` : ""}`;
    }

    function sanitizeAnnouncementHtml(value) {
      const documentNode = new DOMParser().parseFromString(String(value || ""), "text/html");
      documentNode.body.querySelectorAll("script,style,iframe,object,embed,link,meta").forEach((element) => element.remove());
      Array.from(documentNode.body.querySelectorAll("*")).forEach((element) => {
        const tag = element.tagName.toUpperCase();
        if (!["P", "DIV", "BR", "STRONG", "B", "SPAN"].includes(tag)) {
          element.replaceWith(...Array.from(element.childNodes));
          return;
        }
        const safeStyle = tag === "SPAN" ? announcementSafeStyle(element.getAttribute("style")) : "";
        Array.from(element.attributes).forEach((attribute) => element.removeAttribute(attribute.name));
        if (safeStyle) element.setAttribute("style", safeStyle);
      });
      return documentNode.body.innerHTML;
    }

    function announcementBodyToEditorHtml(value) {
      const body = String(value || "");
      if (/<\s*(p|div|br|strong|b|span)(?:\s[^>]*)?>/i.test(body)) return sanitizeAnnouncementHtml(body);
      return escapeHtml(body).replace(/\r?\n/g, "<br>");
    }

    function saveAnnouncementSelection() {
      const editor = document.getElementById("announceBodyEditor");
      const selection = window.getSelection();
      if (editor && selection && selection.rangeCount && editor.contains(selection.anchorNode)) {
        announcementSavedRange = selection.getRangeAt(0).cloneRange();
      }
    }

    function restoreAnnouncementSelection() {
      const editor = document.getElementById("announceBodyEditor");
      if (!editor) return;
      editor.focus();
      if (!announcementSavedRange) return;
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(announcementSavedRange);
    }

    function setAnnouncementStyle(property, value) {
      if (!value) return;
      restoreAnnouncementSelection();
      const selection = window.getSelection();
      if (!selection || !selection.rangeCount || selection.isCollapsed) {
        document.getElementById("announceEditorHint").hidden = false;
        return;
      }
      const range = selection.getRangeAt(0);
      const span = document.createElement("span");
      span.style[property] = value;
      span.appendChild(range.extractContents());
      range.insertNode(span);
      const nextRange = document.createRange();
      nextRange.selectNodeContents(span);
      selection.removeAllRanges();
      selection.addRange(nextRange);
      announcementSavedRange = nextRange.cloneRange();
      document.getElementById("announceEditorHint").hidden = true;
    }

    function clearAnnouncementFormat() {
      restoreAnnouncementSelection();
      document.execCommand("removeFormat", false);
      saveAnnouncementSelection();
    }

    async function renderAnnouncementConfig(result, countEl) {
      const data = await api("/api/v1/admin/announcements");
      const items = data.announcements || [];
      announcementCache = {};
      items.forEach((item) => { announcementCache[item.id] = item; });
      const levelLabels = { info: "普通", warning: "提醒", important: "重要" };
      countEl.textContent = `共 ${items.length} 条`;
      result.innerHTML = `<div style="padding:0 12px 16px">
        <p class="table-note">客户端启动并联网时会拉取启用中的最新一条公告，显示在界面顶部横幅；用户关闭后不再重复展示同一条公告，离线时自动忽略。</p>
        <div class="custom-actions"><button type="button" onclick="openAnnouncementDialog(0)">新建公告</button></div>
        <div class="announce-list">${items.map((item) => `<article class="announce-item">
          <header>
            <span class="chip ${escapeHtml(item.level || "info")}">${levelLabels[item.level] || item.level}</span>
            <b>${escapeHtml(item.title)}</b>
            <span class="announce-meta">${item.active ? "已启用" : "已停用"} · ${formatAdminDate(item.updated_at || item.created_at)}</span>
          </header>
          <div class="announce-preview">${sanitizeAnnouncementHtml(item.body) || "（无正文）"}</div>
          <div class="custom-actions">
            <button type="button" onclick="openAnnouncementDialog(${item.id})">编辑</button>
            <button type="button" class="secondary" onclick="deleteAnnouncement(${item.id})">删除</button>
          </div>
        </article>`).join("") || '<p class="muted">还没有公告，点击「新建公告」发布第一条。</p>'}</div>
      </div>`;
    }

    function openAnnouncementDialog(id) {
      const item = announcementCache[id] || { title: "", body: "", level: "info", active: true };
      document.body.insertAdjacentHTML("beforeend", `
        <div class="overlay" id="announcementOverlay">
          <div class="dialog" role="dialog" aria-modal="true" aria-labelledby="announcementDialogTitle" style="width:min(720px,100%)">
            <button class="modal-close" type="button" onclick="closeAnnouncementDialog()" aria-label="关闭">×</button>
            <h3 id="announcementDialogTitle">${id ? "编辑公告" : "新建公告"}</h3>
            <div class="dialog-body">
              <label>标题<input id="announceTitleInput" maxlength="120" value="${escapeHtml(item.title || "")}"></label>
              <div class="announce-editor-label">正文</div>
              <div class="announce-editor-toolbar" aria-label="公告排版工具">
                <select aria-label="字重" onchange="setAnnouncementStyle('fontWeight',this.value);this.selectedIndex=0">
                  <option value="">字重</option><option value="400">常规</option><option value="500">中等</option><option value="600">半粗</option><option value="700">加粗</option><option value="800">特粗</option>
                </select>
                <select aria-label="字号" onchange="setAnnouncementStyle('fontSize',this.value);this.selectedIndex=0">
                  <option value="">字号</option><option value="12px">12 px</option><option value="14px">14 px</option><option value="16px">16 px</option><option value="18px">18 px</option><option value="20px">20 px</option><option value="24px">24 px</option><option value="28px">28 px</option><option value="32px">32 px</option>
                </select>
                <button type="button" class="secondary" onclick="clearAnnouncementFormat()">清除格式</button>
                <span>选中文字后设置字重或字号，Enter 换行</span>
              </div>
              <div id="announceBodyEditor" class="announce-editor" contenteditable="true" role="textbox" aria-multiline="true" aria-label="公告正文" onmouseup="saveAnnouncementSelection()" onkeyup="saveAnnouncementSelection()" onblur="saveAnnouncementSelection()"></div>
              <p class="announce-editor-hint" id="announceEditorHint" hidden>请先在正文中选中文字，再设置字重或字号。</p>
              <label>级别
                <select id="announceLevelInput">
                  <option value="info" ${item.level === "info" ? "selected" : ""}>普通</option>
                  <option value="warning" ${item.level === "warning" ? "selected" : ""}>提醒</option>
                  <option value="important" ${item.level === "important" ? "selected" : ""}>重要</option>
                </select>
              </label>
              <label class="check"><input type="checkbox" id="announceActiveInput" ${item.active === false ? "" : "checked"}> 立即启用</label>
              <p class="error" id="announceError" hidden></p>
            </div>
            <div class="actions">
              <button class="secondary" type="button" onclick="closeAnnouncementDialog()">取消</button>
              <button type="button" onclick="submitAnnouncement(${id || 0})">保存</button>
            </div>
          </div>
        </div>`);
      announcementSavedRange = null;
      document.getElementById("announceBodyEditor").innerHTML = announcementBodyToEditorHtml(item.body || "");
    }

    function closeAnnouncementDialog() {
      const overlay = document.getElementById("announcementOverlay");
      if (overlay) overlay.remove();
    }

    async function submitAnnouncement(id) {
      const title = document.getElementById("announceTitleInput").value.trim();
      const body = sanitizeAnnouncementHtml(document.getElementById("announceBodyEditor").innerHTML);
      const level = document.getElementById("announceLevelInput").value;
      const active = document.getElementById("announceActiveInput").checked;
      const errorBox = document.getElementById("announceError");
      if (!title) {
        errorBox.textContent = "公告标题不能为空";
        errorBox.hidden = false;
        return;
      }
      const url = id ? `/api/v1/admin/announcements/${id}` : "/api/v1/admin/announcements";
      const response = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}`
        },
        body: JSON.stringify({ title, body, level, active })
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        errorBox.textContent = payload.detail || payload.error || "保存失败";
        errorBox.hidden = false;
        return;
      }
      closeAnnouncementDialog();
      refresh();
    }

    async function deleteAnnouncement(id) {
      if (!(await confirmDialog({
        title: "删除公告",
        eyebrow: "官网业务 · 客户端公告",
        message: "删除后客户端将不再展示该公告，且不可恢复。确认删除？",
        confirmText: "删除",
        danger: true
      }))) return;
      const response = await fetch(`/api/v1/admin/announcements/${id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
      });
      if (response.status === 401) { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        alert(payload.detail || payload.error || "删除失败");
        return;
      }
      refresh();
    }

    async function refresh() {
      if (isCustomTable(activeTable)) {
        document.getElementById("pager").innerHTML = "";
        await refreshCustom();
        return;
      }
      searchTerm = document.getElementById("search").value.trim();
      try {
        const params = new URLSearchParams({
          limit: String(pageSize),
          offset: String(currentPage * pageSize),
        });
        if (searchTerm) params.set("search", searchTerm);
        if (MANAGED_TABLES.includes(activeTable)) {
          if (recordCreatedFrom) params.set("created_from", recordCreatedFrom);
          if (recordCreatedTo) params.set("created_to", recordCreatedTo);
        }
        const rows = await api(`/api/v1/admin/db/rows/${activeTable}?${params.toString()}`);
        renderRows(rows);
      } catch (error) {
        if (error.message === "unauthorized") { sessionStorage.removeItem("bidredact_admin_token"); location.reload(); return; }
        document.getElementById("result").innerHTML = `<div class="empty">${error.message}</div>`;
      }
      if (activeGroup === "model" && flywheelTimer) loadFlywheelSummary();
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


def _training_sample_key(domain: str, text: str) -> str:
    return hashlib.sha256(f"{domain}\n{text}".encode("utf-8")).hexdigest()


def _normalize_marked_text(raw_text: str) -> tuple[str, list[dict]] | None:
    """解析带 ⟦实体⟧ 标记的文本，返回 (纯文本, [{start,end,entity}])；标记不成对或实体为空返回 None。"""
    spans: list[dict] = []
    plain_parts: list[str] = []
    cursor = 0
    while True:
        start = raw_text.find(TRAINING_SAMPLE_MARKER_OPEN, cursor)
        if start < 0:
            plain_parts.append(raw_text[cursor:])
            break
        end = raw_text.find(TRAINING_SAMPLE_MARKER_CLOSE, start + 1)
        if end < 0:
            return None
        entity = raw_text[start + 1:end]
        if not entity:
            return None
        plain_parts.append(raw_text[cursor:start])
        span_start = sum(len(part) for part in plain_parts)
        plain_parts.append(entity)
        spans.append({"start": span_start, "end": span_start + len(entity), "entity": entity})
        cursor = end + 1
    return "".join(plain_parts), spans


def _parse_explicit_spans(explicit: Any, plain: str, default_decision: str) -> tuple[list[dict], str | None, int]:
    """解析偏移式 spans，返回 (spans, 错误信息, 自动修正条数)；错误时 spans 为空。

    自动修正是历史遗留的宽松口径：entity 与 text[start:end] 对不上时按实体文本唯一定位。
    切换严格口径前需要先拿到"历史上走过修正路径的行数"，本地原始导入文件已不可得，
    因此这里先把修正条数计数出来（观察期），不做静默入库的进一步扩权。
    """
    if explicit is None:
        return [], None, 0
    if not isinstance(explicit, list):
        return [], "spans 不是数组", 0
    spans: list[dict] = []
    repaired = 0
    for idx, span in enumerate(explicit):
        if not isinstance(span, dict):
            return [], f"spans[{idx}] 不是对象", repaired
        label = str(span.get("label") or "").strip().upper()
        if label not in VALID_CATEGORIES:
            return [], f"spans[{idx}].label 非法（{label or '空'}），须为官网 30 类敏感信息类别 key", repaired
        try:
            start = int(span["start"])
            end = int(span["end"])
        except (KeyError, TypeError, ValueError):
            return [], f"spans[{idx}] 缺少 start/end 或非整数", repaired
        entity = str(span.get("entity") or "")
        in_range = 0 <= start < end <= len(plain)
        repaired_here = False
        # 第三方数据集常见的偏移不准：entity 与 text[start:end] 对不上时，按实体文本唯一定位修正
        if not in_range or (entity and plain[start:end] != entity):
            if not entity:
                return [], f"spans[{idx}] 偏移越界（{start},{end}，text 长度 {len(plain)}）", repaired
            found = plain.find(entity)
            if found < 0 or plain.find(entity, found + 1) >= 0:
                return [], f"spans[{idx}].entity 与 text[start:end] 不一致，且无法在文本中唯一定位", repaired
            start, end = found, found + len(entity)
            repaired += 1
            repaired_here = True
        span_decision = str(span.get("decision") or default_decision).strip().lower()
        if span_decision not in VALID_DECISIONS:
            return [], f"spans[{idx}].decision 非法", repaired
        parsed_span = {
            "start": start, "end": end, "label": label,
            "entity": entity or plain[start:end], "decision": span_decision,
        }
        if repaired_here:
            # 留痕：入库后仍能分辨这条 span 的偏移是自动改过的
            parsed_span["repaired"] = True
        spans.append(parsed_span)
    return spans, None, repaired


def make_undo_batch() -> str:
    """生成一次删除操作的批次号，便于管理员整批撤销。"""
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + f"-{random.randrange(1 << 30):08x}"


def parse_imported_training_samples(
    content: str,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[list[dict], list[str]]:
    """解析后台导入的训练样本 JSONL，返回 (归一化样本, 错误信息)。

    支持三种写法（可混合，每行一个 JSON）：
      1) 标记式：{"text":"...⟦实体⟧...","label":"COMPANY","domain":"bidding_finance","decision":"accept"}
      2) 偏移式：{"text":"...","spans":[{"start":0,"end":4,"label":"PERSON"}],"domain":"..."}
         （也支持写成 entities；偏移与实体文本不一致时按实体文本定位修正）
      3) 负例：  {"text":"无实体句","spans":[],"hard_negative_reason":"...","domain":"..."}

    on_progress(已消费字符数, 已接受样本数)：用于后台导入进度展示。
    """
    samples: list[dict] = []
    errors: list[str] = []
    consumed = 0
    repaired_total = 0
    for line_no, line in enumerate(content.splitlines(), 1):
        consumed += len(line) + 1
        if on_progress is not None and line_no % 200 == 0:
            on_progress(consumed, len(samples))
        stripped = line.strip()
        if not stripped:
            continue
        try:
            row = json.loads(stripped)
        except json.JSONDecodeError as exc:
            errors.append(f"第 {line_no} 行：JSON 解析失败（{exc.msg}）")
            continue
        if not isinstance(row, dict):
            errors.append(f"第 {line_no} 行：不是 JSON 对象")
            continue

        domain = str(row.get("domain") or "").strip()
        if domain not in VALID_DOMAINS:
            errors.append(f"第 {line_no} 行：domain 非法（{domain or '空'}）")
            continue
        raw_text = str(row.get("text") or "")
        if not raw_text.strip():
            errors.append(f"第 {line_no} 行：text 为空")
            continue
        decision = str(row.get("decision") or "accept").strip().lower()
        if decision not in VALID_DECISIONS:
            errors.append(f"第 {line_no} 行：decision 非法（{decision}），须为 accept/reject")
            continue
        reason = str(row.get("hard_negative_reason") or "").strip() or None

        if TRAINING_SAMPLE_MARKER_OPEN in raw_text:
            parsed = _normalize_marked_text(raw_text)
            if parsed is None:
                errors.append(f"第 {line_no} 行：⟦⟧ 标记不成对或实体为空")
                continue
            plain, marked = parsed
            label = str(row.get("label") or "").strip().upper()
            if label not in VALID_CATEGORIES:
                errors.append(f"第 {line_no} 行：label 非法（{label or '空'}），须为官网 30 类敏感信息类别 key")
                continue
            spans = [{
                "start": m["start"], "end": m["end"], "label": label,
                "entity": m["entity"], "decision": decision,
            } for m in marked]
        else:
            plain = raw_text
            # 兼容 spans 与 entities 两种字段名（第三方标注集常用 entities）
            explicit = row.get("spans")
            if explicit is None:
                explicit = row.get("entities")
            # 30 类标签全部保留并参与训练；字段与偏移由 _parse_explicit_spans 校验
            spans, span_err, repaired = _parse_explicit_spans(explicit, plain, decision)
            if span_err:
                errors.append(f"第 {line_no} 行：{span_err}")
                continue
            repaired_total += repaired

        # 整体判定：含任一 accept span 即视为正例，否则为负例
        overall = "accept" if any(s["decision"] == "accept" for s in spans) else "reject"
        if overall == "reject" and reason is None:
            reason = "手动导入判定为误识别"
        samples.append({
            "domain": domain,
            "text": plain,
            "spans": spans,
            "decision": overall,
            "hard_negative_reason": reason,
            "note": str(row.get("note") or "").strip() or None,
        })
    if on_progress is not None:
        on_progress(consumed, len(samples))
    global AUTO_REPAIRED_SPANS
    AUTO_REPAIRED_SPANS = repaired_total
    if repaired_total:
        print(f"警告：本批有 {repaired_total} 个 span 的偏移与实体不一致，已按实体文本自动修正"
              f"（严格口径切换前先观察该计数）")
    return samples, errors


# ===== 训练样本导入预校验 =====
# 负例（reject / spans 为空）占比上限：负例过多会压过正例，把模型训成"漏识别"
# （线上事故中负例占比 70.6%，导致公司名整句漏识别、门禁失败）
# 训练规范：建议区间 8%–15%，硬上限 30%
TRAINING_NEG_RATIO_MAX = 0.3
# 负例文本里若出现以下"完整公司后缀"且前缀不是泛指修饰词，判定负例混进了真实公司名
_TRAINING_COMPANY_SUFFIX_RE = re.compile(
    r"[一-龥A-Za-z0-9（）()·]{2,12}?(?:股份有限公司|有限责任公司|有限公司|集团公司|集团|事务所|研究院|设计院|合作社)"
)
# 公司名前紧邻这些泛指修饰词时，视为合法的行业泛指负例（如"所属公司""下属公司"），不拦截
_TRAINING_GENERIC_PREFIX_RE = re.compile(
    r"(?:所属|下属|全资|关联|控股|参股|同一控制下|两家|各|等|本|其|该|投标|供应|中标|成交|候选"
    r"|潜在|合格|所有|任意|相关|类似|同类型|各类|多家|任意一家|以上|以下|母公司|子公司|分公司)$"
)
# 负例中含具体人名/地址线索（仅统计预警，默认不拦截，避免误伤合法负例）
_TRAINING_PERSON_RE = re.compile(
    r"(?:联系人|负责人|授权代表|经办人|法人代表|法定代表人|项目经理|项目负责人|专员|工程师"
    r"|会计师|律师|评审专家|股东|报关员|实施经理|法定代表人)"
    r"(?:姓名|名字|电话|手机|邮箱|地址)?[：:]?\s*([一-龥]{2,4})"
)
# "联系人电话""负责人姓名"这类是字段名而非人名，不计入可疑负例
_TRAINING_PERSON_NOISE = set("电话邮址姓名传真方式信息签字意见单位部门职务身份号码见附")
_TRAINING_ADDRESS_RE = re.compile(
    r"(?:地址|住所地|位于|注册地址|办公地址|经营地址|送达地址)[^，。；；]{3,40}?"
    r"(?:号|路|街|大道|层|楼|室|号院|大厦|广场)"
)


def _negative_contains_company(text: str) -> str | None:
    """若负例文本里含有非泛指的完整公司名，返回该公司名；否则返回 None。"""
    for match in _TRAINING_COMPANY_SUFFIX_RE.finditer(text):
        entity = match.group(0)
        # "某研究院""某某公司"这类带「某」的泛指占位不是真实主体，不算漏标
        if "某" in entity:
            continue
        prefix = text[max(0, match.start() - 4):match.start()]
        if _TRAINING_GENERIC_PREFIX_RE.search(prefix):
            continue
        return entity
    return None


def _negative_contains_person(text: str) -> bool:
    """负例里是否出现「职务 + 具体姓名」；纯字段名（联系人电话）不算。"""
    for match in _TRAINING_PERSON_RE.finditer(text):
        name = match.group(1)
        if any(char in _TRAINING_PERSON_NOISE for char in name):
            continue
        return True
    return False


def validate_training_samples(samples: list[dict]) -> tuple[list[str], dict]:
    """导入前的样本健康度校验。

    返回 (blocking_errors, stats)：
      - blocking_errors 非空时应拒绝导入（不写库），把错误逐条返回给管理员；
      - stats 始终返回，成功导入时也展示正/负例数量与可疑负例数，便于管理员核对。
    """
    total = len(samples)
    positive = [s for s in samples if s.get("decision") == "accept"]
    negative = [s for s in samples if s.get("decision") != "accept"]
    stats: dict[str, Any] = {
        "total": total,
        "positive": len(positive),
        "negative": len(negative),
        "negative_with_company": 0,
        "negative_with_person": 0,
        "negative_with_address": 0,
        "conflict_count": 0,
    }
    errors: list[str] = []

    # 1) 负例里混进真实公司名（本次事故的直接根因）
    bad_company_examples: list[str] = []
    for idx, sample in enumerate(negative, 1):
        entity = _negative_contains_company(sample.get("text") or "")
        if entity:
            stats["negative_with_company"] += 1
            if len(bad_company_examples) < 8:
                bad_company_examples.append(f"第{idx}条负例含公司名「{entity}」")
    if stats["negative_with_company"]:
        errors.append(
            f"发现 {stats['negative_with_company']} 条负例的文本里含有完整公司名"
            f"（负例整句会被标为 O，等于教模型'不要识别公司'，会导致公司名漏识别、门禁失败）。"
            f"示例：{ '；'.join(bad_company_examples) }。请把这些句子改为正例或删除后重导。"
        )

    # 2) 同一 (domain, text) 在本批里既有 accept 又有 reject → 标签冲突
    decision_by_key: dict[tuple[str, str], str] = {}
    conflict_examples: list[str] = []
    for idx, sample in enumerate(samples, 1):
        key = (sample.get("domain") or "", sample.get("text") or "")
        prev = decision_by_key.get(key)
        if prev and prev != sample.get("decision") and len(conflict_examples) < 5:
            conflict_examples.append(f"第{idx}条「{key[1][:30]}」同时标为正例和负例")
        decision_by_key.setdefault(key, sample.get("decision"))
    stats["conflict_count"] = len(conflict_examples)
    if conflict_examples:
        errors.append(
            f"发现同一条文本同时被标为正例和负例（标签矛盾，模型无法学习）："
            + "；".join(conflict_examples)
        )

    # 3) 负例占比过高
    # 口径分工：这里按「本批」计算，只防单次导入整批倒向负例；
    # 累积失衡由训练侧 tools/train_ner_from_feedback.py 的 check_pool_ratio
    # 对合并后的训练池计算，两者不重复。
    if total > 0:
        ratio = len(negative) / total
        if ratio > TRAINING_NEG_RATIO_MAX:
            errors.append(
                f"负例占比 {ratio * 100:.1f}% 超过 {TRAINING_NEG_RATIO_MAX * 100:.0f}% 上限"
                f"（正例 {len(positive)} / 负例 {len(negative)}）。负例过多会压制正例，"
                f"导致模型学成漏识别，请补充正例或删减负例后重导。"
            )

    # 4) span 结构自检：非法标签、偏移越界、偏移与实体不一致
    bad_span_examples: list[str] = []
    bad_span_count = 0
    for idx, sample in enumerate(samples, 1):
        text = sample.get("text") or ""
        for span in sample.get("spans") or []:
            label = span.get("label")
            try:
                start = int(span.get("start"))
                end = int(span.get("end"))
            except (TypeError, ValueError):
                bad_span_count += 1
                break
            entity = span.get("entity")
            problem = None
            if label not in VALID_CATEGORIES:
                problem = f"标签「{label}」不在 30 类内"
            elif not (0 <= start < end <= len(text)):
                problem = f"偏移越界 {start}-{end}（文本长度 {len(text)}）"
            elif entity is not None and str(entity) != text[start:end]:
                problem = f"偏移与实体不一致「{entity}」!=「{text[start:end]}」"
            if problem:
                bad_span_count += 1
                if len(bad_span_examples) < 5:
                    bad_span_examples.append(f"第{idx}条：{problem}")
                break
    if bad_span_count:
        errors.append(
            f"发现 {bad_span_count} 条样本的实体标注结构异常（会让模型学到错误边界）："
            + "；".join(bad_span_examples)
        )

    # 仅统计预警，不拦截
    for sample in negative:
        text = sample.get("text") or ""
        if _negative_contains_person(text):
            stats["negative_with_person"] += 1
        if _TRAINING_ADDRESS_RE.search(text):
            stats["negative_with_address"] += 1

    return errors, stats


def imported_training_rows(
    connection: sqlite3.Connection,
    training_job_no: str | None = None,
    include_deleted: bool = False,
) -> list[dict]:
    """读取手动导入样本；合并任务可读取历史样本引用，不改变原样本归属。"""
    if training_job_no is None:
        rows = connection.execute(
            """SELECT * FROM training_samples
               WHERE training_job_no IS NULL AND deleted_at IS NULL ORDER BY id ASC"""
        ).fetchall()
    else:
        direct_condition = "ts.training_job_no = ?"
        if not include_deleted:
            direct_condition += " AND ts.deleted_at IS NULL"
        rows = connection.execute(
            f"""SELECT DISTINCT ts.* FROM training_samples ts
                LEFT JOIN training_job_sample_refs ref
                  ON ref.sample_id = ts.id AND ref.job_no = ?
                WHERE ({direct_condition}) OR ref.job_no IS NOT NULL
                ORDER BY ts.id ASC""",
            (training_job_no, training_job_no),
        ).fetchall()
    samples: list[dict] = []
    for row in rows:
        try:
            spans = json.loads(row["spans"] or "[]")
        except json.JSONDecodeError:
            continue
        samples.append({
            "id": f"manual-{row['id']}",
            "version": "v1",
            "domain": row["domain"],
            "doc_type": "manual_import",
            "source": "manual_import",
            "review_status": "confirmed",
            "text": row["text"],
            "spans": spans,
            "hard_negative_reason": row["hard_negative_reason"],
            "created_at": row["created_at"],
        })
    return samples


def _dedupe_training_samples(samples: list[dict]) -> list[dict]:
    """按 (domain, text) 去重；云端反馈与手动导入样本合并时避免重复训练同一条。"""
    seen: dict[tuple[str, str], dict] = {}
    for sample in samples:
        key = (str(sample.get("domain") or ""), str(sample.get("text") or ""))
        if key not in seen:
            seen[key] = sample
    return list(seen.values())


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
    truncated = 0
    misaligned = 0
    for row in rows:
        context = str(row["context"] or "")
        start = context.find("⟦")
        end = context.find("⟧", start + 1) if start >= 0 else -1
        if start < 0 or end <= start + 1:
            continue
        entity = context[start + 1:end]
        # 过渡期兜底：旧版客户端用 find 重新定位，重复实体时会把标记标到第一次出现处。
        # 切片与实体不同串 → 截断；旧版本且实体多次出现 → 无法消歧，两者都跳过并分别计数。
        reason = marker_skip_reason(context, entity, str(row["entity"] or "").strip(), row["app_version"])
        if reason == "truncated":
            truncated += 1
            continue
        if reason == "misaligned":
            misaligned += 1
            continue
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
    global MARKER_TRUNCATED_SKIPS, MARKER_MISALIGNED_SKIPS
    MARKER_TRUNCATED_SKIPS += truncated
    MARKER_MISALIGNED_SKIPS += misaligned
    if truncated or misaligned:
        print(f"警告：跳过云端样本 截断 {truncated} 条 / 错位 {misaligned} 条"
              f"（累计 截断 {MARKER_TRUNCATED_SKIPS} / 错位 {MARKER_MISALIGNED_SKIPS}）")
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
        headers={
            "Content-Disposition": attachment_disposition(filename),
            "Cache-Control": "no-store",
            "X-Skipped-Truncated": str(MARKER_TRUNCATED_SKIPS),
            "X-Skipped-Misaligned": str(MARKER_MISALIGNED_SKIPS),
        },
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


# ===== 训练样本导入进度 =====
# 前端上传时带上 import_id，服务端在解析/校验/写库各阶段更新进度，前端按 id 轮询展示
IMPORT_PROGRESS: dict[str, dict[str, Any]] = {}
IMPORT_PROGRESS_TTL_SECONDS = 1800


def import_progress_update(import_id: str, **fields: Any) -> None:
    if not import_id:
        return
    entry = IMPORT_PROGRESS.setdefault(import_id, {"import_id": import_id, "created_at": now_iso()})
    entry.update(fields)
    entry["updated_at"] = now_iso()


def import_progress_prune() -> None:
    """清理超过 30 分钟的进度记录，避免长期占用内存"""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=IMPORT_PROGRESS_TTL_SECONDS)
    for key, entry in list(IMPORT_PROGRESS.items()):
        raw = entry.get("updated_at") or entry.get("created_at") or ""
        try:
            updated = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            updated = cutoff
        if updated < cutoff:
            IMPORT_PROGRESS.pop(key, None)


@app.get("/api/v1/admin/training/samples/import/progress")
def training_sample_import_progress(
    import_id: str,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """查询某次训练样本导入的实时进度（供后台轮询）"""
    import_progress_prune()
    entry = IMPORT_PROGRESS.get(compact(import_id, 80))
    if entry is None:
        raise HTTPException(status_code=404, detail="没有找到导入进度记录")
    return entry


@app.post("/api/v1/admin/training/samples/import")
async def import_training_samples(
    file: UploadFile = File(...),
    import_id: str = Form(default=""),
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """后台手动导入训练样本（JSONL）；导入即视为已确认，直接进入训练池。"""
    import_id = compact(import_id, 80)
    total_chars = 0
    raw = await file.read()
    if len(raw) > TRAINING_SAMPLE_IMPORT_MAX:
        import_progress_update(import_id, stage="error", percent=100, message="文件超过 30MB，已拒绝导入")
        raise HTTPException(status_code=413, detail="文件过大，单次导入不超过 30MB")
    import_progress_update(import_id, stage="parsing", percent=2, parsed=0)
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        import_progress_update(import_id, stage="error", percent=100, message="文件不是 UTF-8 编码")
        raise HTTPException(status_code=400, detail="文件须为 UTF-8 编码的 JSONL")
    total_chars = len(content) or 1
    samples, errors = parse_imported_training_samples(
        content,
        on_progress=lambda consumed, parsed: import_progress_update(
            import_id, stage="parsing",
            percent=2 + int(43 * min(consumed, total_chars) / total_chars),
            parsed=parsed,
        ),
    )
    if not samples:
        detail = "；".join(errors[:10]) if errors else "未解析到任何有效样本"
        import_progress_update(import_id, stage="error", percent=100, message=detail)
        raise HTTPException(status_code=400, detail=detail)
    import_progress_update(import_id, stage="validating", percent=50, parsed=len(samples))
    # 导入前预校验：数据有问题直接拦截，不写库，避免训练一个多小时后才发现门禁失败
    blocking_errors, stats = validate_training_samples(samples)
    if blocking_errors:
        import_progress_update(import_id, stage="error", percent=100, message="样本校验未通过，已阻止导入")
        raise HTTPException(
            status_code=400,
            detail="样本校验未通过，已阻止导入（未写入任何数据）：\n" + "\n".join(blocking_errors),
        )
    timestamp = now_iso()
    inserted = 0
    restored = 0
    skipped = 0
    total_samples = len(samples)
    import_progress_update(import_id, stage="writing", percent=55, parsed=total_samples,
                           done=0, total=total_samples, inserted=0, restored=0, skipped=0)
    connection = connect_db()
    try:
        with connection:
            for index, sample in enumerate(samples, 1):
                key = _training_sample_key(sample["domain"], sample["text"])
                spans_json = json.dumps(sample["spans"], ensure_ascii=False, separators=(",", ":"))
                # 若同一样本此前被软删除，重新导入视为恢复
                revived = connection.execute(
                    """UPDATE training_samples
                       SET deleted_at = NULL, delete_batch = NULL, training_job_no = NULL,
                           spans = ?, decision = ?, hard_negative_reason = ?, note = ?
                       WHERE sample_key = ? AND deleted_at IS NOT NULL""",
                    (spans_json, sample["decision"], sample["hard_negative_reason"],
                     sample["note"], key),
                ).rowcount
                if revived:
                    restored += 1
                else:
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO training_samples
                           (sample_key, domain, text, spans, decision, source, hard_negative_reason, note, created_at)
                           VALUES (?, ?, ?, ?, ?, 'manual_import', ?, ?, ?)""",
                        (key, sample["domain"], sample["text"], spans_json,
                         sample["decision"], sample["hard_negative_reason"], sample["note"], timestamp),
                    )
                    if cursor.rowcount > 0:
                        inserted += 1
                    else:
                        skipped += 1
                if import_id and (index % 100 == 0 or index == total_samples):
                    import_progress_update(
                        import_id, stage="writing",
                        percent=55 + int(40 * index / total_samples),
                        done=index, total=total_samples,
                        inserted=inserted, restored=restored, skipped=skipped,
                    )
    finally:
        connection.close()
    import_progress_update(
        import_id, stage="done", percent=100, parsed=total_samples,
        done=total_samples, total=total_samples,
        inserted=inserted, restored=restored, skipped=skipped,
    )
    try:
        connection = connect_db()
        try:
            with connection:
                connection.execute(
                    """INSERT INTO training_import_stats
                       (created_at, parsed, inserted, restored, skipped_duplicate,
                        auto_repaired, error_lines)
                       VALUES (?,?,?,?,?,?,?)""",
                    (timestamp, len(samples), inserted, restored, skipped,
                     AUTO_REPAIRED_SPANS, len(errors)),
                )
        finally:
            connection.close()
    except sqlite3.Error as exc:
        print(f"警告：导入统计落库失败（不影响导入结果）：{exc}")
    return {
        "accepted": True,
        "parsed": len(samples),
        "inserted": inserted,
        "restored": restored,
        "skipped_duplicate": skipped,
        "errors": errors[:50],
        "stats": stats,
        "auto_repaired": AUTO_REPAIRED_SPANS,
    }


@app.delete("/api/v1/admin/training/samples/{sample_id}")
def delete_training_sample(sample_id: int, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    """软删除一条手动导入的训练样本，可由管理员撤销恢复。"""
    batch = make_undo_batch()
    connection = connect_db()
    try:
        locked = connection.execute(
            """SELECT COUNT(*) AS c FROM training_samples ts
               JOIN training_jobs tj ON tj.job_no = ts.training_job_no
               WHERE ts.id = ? AND tj.status IN ('pending', 'running')""",
            (sample_id,),
        ).fetchone()["c"]
        if locked:
            raise HTTPException(
                status_code=409,
                detail="该样本正被待领取/训练中的任务占用，不能删除。请先在「训练任务」取消该任务或等待完成。",
            )
        with connection:
            deleted = connection.execute(
                """UPDATE training_samples SET deleted_at = ?, delete_batch = ?
                   WHERE id = ? AND deleted_at IS NULL""",
                (now_iso(), batch, sample_id),
            ).rowcount
    finally:
        connection.close()
    if deleted == 0:
        raise HTTPException(status_code=404, detail="样本不存在")
    return {"accepted": True, "deleted": deleted, "undo_batch": batch}


@app.post("/api/v1/admin/training/samples/bulk-delete")
def bulk_delete_training_samples(
    payload: TrainingSampleBulkDeleteRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """批量删除手动导入样本：按 ids 删除，或 delete_all 清空样本池。"""
    if not payload.delete_all and not payload.ids:
        raise HTTPException(status_code=400, detail="未选择要删除的样本")
    batch = make_undo_batch()
    connection = connect_db()
    try:
        locked_sql = """SELECT COUNT(*) AS c FROM training_samples ts
                        JOIN training_jobs tj ON tj.job_no = ts.training_job_no
                        WHERE tj.status IN ('pending', 'running')"""
        if payload.delete_all:
            locked = connection.execute(locked_sql).fetchone()["c"]
            if locked:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"有 {locked} 条样本正被待领取/训练中的任务占用，不能删除。"
                        "请先在「训练任务」取消该任务，或等待其完成后再删除。"
                    ),
                )
            with connection:
                deleted = connection.execute(
                    """UPDATE training_samples SET deleted_at = ?, delete_batch = ?
                       WHERE deleted_at IS NULL""",
                    (now_iso(), batch),
                ).rowcount
        else:
            placeholders = ",".join("?" for _ in payload.ids)
            locked = connection.execute(
                locked_sql + f" AND ts.id IN ({placeholders})", payload.ids
            ).fetchone()["c"]
            if locked:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"选中的样本中有 {locked} 条正被待领取/训练中的任务占用，不能删除。"
                        "请先在「训练任务」取消该任务，或等待其完成后再删除。"
                    ),
                )
            with connection:
                deleted = connection.execute(
                    f"""UPDATE training_samples SET deleted_at = ?, delete_batch = ?
                        WHERE id IN ({placeholders}) AND deleted_at IS NULL""",
                    [now_iso(), batch, *payload.ids],
                ).rowcount
    finally:
        connection.close()
    return {"accepted": True, "deleted": deleted, "undo_batch": batch}


@app.post("/api/v1/admin/training/samples/restore")
def restore_training_samples(
    payload: TrainingSampleRestoreRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """撤销一次软删除：把该批次删除的样本恢复回样本池。"""
    connection = connect_db()
    try:
        with connection:
            restored = connection.execute(
                """UPDATE training_samples SET deleted_at = NULL, delete_batch = NULL
                   WHERE delete_batch = ? AND deleted_at IS NOT NULL""",
                (payload.batch,),
            ).rowcount
    finally:
        connection.close()
    return {"accepted": True, "restored": restored}


@app.post("/api/v1/admin/training/jobs/{job_no}/cancel")
def cancel_training_job(job_no: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    """取消待领取/失败的训练任务：释放其占用的样本并删除任务记录。"""
    normalized = compact(job_no, 40)
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid job number")
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT * FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="训练任务不存在")
        if job["status"] == "running":
            raise HTTPException(status_code=409, detail="任务正在训练中，不能取消；请等待训练结束")
        if job["status"] == "completed":
            raise HTTPException(status_code=409, detail="任务已完成，不能取消")
        with connection:
            connection.execute(
                "UPDATE training_samples SET training_job_no = NULL WHERE training_job_no = ?",
                (normalized,),
            )
            connection.execute("DELETE FROM training_job_sample_refs WHERE job_no = ?", (normalized,))
            connection.execute("DELETE FROM training_jobs WHERE job_no = ?", (normalized,))
    finally:
        connection.close()
    return {"accepted": True, "job_no": normalized}


@app.post("/api/v1/admin/training/jobs/bulk-cancel")
def bulk_cancel_training_jobs(
    payload: TrainingJobBulkCancelRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """批量取消待领取/失败的训练任务，释放样本；已完成/训练中的任务不受影响。"""
    if not payload.cancel_all and not payload.job_nos:
        raise HTTPException(status_code=400, detail="未选择要取消的任务")
    connection = connect_db()
    try:
        if payload.cancel_all:
            rows = connection.execute(
                "SELECT job_no FROM training_jobs WHERE status IN ('pending', 'failed')"
            ).fetchall()
        else:
            placeholders = ",".join("?" for _ in payload.job_nos)
            rows = connection.execute(
                f"""SELECT job_no FROM training_jobs
                    WHERE status IN ('pending', 'failed') AND job_no IN ({placeholders})""",
                payload.job_nos,
            ).fetchall()
        job_nos = [row["job_no"] for row in rows]
        with connection:
            for job_no in job_nos:
                connection.execute(
                    "UPDATE training_samples SET training_job_no = NULL WHERE training_job_no = ?",
                    (job_no,),
                )
                connection.execute("DELETE FROM training_job_sample_refs WHERE job_no = ?", (job_no,))
                connection.execute("DELETE FROM training_jobs WHERE job_no = ?", (job_no,))
    finally:
        connection.close()
    return {"accepted": True, "cancelled": len(job_nos)}


@app.get("/api/v1/admin/flywheel/summary")
def flywheel_summary(_: None = Depends(require_admin_token)) -> dict[str, Any]:
    """模型飞轮总览：供后台步骤条与训练完成提醒使用。"""
    connection = connect_db()
    try:
        sample_counts = connection.execute(
            """SELECT COUNT(*) AS total,
                      COALESCE(SUM(CASE WHEN training_job_no IS NULL THEN 1 ELSE 0 END), 0) AS unused
               FROM training_samples WHERE deleted_at IS NULL"""
        ).fetchone()
        pending_reviews = connection.execute(
            "SELECT COUNT(*) AS c FROM feedback_submissions WHERE review_status = 'pending'"
        ).fetchone()["c"]
        approved_unused = connection.execute(
            """SELECT COUNT(*) AS c FROM feedback_submissions
               WHERE review_status = 'approved' AND training_job_no IS NULL"""
        ).fetchone()["c"]
        job = connection.execute(
            """SELECT job_no, status, gate_status, sample_count, note, created_at, finished_at,
                      progress, progress_note, preview_at, preview_note
               FROM training_jobs ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        release = connection.execute(
            """SELECT release_no, version, platform, status, progress, progress_note, created_at, finished_at
               FROM release_jobs ORDER BY id DESC LIMIT 1"""
        ).fetchone()
    finally:
        connection.close()
    return {
        "samples_total": sample_counts["total"] if sample_counts else 0,
        "samples_unused": sample_counts["unused"] if sample_counts else 0,
        "pending_reviews": pending_reviews,
        "approved_unused": approved_unused,
        "training_job": dict(job) if job else None,
        "release_job": dict(release) if release else None,
        "online_version": current_manifest_version(),
    }


@app.get("/api/v1/admin/training/samples/template")
def download_training_sample_template(_: None = Depends(require_admin_token)) -> Response:
    """下载训练样本导入模板（JSONL），覆盖标记式 / 偏移式 / 负例三种写法。"""
    lines = [
        json.dumps({"domain": "bidding_finance", "text": "投标人：⟦示例科技有限公司⟧（盖章）",
                    "label": "COMPANY", "decision": "accept"}, ensure_ascii=False),
        json.dumps({"domain": "legal", "text": "原告⟦示例人员甲⟧向法院提起诉讼",
                    "label": "PERSON", "decision": "accept"}, ensure_ascii=False),
        json.dumps({"domain": "bidding_finance", "text": "联系电话：⟦13812345678⟧。",
                    "label": "PHONE", "decision": "accept"}, ensure_ascii=False),
        json.dumps({"domain": "government_it", "text": "统一社会信用代码：⟦91330100MA2ABCDEF1⟧。",
                    "label": "CREDITCODE", "decision": "accept"}, ensure_ascii=False),
        json.dumps({"domain": "bidding_finance", "text": "方案中给出合规的处理路，并说明关键难点。",
                    "spans": [], "hard_negative_reason": "处理路不是 ADDRESS", "decision": "reject"},
                   ensure_ascii=False),
        json.dumps({"domain": "government_it",
                    "text": "经办人：示例人员乙，联系地址：示例市示例区示例路88号",
                    "spans": [{"start": 4, "end": 9, "label": "PERSON", "entity": "示例人员乙"},
                              {"start": 15, "end": 27, "label": "ADDRESS", "entity": "示例市示例区示例路88号"}],
                    "decision": "accept"}, ensure_ascii=False),
        json.dumps({"domain": "bidding_finance",
                    "text": "本次采购预算为人民币壹佰万元整",
                    "spans": [{"start": 7, "end": 9, "label": "PERSON", "entity": "人民", "decision": "reject"}],
                    "hard_negative_reason": "‘人民’不是具体人名，属于误识别", "decision": "reject"},
                   ensure_ascii=False),
    ]
    body = "\n".join(lines) + "\n"
    return Response(
        content=body, media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": attachment_disposition("bidredact-training-template.jsonl"),
                 "Cache-Control": "no-store"},
    )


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
        cloud_samples = training_rows(submission_ids)
        manual_samples = imported_training_rows(connection, None)
        samples = _dedupe_training_samples(cloud_samples + manual_samples)
        if not samples:
            active = connection.execute(
                """SELECT job_no, status FROM training_jobs
                   WHERE status IN ('pending', 'running') ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            if active is not None:
                status_cn = "待领取" if active["status"] == "pending" else "训练中"
                total = connection.execute(
                    "SELECT COUNT(*) AS c FROM training_samples WHERE deleted_at IS NULL"
                ).fetchone()["c"]
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"没有可训练的新样本：已有{status_cn}的训练任务 {active['job_no']}，"
                        f"样本池的 {total} 条样本已被该任务占用。"
                        "请在本机启动 training_worker 领取并完成该任务，不要重复点击「开始训练」。"
                    ),
                )
            raise HTTPException(
                status_code=400,
                detail="没有可训练样本：已审核的提交可能都是「仅哈希/仅结果」模式，且训练样本池为空",
            )
        job_no = f"TR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
        timestamp = now_iso()
        with connection:
            # 记录本次占用的手动样本 id：任务失败时服务端会解绑样本，
            # 后台「重置」需要靠这份快照把样本重新绑定回来，否则重领会因无样本秒失败
            manual_ids = [
                row["id"] for row in connection.execute(
                    """SELECT id FROM training_samples
                       WHERE training_job_no IS NULL AND deleted_at IS NULL ORDER BY id ASC"""
                ).fetchall()
            ]
            connection.execute(
                """INSERT INTO training_jobs
                   (job_no, status, requested_by, submission_ids, sample_ids, sample_count,
                    progress, progress_note, created_at)
                   VALUES (?, 'pending', ?, ?, ?, ?, 0, '等待 worker 领取', ?)""",
                (job_no, "admin", json.dumps(submission_ids), json.dumps(manual_ids),
                 len(samples), timestamp),
            )
            connection.executemany(
                "UPDATE feedback_submissions SET training_job_no = ? WHERE submission_id = ?",
                [(job_no, submission_id) for submission_id in submission_ids],
            )
            # 锁定本次使用的手动导入样本，避免被后续任务重复使用
            connection.execute(
                "UPDATE training_samples SET training_job_no = ? WHERE training_job_no IS NULL AND deleted_at IS NULL",
                (job_no,),
            )
    finally:
        connection.close()
    return {
        "job_no": job_no,
        "sample_count": len(samples),
        "submission_count": len(submission_ids),
        "manual_count": len(manual_samples),
        "status": "pending",
    }


@app.post("/api/v1/admin/training/jobs/merge")
def merge_training_jobs(
    payload: TrainingJobMergeRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """合并多个历史任务的样本重新训练，产出单一模型后再走原有发版流程。"""
    job_nos = list(dict.fromkeys(compact(value, 40) for value in payload.job_nos if compact(value, 40)))
    if len(job_nos) < 2:
        raise HTTPException(status_code=400, detail="请至少选择两个已完成的训练任务")
    if len(job_nos) > 20:
        raise HTTPException(status_code=400, detail="一次最多合并 20 个训练任务")
    connection = connect_db()
    try:
        placeholders = ",".join("?" for _ in job_nos)
        rows = connection.execute(
            f"SELECT * FROM training_jobs WHERE job_no IN ({placeholders})", job_nos
        ).fetchall()
        jobs = {row["job_no"]: row for row in rows}
        missing = [job_no for job_no in job_nos if job_no not in jobs]
        if missing:
            raise HTTPException(status_code=404, detail=f"训练任务不存在：{', '.join(missing)}")
        invalid = [job_no for job_no in job_nos if jobs[job_no]["status"] != "completed"]
        if invalid:
            raise HTTPException(
                status_code=400,
                detail=f"只能合并已完成的任务，请取消选择：{', '.join(invalid)}",
            )
        active = connection.execute(
            """SELECT job_no, status FROM training_jobs
               WHERE status IN ('pending', 'running') ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        if active is not None:
            status_cn = "待领取" if active["status"] == "pending" else "训练中"
            raise HTTPException(
                status_code=409,
                detail=f"已有{status_cn}任务 {active['job_no']}，请等待完成或取消后再合并重训",
            )

        submission_ids = list(dict.fromkeys(
            submission_id
            for source_job_no in job_nos
            for submission_id in json.loads(jobs[source_job_no]["submission_ids"] or "[]")
        ))
        cloud_samples = training_rows(submission_ids)
        manual_by_id: dict[str, dict] = {}
        for source_job_no in job_nos:
            for sample in imported_training_rows(connection, source_job_no, include_deleted=True):
                manual_by_id.setdefault(sample["id"], sample)
        manual_samples = list(manual_by_id.values())
        samples = _dedupe_training_samples(cloud_samples + manual_samples)
        if not samples:
            raise HTTPException(status_code=400, detail="所选任务没有可合并的训练样本")

        job_no = f"TR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
        timestamp = now_iso()
        with connection:
            connection.execute(
                """INSERT INTO training_jobs
                   (job_no, status, requested_by, submission_ids, sample_count,
                    progress, progress_note, source_job_nos, note, created_at)
                   VALUES (?, 'pending', 'admin_merge', ?, ?, 0, '等待 worker 领取', ?, ?, ?)""",
                (job_no, json.dumps(submission_ids), len(samples), json.dumps(job_nos),
                 f"合并 {len(job_nos)} 个历史任务的样本重新训练", timestamp),
            )
            connection.executemany(
                "INSERT OR IGNORE INTO training_job_sample_refs (job_no, sample_id) VALUES (?, ?)",
                [(job_no, int(sample["id"].removeprefix("manual-"))) for sample in manual_samples],
            )
    finally:
        connection.close()
    return {
        "job_no": job_no,
        "source_job_nos": job_nos,
        "source_job_count": len(job_nos),
        "sample_count": len(samples),
        "submission_count": len(submission_ids),
        "manual_count": len(manual_samples),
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
        connection.execute(
            """UPDATE preview_tasks SET status = 'failed', finished_at = ?,
                      note = COALESCE(note, '') || '（超时自动回收）'
               WHERE status = 'running' AND started_at IS NOT NULL AND started_at < ?""",
            (now_iso(), cutoff),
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
                """UPDATE training_jobs
                   SET status = 'running', started_at = ?, progress = 1,
                       progress_note = '已领取，准备训练数据'
                   WHERE id = (SELECT id FROM training_jobs WHERE status = 'pending' ORDER BY id ASC LIMIT 1)
                   RETURNING *""",
                (timestamp,),
            ).fetchone()
        if job is None:
            return {"job": None, "samples": []}
        submission_ids = json.loads(job["submission_ids"] or "[]")
        cloud_samples = training_rows(submission_ids)
        manual_samples = imported_training_rows(connection, job["job_no"])
        samples = _dedupe_training_samples(cloud_samples + manual_samples)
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
                       sample_count = COALESCE(?, sample_count), gate_status = ?, gate_report = ?,
                       progress = CASE WHEN ? = 'completed' THEN 100 ELSE progress END,
                       progress_note = CASE WHEN ? = 'completed' THEN '训练完成' ELSE progress_note END
                   WHERE job_no = ? AND status = 'running'""",
                (payload.status, timestamp, compact(payload.note, 2000) or None,
                 compact(payload.model_output, 500) or None, compact(payload.metrics, 2000) or None,
                 payload.sample_count, payload.gate_status, compact(payload.gate_report, 2000) or None,
                 payload.status, payload.status,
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
                connection.execute(
                    "UPDATE training_samples SET training_job_no = NULL WHERE training_job_no = ?",
                    (normalized,),
                )
            elif payload.status == "completed":
                # 训练完成后自动清理本次使用的样本（软删除，可按批次恢复）
                connection.execute(
                    """UPDATE training_samples SET deleted_at = ?, delete_batch = ?
                       WHERE training_job_no = ? AND deleted_at IS NULL""",
                    (timestamp, f"auto-{normalized}", normalized),
                )
    finally:
        connection.close()
    return {"accepted": True, "job_no": normalized, "status": payload.status,
            "gate_status": payload.gate_status}


@app.post("/api/v1/training/jobs/{job_no}/progress")
def report_training_progress(
    job_no: str,
    payload: TrainingJobProgressRequest,
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    """worker 上报训练进度，供后台步骤条展示百分比。"""
    normalized = compact(job_no, 40)
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid job number")
    connection = connect_db()
    try:
        with connection:
            updated = connection.execute(
                """UPDATE training_jobs SET progress = ?, progress_note = ?
                   WHERE job_no = ? AND status = 'running'""",
                (payload.progress, compact(payload.note, 200) or None, normalized),
            ).rowcount
    finally:
        connection.close()
    if updated == 0:
        raise HTTPException(status_code=409, detail="任务不在训练中，无法更新进度")
    return {"accepted": True, "job_no": normalized, "progress": payload.progress}


@app.post("/api/v1/admin/training/jobs/{job_no}/reset")
def reset_training_job(job_no: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    """把卡住或失败的任务重置为待领取，并把样本重新绑定回任务。

    任务判定失败时服务端会把云端提交与手动样本退回样本池（training_job_no 置空）。
    重置若不恢复绑定，worker 领取后会因「没有可训练样本」立刻再次失败。
    """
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
        submission_ids = json.loads(job["submission_ids"] or "[]")
        sample_ids = json.loads(job["sample_ids"] or "[]")
        restored = 0
        with connection:
            connection.execute(
                """UPDATE training_jobs SET status = 'pending', started_at = NULL, finished_at = NULL,
                          gate_status = 'pending', gate_report = NULL
                   WHERE job_no = ?""",
                (normalized,),
            )
            # 只回绑已被退回样本池的记录，避免抢占其他任务正在使用的样本
            for start in range(0, len(submission_ids), 400):
                chunk = submission_ids[start:start + 400]
                connection.execute(
                    f"""UPDATE feedback_submissions SET training_job_no = ?
                        WHERE training_job_no IS NULL
                          AND submission_id IN ({','.join('?' * len(chunk))})""",
                    (normalized, *chunk),
                )
            for start in range(0, len(sample_ids), 400):
                chunk = sample_ids[start:start + 400]
                cursor = connection.execute(
                    f"""UPDATE training_samples SET training_job_no = ?
                        WHERE training_job_no IS NULL AND deleted_at IS NULL
                          AND id IN ({','.join('?' * len(chunk))})""",
                    (normalized, *chunk),
                )
                restored += cursor.rowcount
    finally:
        connection.close()
    return {"accepted": True, "job_no": normalized, "status": "pending", "restored_samples": restored}


RELEASE_PLATFORMS = ("macos", "windows")


def load_manifest() -> dict[str, Any]:
    path = RELEASE_DIR / "manifest.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def manifest_platform_entry(manifest: dict[str, Any], platform: str) -> dict[str, Any]:
    """读取清单里某个平台的安装包信息；只有老清单（无 platforms 字段）才按 macOS 兼容。"""
    platforms = manifest.get("platforms")
    if isinstance(platforms, dict):
        entry = platforms.get(platform)
        return entry if isinstance(entry, dict) else {}
    if platform == "macos" and manifest.get("download_key"):
        return {
            "version": manifest.get("version"),
            "download_key": manifest.get("download_key"),
            "sha256": manifest.get("sha256"),
            "size": manifest.get("size"),
            "notes": manifest.get("notes"),
            "published_at": manifest.get("published_at"),
        }
    return {}


def current_manifest_version(platform: str = "") -> str:
    manifest = load_manifest()
    if platform:
        return str(manifest_platform_entry(manifest, platform).get("version") or "")
    versions = [str(manifest_platform_entry(manifest, name).get("version") or "")
                for name in RELEASE_PLATFORMS]
    versions.append(str(manifest.get("version") or ""))
    best = ""
    for version in versions:
        if version and version_tuple(version) > version_tuple(best):
            best = version
    return best


def version_tuple(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", str(value or ""))
    return tuple(int(number) for number in numbers) if numbers else (0,)


GITHUB_DISPATCH_REPO = os.environ.get("GITHUB_DISPATCH_REPO", "wen134-123/Desensitization")
GITHUB_DISPATCH_WORKFLOW = os.environ.get("GITHUB_DISPATCH_WORKFLOW", "windows-release.yml")
GITHUB_DISPATCH_REF = os.environ.get("GITHUB_DISPATCH_REF", "main")


def trigger_windows_build(version: str) -> tuple[bool, str]:
    """触发 GitHub Actions 构建 Windows 安装包。

    未配置 GITHUB_DISPATCH_TOKEN 或调用失败时只记录原因，不阻断发版任务创建。
    """
    token = os.environ.get("GITHUB_DISPATCH_TOKEN", "").strip()
    if not token:
        return False, "未配置 GITHUB_DISPATCH_TOKEN，请到 GitHub Actions 手动触发构建"
    payload = json.dumps({
        "ref": GITHUB_DISPATCH_REF,
        "inputs": {"version": version, "upload": "true"},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{GITHUB_DISPATCH_REPO}"
        f"/actions/workflows/{GITHUB_DISPATCH_WORKFLOW}/dispatches",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "bidredact-release",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status in (201, 204):
                return True, f"已触发 GitHub 构建 Windows {version}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:160]
        return False, f"触发 GitHub 构建失败：HTTP {exc.code} {detail}"
    except Exception as exc:  # 网络异常只记录，发版任务保持可用
        return False, f"触发 GitHub 构建失败：{exc}"
    return False, "触发 GitHub 构建失败：未知响应"


@app.post("/api/v1/admin/training/jobs/{job_no}/release")
def create_release_job(
    job_no: str,
    payload: ReleaseRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """一次发版生成 macOS / Windows 两条任务，共用版本号与发版批次号。"""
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
            """SELECT release_no, platform, version, status FROM release_jobs
               WHERE job_no = ? AND status != 'failed'""",
            (normalized,),
        ).fetchall()
        requested = list(dict.fromkeys(platform for platform in payload.platforms if platform in RELEASE_PLATFORMS))
        if payload.platforms and not requested:
            raise HTTPException(status_code=400, detail="无效的平台，仅支持 macos / windows")
        if requested:
            targets = requested
        else:
            published = {str(row["platform"] or "macos") for row in existing if row["status"] == "completed"}
            targets = [platform for platform in RELEASE_PLATFORMS if platform not in published]
            if not targets:
                raise HTTPException(status_code=409, detail="该训练任务已在 macOS 与 Windows 两个平台发布")
        in_progress = [row for row in existing if row["status"] in ("pending", "running")]
        conflict = next(
            (row for row in in_progress
             if str(row["platform"] or "macos") in targets and row["version"] != payload.version),
            None,
        )
        if conflict is not None:
            raise HTTPException(status_code=409, detail=f"该训练任务已有进行中的发版任务：{conflict['release_no']}")
        queued = {str(row["platform"] or "macos") for row in in_progress if row["version"] == payload.version}
        targets = [platform for platform in targets if platform not in queued]
        published_versions: dict[str, str] = {}
        for row in existing:
            if row["status"] != "completed":
                continue
            platform = str(row["platform"] or "macos")
            previous = published_versions.get(platform)
            if previous is None or version_tuple(row["version"]) > version_tuple(previous):
                published_versions[platform] = row["version"]
        latest = current_manifest_version()
        if not requested and latest and version_tuple(payload.version) <= version_tuple(latest):
            raise HTTPException(
                status_code=400,
                detail=f"版本号必须高于线上当前版本 {latest}",
            )
        for platform in targets:
            previous = published_versions.get(platform)
            if previous and version_tuple(payload.version) <= version_tuple(previous):
                raise HTTPException(
                    status_code=400,
                    detail=f"{platform} 已发布 v{previous}，新版本号必须更高",
                )
        if not targets:
            raise HTTPException(
                status_code=409,
                detail=f"版本 {payload.version} 已在所选平台排队或发布，无需重复提交",
            )
        group_no = f"RG-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
        timestamp = now_iso()
        release_nos = []
        with connection:
            for platform in targets:
                release_no = f"{group_no}-{'M' if platform == 'macos' else 'W'}"
                connection.execute(
                    """INSERT INTO release_jobs
                       (release_no, job_no, version, platform, group_no, notes, model_output,
                        status, progress, progress_note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, '等待 release_worker 领取', ?)""",
                    (release_no, normalized, payload.version, platform, group_no,
                     compact(payload.notes, 1000) or None, job["model_output"], timestamp),
                )
                release_nos.append({"release_no": release_no, "platform": platform})
            windows_task = next((item for item in release_nos if item["platform"] == "windows"), None)
            if windows_task is not None:
                # 自动触发 GitHub Actions 构建 Windows 安装包，后台点一次即可双平台发版
                dispatched, dispatch_note = trigger_windows_build(payload.version)
                connection.execute(
                    "UPDATE release_jobs SET progress_note = ? WHERE release_no = ?",
                    (dispatch_note, windows_task["release_no"]),
                )
    finally:
        connection.close()
    return {
        "group_no": group_no,
        "version": payload.version,
        "release_no": release_nos[0]["release_no"],
        "release_nos": release_nos,
        "status": "pending",
    }


@app.get("/api/v1/training/releases/next")
def next_release_job(
    platform: str = "macos",
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    if platform not in RELEASE_PLATFORMS:
        raise HTTPException(status_code=400, detail="invalid platform")
    connection = connect_db()
    try:
        reclaim_stale_jobs(connection)
        timestamp = now_iso()
        with connection:
            job = connection.execute(
                """UPDATE release_jobs
                   SET status = 'running', started_at = ?, progress = 1,
                       progress_note = '已领取，准备下载候选模型'
                   WHERE id = (SELECT id FROM release_jobs
                               WHERE status = 'pending' AND platform = ? ORDER BY id ASC LIMIT 1)
                   RETURNING *""",
                (timestamp, platform),
            ).fetchone()
        if job is None:
            return {"job": None}
    finally:
        connection.close()
    return {"job": dict(job)}


@app.post("/api/v1/training/releases/{release_no}/progress")
def report_release_progress(
    release_no: str,
    payload: TrainingJobProgressRequest,
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    """release_worker 上报打包/上传进度，供后台步骤条展示百分比。"""
    normalized = compact(release_no, 40)
    if not normalized:
        raise HTTPException(status_code=400, detail="invalid release number")
    connection = connect_db()
    try:
        with connection:
            updated = connection.execute(
                """UPDATE release_jobs SET progress = ?, progress_note = ?
                   WHERE release_no = ? AND status = 'running'""",
                (payload.progress, compact(payload.note, 200) or None, normalized),
            ).rowcount
    finally:
        connection.close()
    if updated == 0:
        raise HTTPException(status_code=409, detail="发版任务不在进行中，无法更新进度")
    return {"accepted": True, "release_no": normalized, "progress": payload.progress}


@app.post("/api/v1/training/releases/{release_no}/publish")
async def publish_release(
    release_no: str,
    file: UploadFile = File(...),
    version: str = Form(...),
    platform: str = Form(default=""),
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
    if suffix not in {".dmg", ".zip", ".pkg", ".exe", ".msi"}:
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
        job_platform = str(job["platform"] or "macos")
        if platform and platform != job_platform:
            raise HTTPException(status_code=400, detail="platform does not match release job")
        platform = job_platform
        latest = current_manifest_version(platform)
        if latest and version_tuple(version) <= version_tuple(latest):
            raise HTTPException(status_code=400, detail=f"版本号必须高于线上当前版本 {latest}")
        package_key = (f"BidRedact-Setup-{version}{suffix}" if suffix in {".exe", ".msi"}
                       else f"BidRedact-{version}{suffix}")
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
        manifest = load_manifest()
        platforms = manifest.get("platforms") if isinstance(manifest.get("platforms"), dict) else {}
        published_at = datetime.now(timezone.utc).date().isoformat()
        entry = {
            "version": version,
            "download_key": package_key,
            "notes": compact(notes, 1000) or "识别模型更新",
            "published_at": published_at,
            "sha256": actual_digest,
            "size": written,
        }
        platforms[platform] = entry
        manifest["platforms"] = platforms
        newest = max(platforms.values(), key=lambda item: version_tuple(str(item.get("version") or "")))
        # 顶层字段保持 macOS 语义，供旧版客户端使用；只有 Windows 发布时不覆盖
        macos_entry = platforms.get("macos")
        if isinstance(macos_entry, dict):
            manifest["version"] = macos_entry.get("version")
            manifest["notes"] = macos_entry.get("notes")
            manifest["published_at"] = macos_entry.get("published_at")
            manifest["download_key"] = macos_entry.get("download_key")
            manifest["sha256"] = macos_entry.get("sha256")
            manifest["size"] = macos_entry.get("size")
        elif not manifest.get("version"):
            manifest["version"] = newest.get("version")
            manifest["notes"] = newest.get("notes")
            manifest["published_at"] = newest.get("published_at")
        temp_manifest = manifest_path.with_suffix(".json.tmp")
        temp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp_manifest, manifest_path)
        with connection:
            connection.execute(
                """UPDATE release_jobs
                   SET status = 'completed', package_key = ?, sha256 = ?, size = ?, finished_at = ?,
                       progress = 100, progress_note = '发版完成'
                   WHERE release_no = ?""",
                (package_key, actual_digest, written, now_iso(), normalized),
            )
            # 同一批次两个平台都发完才清理训练产物，避免另一平台下载不到候选模型
            group_no = str(job["group_no"] or "")
            remaining = 0
            if group_no:
                remaining = connection.execute(
                    """SELECT COUNT(*) AS c FROM release_jobs
                       WHERE group_no = ? AND status IN ('pending', 'running')""",
                    (group_no,),
                ).fetchone()["c"]
            if remaining == 0:
                training = connection.execute(
                    "SELECT artifact_key FROM training_jobs WHERE job_no = ?", (job["job_no"],)
                ).fetchone()
                if training and training["artifact_key"]:
                    artifact_path = (RELEASE_DIR / "artifacts" / training["artifact_key"]).resolve()
                    if (RELEASE_DIR / "artifacts").resolve() in artifact_path.parents:
                        artifact_path.unlink(missing_ok=True)
                    connection.execute(
                        "UPDATE training_jobs SET artifact_key = NULL, progress_note = '训练完成（产物已随发版清理）' WHERE job_no = ?",
                        (job["job_no"],),
                    )
    finally:
        connection.close()
    return {"accepted": True, "release_no": normalized, "version": version,
            "platform": platform, "package_key": package_key}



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


@app.post("/api/v1/admin/training/jobs/{job_no}/preview")
def create_preview_task(job_no: str, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    """创建候选模型浏览器预览任务，由本机 preview_worker 领取起预览服务。"""
    normalized = compact(job_no, 40)
    connection = connect_db()
    try:
        job = connection.execute(
            "SELECT job_no, status, artifact_key FROM training_jobs WHERE job_no = ?", (normalized,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="training job not found")
        if job["status"] != "completed":
            raise HTTPException(status_code=400, detail="训练尚未完成，无法预览")
        if not job["artifact_key"]:
            raise HTTPException(status_code=400, detail="候选模型产物已清理，无法预览")
        task_no = f"PX-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randrange(1000000):06d}"
        with connection:
            connection.execute(
                """INSERT INTO preview_tasks (task_no, job_no, status, created_at)
                   VALUES (?, ?, 'pending', ?)""",
                (task_no, normalized, now_iso()),
            )
    finally:
        connection.close()
    return {"task_no": task_no, "job_no": normalized, "status": "pending"}


@app.get("/api/v1/training/previews/next")
def next_preview_task(_: None = Depends(require_training_worker)) -> dict[str, Any]:
    connection = connect_db()
    try:
        with connection:
            task = connection.execute(
                """UPDATE preview_tasks
                   SET status = 'running', started_at = ?
                   WHERE id = (SELECT id FROM preview_tasks WHERE status = 'pending' ORDER BY id ASC LIMIT 1)
                   RETURNING *""",
                (now_iso(),),
            ).fetchone()
        if task is None:
            return {"task": None}
    finally:
        connection.close()
    return {"task": dict(task)}


@app.post("/api/v1/training/previews/{task_no}/status")
def report_preview_status(
    task_no: str,
    payload: PreviewStatusRequest,
    _: None = Depends(require_training_worker),
) -> dict[str, Any]:
    """预览服务就绪/失败上报；就绪时把预览时间写回训练任务，供后台展示最近验证。"""
    normalized = compact(task_no, 40)
    connection = connect_db()
    try:
        task = connection.execute(
            "SELECT * FROM preview_tasks WHERE task_no = ?", (normalized,)
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="preview task not found")
        finished = now_iso() if payload.status in ("completed", "failed") else None
        with connection:
            connection.execute(
                """UPDATE preview_tasks SET status = ?, port = ?, note = ?, finished_at = COALESCE(?, finished_at)
                   WHERE task_no = ?""",
                (payload.status, payload.port, compact(payload.note, 1000) or None, finished, normalized),
            )
            if payload.status in ("running", "completed"):
                address = f"http://127.0.0.1:{payload.port}" if payload.port else ""
                connection.execute(
                    "UPDATE training_jobs SET preview_at = ?, preview_note = ? WHERE job_no = ?",
                    (now_iso(), f"候选模型预览就绪 {address}".strip(), task["job_no"]),
                )
    finally:
        connection.close()
    return {"accepted": True, "task_no": normalized, "status": payload.status}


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
        counts = {}
        for table in ADMIN_TABLES:
            if table == "training_samples":
                counts[table] = connection.execute(
                    'SELECT COUNT(*) FROM "training_samples" WHERE deleted_at IS NULL'
                ).fetchone()[0]
            else:
                counts[table] = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    finally:
        connection.close()
    return {"tables": counts}


def admin_time_bound(value: str, label: str) -> datetime | None:
    text = compact(value, 50)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{label}格式不正确") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@app.get("/api/v1/admin/db/rows/{table}")
def admin_db_rows(
    table: str,
    limit: int = 100,
    offset: int = 0,
    search: str = "",
    filters: str = "",
    created_from: str = "",
    created_to: str = "",
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    if table not in ADMIN_TABLES:
        raise HTTPException(status_code=404, detail="table not found")
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    start_time = admin_time_bound(created_from, "开始时间")
    end_time = admin_time_bound(created_to, "结束时间")
    if (start_time or end_time) and table not in ADMIN_MANAGED_TABLES:
        raise HTTPException(status_code=400, detail="该数据表不支持创建时间筛选")
    if start_time and end_time and start_time > end_time:
        raise HTTPException(status_code=400, detail="开始时间不能晚于结束时间")
    connection = connect_db()
    try:
        columns = [row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()]
        clauses: list[str] = []
        params: list[Any] = []
        if table == "orders":
            # 后台订单列表不展示未支付订单
            clauses.append("status != 'pending'")
        if table == "training_samples":
            # 软删除的样本不展示
            clauses.append("deleted_at IS NULL")
        if start_time:
            clauses.append('julianday("created_at") >= julianday(?)')
            params.append(start_time.isoformat())
        if end_time:
            clauses.append('julianday("created_at") < julianday(?)')
            params.append(end_time.isoformat())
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
        activation_subscriptions: dict[str, sqlite3.Row] = {}
        legacy_licensed: set[str] = set()
        event_emails: dict[str, str] = {}
        job_releases: dict[str, list[dict[str, Any]]] = {}
        if table == "training_jobs" and rows:
            # 训练任务与发版任务的关联：按平台聚合，判断每个平台是否已发布
            job_nos = [str(row["job_no"]) for row in rows]
            placeholders = ",".join("?" * len(job_nos))
            for release_row in connection.execute(
                f"""SELECT job_no, release_no, platform, version, status FROM release_jobs
                    WHERE job_no IN ({placeholders}) ORDER BY id DESC""",
                job_nos,
            ):
                record = dict(release_row)
                record["platform"] = record.get("platform") or "macos"
                job_releases.setdefault(str(release_row["job_no"]), []).append(record)
        if table == "order_events" and rows:
            order_ids = [str(row["order_id"]) for row in rows]
            placeholders = ",".join("?" * len(order_ids))
            for order_row in connection.execute(
                f"SELECT id, email FROM orders WHERE id IN ({placeholders})", order_ids
            ):
                event_emails[str(order_row["id"])] = str(order_row["email"])
        if table == "activations" and rows:
            # 激活记录的授权时长与到期时间来自同订单的订阅记录
            order_nos = sorted({str(row["order_no"]) for row in rows})
            placeholders = ",".join("?" * len(order_nos))
            for subscription in connection.execute(
                f"""SELECT order_no, duration_days, bonus_days, expires_at FROM subscriptions
                    WHERE order_no IN ({placeholders})""",
                order_nos,
            ):
                activation_subscriptions[str(subscription["order_no"])] = subscription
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
    if table == "activations":
        columns.extend(["duration_days", "expires_at", "remaining_days"])
    for row in rows:
        item = dict(row)
        if table in ("orders", "subscriptions"):
            item["plan"] = plan_label(str(row["plan"]))
        if table == "order_events":
            item["邮箱"] = event_emails.get(str(row["order_id"]), "")
        if table == "activations":
            subscription = activation_subscriptions.get(str(row["order_no"]))
            if subscription is None:
                # 买断老订单没有订阅记录，授权视为永久
                item["duration_days"] = "永久"
                item["expires_at"] = "永久"
                item["remaining_days"] = "永久"
            else:
                days = int(subscription["duration_days"] or 0)
                bonus = int(subscription["bonus_days"] or 0)
                item["duration_days"] = f"{days + bonus} 天" + (f"（含赠送 {bonus} 天）" if bonus > 0 else "")
                item["expires_at"] = subscription["expires_at"]
                left = trial_days_left(subscription["expires_at"])
                item["remaining_days"] = f"{left} 天" if left > 0 else "已过期"
        if table == "training_jobs":
            releases = job_releases.get(str(row["job_no"]), [])
            latest = next((item for item in releases if item["status"] != "failed"), None)
            item["release_no"] = latest["release_no"] if latest else ""
            item["release_status"] = latest["status"] if latest else ""
            item["release_version"] = latest["version"] if latest else ""
            item["release_platforms"] = json.dumps(releases, ensure_ascii=False)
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


def delete_orders_by_ids(connection: sqlite3.Connection, order_ids: list[str]) -> None:
    if not order_ids:
        return
    placeholders = ",".join("?" * len(order_ids))
    orders = connection.execute(
        f"SELECT id, order_no FROM orders WHERE id IN ({placeholders})", order_ids
    ).fetchall()
    order_nos = [str(row["order_no"]) for row in orders]
    if order_nos:
        code_placeholders = ",".join("?" * len(order_nos))
        for table in ("refund_requests", "invoices", "activations", "activation_codes", "subscriptions"):
            connection.execute(f"DELETE FROM {table} WHERE order_no IN ({code_placeholders})", order_nos)
    if orders:
        id_placeholders = ",".join("?" * len(order_ids))
        connection.execute(f"DELETE FROM order_events WHERE order_id IN ({id_placeholders})", order_ids)
        connection.execute(f"DELETE FROM orders WHERE id IN ({id_placeholders})", order_ids)


def delete_managed_records(connection: sqlite3.Connection, table: str, ids: list[str]) -> list[sqlite3.Row]:
    placeholders = ",".join("?" * len(ids))
    rows = connection.execute(f'SELECT * FROM "{table}" WHERE id IN ({placeholders})', ids).fetchall()
    if not rows:
        return []
    found_ids = [str(row["id"]) for row in rows]
    found_placeholders = ",".join("?" * len(found_ids))
    if table == "orders":
        delete_orders_by_ids(connection, found_ids)
        return rows
    if table == "subscriptions":
        delete_orders_by_ids(connection, [str(row["order_id"]) for row in rows])
        return rows
    if table == "activation_codes":
        codes = [str(row["code"]) for row in rows]
        order_nos = sorted({str(row["order_no"]) for row in rows})
        code_placeholders = ",".join("?" * len(codes))
        for related in ("activations", "refund_requests", "invoices"):
            connection.execute(f"DELETE FROM {related} WHERE activation_code IN ({code_placeholders})", codes)
        connection.execute(f"DELETE FROM activation_codes WHERE id IN ({found_placeholders})", found_ids)
        for order_no in order_nos:
            connection.execute(
                f"""UPDATE orders SET activation_code = (
                        SELECT code FROM activation_codes WHERE order_no = ? ORDER BY slot LIMIT 1
                    ) WHERE order_no = ? AND activation_code IN ({code_placeholders})""",
                [order_no, order_no, *codes],
            )
        return rows
    if table == "users":
        emails = [str(row["email"]) for row in rows]
        email_placeholders = ",".join("?" * len(emails))
        # 删除该用户名下全部订单：订阅、激活码、设备绑定、退款/发票/订单事件一并级联，联网心跳后付费授权失效
        order_rows = connection.execute(
            f"SELECT id FROM orders WHERE user_id IN ({found_placeholders}) OR email IN ({email_placeholders})",
            [*found_ids, *emails],
        ).fetchall()
        if order_rows:
            delete_orders_by_ids(connection, [str(row["id"]) for row in order_rows])
        connection.execute(
            f"DELETE FROM trial_requests WHERE user_id IN ({found_placeholders}) OR email IN ({email_placeholders})",
            [*found_ids, *emails],
        )
        connection.execute(
            f"DELETE FROM auth_codes WHERE email IN ({email_placeholders})", emails,
        )
        connection.execute(
            f"DELETE FROM user_feedback WHERE user_id IN ({found_placeholders}) OR email IN ({email_placeholders})",
            [*found_ids, *emails],
        )
        connection.execute(f'DELETE FROM users WHERE id IN ({found_placeholders})', found_ids)
        return rows
    connection.execute(f'DELETE FROM "{table}" WHERE id IN ({found_placeholders})', found_ids)
    return rows


def _preview_row_identifier(table: str, row: sqlite3.Row) -> str:
    """删除预览里用来标识一条记录的可读字段，与实际删除的级联表一一对应。"""
    if table == "orders":
        return str(row["order_no"])
    if table == "subscriptions":
        return str(row["order_no"])
    if table == "activation_codes":
        return str(row["code"])
    if table == "activations":
        return str(row["machine_id"])
    if table == "refund_requests":
        return str(row["refund_no"])
    if table == "invoices":
        return str(row["invoice_no"])
    if table == "order_events":
        return f"{row['id']} · {row['event']}"
    if table == "auth_codes":
        return str(row["email"])
    if table == "trial_requests":
        return str(row["email"] or row["code"] or row["id"])
    if table == "users":
        return str(row["email"])
    if table == "user_feedback":
        return str(row["feedback_no"])
    return str(row["id"])


def _preview_query(
    connection: sqlite3.Connection,
    table: str,
    where_sql: str,
    params: list[Any],
    item_limit: int = 5,
) -> dict[str, Any] | None:
    rows = connection.execute(f'SELECT * FROM "{table}" WHERE {where_sql}', params).fetchall()
    if not rows:
        return None
    return {
        "table": table,
        "label": ADMIN_TABLES.get(table, table),
        "count": len(rows),
        "items": [_preview_row_identifier(table, row) for row in rows[:item_limit]],
    }


def preview_managed_delete(connection: sqlite3.Connection, table: str, ids: list[str]) -> dict[str, Any]:
    """删除前预览：精确镜像 delete_managed_records 的级联范围，返回各关联表数量与示例标识。"""
    placeholders = ",".join("?" * len(ids))
    rows = connection.execute(f'SELECT * FROM "{table}" WHERE id IN ({placeholders})', ids).fetchall()
    found_ids = [str(row["id"]) for row in rows]
    result: dict[str, Any] = {
        "table": table,
        "label": ADMIN_TABLES.get(table, table),
        "requested": len(ids),
        "target_count": len(rows),
        "target_items": [_preview_row_identifier(table, row) for row in rows[:8]],
        "cascade": [],
    }
    if not rows:
        return result
    cascade: list[dict[str, Any]] = []

    def append(entry: dict[str, Any] | None) -> None:
        if entry is not None:
            cascade.append(entry)

    if table in ("orders", "subscriptions"):
        order_ids = found_ids if table == "orders" else [str(row["order_id"]) for row in rows]
        if order_ids:
            order_rows = connection.execute(
                f"SELECT id, order_no FROM orders WHERE id IN ({','.join('?' * len(order_ids))})", order_ids
            ).fetchall()
        else:
            order_rows = []
        order_nos = [str(r["order_no"]) for r in order_rows]
        if order_nos:
            ph = ",".join("?" * len(order_nos))
            for related in ("subscriptions", "activation_codes", "activations", "refund_requests", "invoices"):
                append(_preview_query(connection, related, f"order_no IN ({ph})", order_nos))
        if order_ids:
            ph = ",".join("?" * len(order_ids))
            append(_preview_query(connection, "order_events", f"order_id IN ({ph})", order_ids))
    elif table == "activation_codes":
        codes = [str(row["code"]) for row in rows]
        ph = ",".join("?" * len(codes))
        for related in ("activations", "refund_requests", "invoices"):
            append(_preview_query(connection, related, f"activation_code IN ({ph})", codes))
    elif table == "users":
        emails = [str(row["email"]) for row in rows]
        id_ph = ",".join("?" * len(found_ids))
        email_ph = ",".join("?" * len(emails))
        order_rows = connection.execute(
            f"SELECT id, order_no FROM orders WHERE user_id IN ({id_ph}) OR email IN ({email_ph})",
            [*found_ids, *emails],
        ).fetchall()
        order_ids = [str(r["id"]) for r in order_rows]
        order_nos = [str(r["order_no"]) for r in order_rows]
        if order_rows:
            cascade.append({
                "table": "orders",
                "label": ADMIN_TABLES["orders"],
                "count": len(order_rows),
                "items": [str(r["order_no"]) for r in order_rows[:5]],
            })
            if order_nos:
                ph = ",".join("?" * len(order_nos))
                for related in ("subscriptions", "activation_codes", "activations", "refund_requests", "invoices"):
                    append(_preview_query(connection, related, f"order_no IN ({ph})", order_nos))
            if order_ids:
                ph = ",".join("?" * len(order_ids))
                append(_preview_query(connection, "order_events", f"order_id IN ({ph})", order_ids))
        append(_preview_query(
            connection, "trial_requests", f"user_id IN ({id_ph}) OR email IN ({email_ph})", [*found_ids, *emails],
        ))
        append(_preview_query(connection, "auth_codes", f"email IN ({email_ph})", emails))
        append(_preview_query(
            connection, "user_feedback", f"user_id IN ({id_ph}) OR email IN ({email_ph})", [*found_ids, *emails],
        ))
    result["cascade"] = cascade
    return result


class AdminRecordDeleteRequest(BaseModel):
    table: str
    ids: list[str] = Field(min_length=1, max_length=200)


@app.post("/api/v1/admin/db/delete")
def admin_delete_records(
    payload: AdminRecordDeleteRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    table = compact(payload.table, 50)
    if table == "trial_requests":
        raise HTTPException(status_code=400, detail="试用激活码不支持单独删除，删除用户时会一并清理")
    if table not in ADMIN_DELETABLE_TABLES:
        raise HTTPException(status_code=400, detail="该数据表不支持删除")
    ids = list(dict.fromkeys(value for item in payload.ids if (value := compact(item, 100))))
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要删除的记录")
    connection = connect_db()
    try:
        with connection:
            deleted_rows = delete_managed_records(connection, table, ids)
        found_ids = {str(row["id"]) for row in deleted_rows}
        return {
            "ok": True,
            "table": table,
            "deleted": len(deleted_rows),
            "missing": [item for item in ids if item not in found_ids],
        }
    finally:
        connection.close()


class AdminRecordDeletePreviewRequest(BaseModel):
    table: str
    ids: list[str] = Field(min_length=1, max_length=200)


@app.post("/api/v1/admin/db/delete/preview")
def admin_delete_preview(
    payload: AdminRecordDeletePreviewRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    table = compact(payload.table, 50)
    if table == "trial_requests":
        raise HTTPException(status_code=400, detail="试用激活码不支持单独删除，删除用户时会一并清理")
    if table not in ADMIN_DELETABLE_TABLES:
        raise HTTPException(status_code=400, detail="该数据表不支持删除")
    ids = list(dict.fromkeys(value for item in payload.ids if (value := compact(item, 100))))
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要预览的记录")
    connection = connect_db()
    try:
        return preview_managed_delete(connection, table, ids)
    finally:
        connection.close()


def _public_site_plan(row: sqlite3.Row) -> dict[str, Any]:
    devices = int(row["devices"])
    return {
        "key": row["plan_key"],
        "label": row["label"],
        "device": "dual" if devices > 1 else "single",
        "devices": devices,
        "days": int(row["days"]),
        "original_cents": int(row["original_cents"]),
        "price_cents": int(row["price_cents"]),
        "sort_order": int(row["sort_order"]),
    }


def _banner_public(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": row["title"] or "",
        "url": f"/api/v1/site/banners/{int(row['id'])}/image?v={str(row['filename'])[:12]}",
        "sort_order": int(row["sort_order"]),
        "active": bool(row["active"]),
        "created_at": row["created_at"],
    }


@app.get("/api/v1/site/config")
def site_config() -> JSONResponse:
    """官网运行时的价格与首页 Banner 配置（公开只读）。"""
    connection = connect_db()
    try:
        plan_rows = connection.execute(
            "SELECT * FROM site_plans ORDER BY sort_order, plan_key"
        ).fetchall()
        banner_rows = connection.execute(
            "SELECT * FROM site_banners WHERE active = 1 ORDER BY sort_order, id"
        ).fetchall()
    finally:
        connection.close()
    plans = [_public_site_plan(row) for row in plan_rows if row["plan_key"] in SELLABLE_PLAN_KEYS]
    banners = [_banner_public(row) for row in banner_rows]
    return JSONResponse(
        {"plans": plans, "banners": banners},
        headers={"Cache-Control": "public, max-age=60"},
    )


@app.get("/api/v1/site/banners/{banner_id}/image")
def site_banner_image(banner_id: int) -> FileResponse:
    connection = connect_db()
    try:
        row = connection.execute(
            "SELECT filename FROM site_banners WHERE id = ?", (banner_id,)
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise HTTPException(status_code=404, detail="banner not found")
    path = (SITE_MEDIA_DIR / str(row["filename"])).resolve()
    if SITE_MEDIA_DIR not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="banner not found")
    media_type = SITE_BANNER_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/v1/announcements")
def public_announcements() -> JSONResponse:
    """客户端启动时拉取的公告，只返回启用中的最新 5 条。"""
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT id, title, body, level, created_at FROM announcements "
            "WHERE active = 1 ORDER BY id DESC LIMIT 5"
        ).fetchall()
    finally:
        connection.close()
    return JSONResponse(
        {"announcements": [dict(row) for row in rows]},
        headers={"Cache-Control": "public, max-age=60"},
    )


@app.get("/api/v1/admin/site/plans")
def admin_site_plans(_: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT * FROM site_plans ORDER BY sort_order, plan_key"
        ).fetchall()
    finally:
        connection.close()
    return {"plans": [_public_site_plan(row) for row in rows if row["plan_key"] in SELLABLE_PLAN_KEYS]}


@app.post("/api/v1/admin/site/plans")
def update_site_plans(
    payload: SitePlansUpdateRequest, _: None = Depends(require_admin_token)
) -> dict[str, Any]:
    if not payload.plans:
        raise HTTPException(status_code=400, detail="没有需要保存的套餐")
    for item in payload.plans:
        if item.key not in SELLABLE_PLAN_KEYS:
            raise HTTPException(status_code=400, detail=f"无效的套餐：{item.key}")
        if item.price_cents > item.original_cents:
            raise HTTPException(status_code=400, detail="折扣价不能高于原价")
    timestamp = now_iso()
    connection = connect_db()
    try:
        with connection:
            for item in payload.plans:
                connection.execute(
                    "UPDATE site_plans SET original_cents = ?, price_cents = ?, updated_at = ? WHERE plan_key = ?",
                    (item.original_cents, item.price_cents, timestamp, item.key),
                )
    finally:
        connection.close()
    return {"ok": True, "updated": len(payload.plans)}


@app.get("/api/v1/admin/site/banners")
def admin_site_banners(_: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT * FROM site_banners ORDER BY sort_order, id"
        ).fetchall()
    finally:
        connection.close()
    return {"banners": [_banner_public(row) for row in rows], "limit": MAX_SITE_BANNERS}


@app.post("/api/v1/admin/site/banners")
async def upload_site_banner(
    file: UploadFile = File(...),
    title: str = Form(default=""),
    sort_order: int = Form(default=0),
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    data = await file.read(SITE_BANNER_MAX_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="图片文件为空")
    if len(data) > SITE_BANNER_MAX_BYTES:
        raise HTTPException(status_code=400, detail="单张 Banner 不能超过 4MB")
    suffix = _detect_image_suffix(data[:16])
    if suffix is None:
        raise HTTPException(status_code=400, detail="仅支持 JPG / PNG / WebP 图片")
    connection = connect_db()
    try:
        total = connection.execute("SELECT COUNT(*) FROM site_banners").fetchone()[0]
        if total >= MAX_SITE_BANNERS:
            raise HTTPException(status_code=400, detail=f"最多只能上传 {MAX_SITE_BANNERS} 张 Banner")
        next_sort = connection.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 1 FROM site_banners"
        ).fetchone()[0]
        filename = f"{uuid.uuid4().hex}{suffix}"
        target = SITE_MEDIA_DIR / filename
        target.write_bytes(data)
        try:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO site_banners (title, filename, sort_order, active, created_at) "
                    "VALUES (?, ?, ?, 1, ?)",
                    (compact(title, 120), filename, sort_order if sort_order > 0 else next_sort, now_iso()),
                )
        except Exception:
            target.unlink(missing_ok=True)
            raise
        row = connection.execute(
            "SELECT * FROM site_banners WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    finally:
        connection.close()
    return {"banner": _banner_public(row)}


@app.post("/api/v1/admin/site/banners/{banner_id}")
def update_site_banner(
    banner_id: int, payload: SiteBannerUpdateRequest, _: None = Depends(require_admin_token)
) -> dict[str, Any]:
    connection = connect_db()
    try:
        with connection:
            cursor = connection.execute(
                "UPDATE site_banners SET title = ?, sort_order = ?, active = ? WHERE id = ?",
                (compact(payload.title, 120), payload.sort_order, 1 if payload.active else 0, banner_id),
            )
    finally:
        connection.close()
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Banner 不存在")
    return {"ok": True}


@app.delete("/api/v1/admin/site/banners/{banner_id}")
def delete_site_banner(banner_id: int, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        row = connection.execute(
            "SELECT filename FROM site_banners WHERE id = ?", (banner_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Banner 不存在")
        with connection:
            connection.execute("DELETE FROM site_banners WHERE id = ?", (banner_id,))
    finally:
        connection.close()
    path = (SITE_MEDIA_DIR / str(row["filename"])).resolve()
    if SITE_MEDIA_DIR in path.parents:
        path.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/v1/admin/announcements")
def admin_announcements(_: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        rows = connection.execute(
            "SELECT * FROM announcements ORDER BY id DESC LIMIT 100"
        ).fetchall()
    finally:
        connection.close()
    return {"announcements": [dict(row) for row in rows]}


@app.post("/api/v1/admin/announcements")
def create_announcement(
    payload: AnnouncementRequest, _: None = Depends(require_admin_token)
) -> dict[str, Any]:
    title = compact(payload.title, 120)
    if not title:
        raise HTTPException(status_code=400, detail="公告标题不能为空")
    timestamp = now_iso()
    connection = connect_db()
    try:
        with connection:
            cursor = connection.execute(
                "INSERT INTO announcements (title, body, level, active, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (title, normalize_announcement_body(payload.body), payload.level, 1 if payload.active else 0, timestamp, timestamp),
            )
        row = connection.execute(
            "SELECT * FROM announcements WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    finally:
        connection.close()
    return {"announcement": dict(row)}


@app.post("/api/v1/admin/announcements/{announcement_id}")
def update_announcement(
    announcement_id: int, payload: AnnouncementRequest, _: None = Depends(require_admin_token)
) -> dict[str, Any]:
    title = compact(payload.title, 120)
    if not title:
        raise HTTPException(status_code=400, detail="公告标题不能为空")
    connection = connect_db()
    try:
        with connection:
            cursor = connection.execute(
                "UPDATE announcements SET title = ?, body = ?, level = ?, active = ?, updated_at = ? WHERE id = ?",
                (title, normalize_announcement_body(payload.body), payload.level, 1 if payload.active else 0, now_iso(), announcement_id),
            )
    finally:
        connection.close()
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="公告不存在")
    return {"ok": True}


@app.delete("/api/v1/admin/announcements/{announcement_id}")
def delete_announcement(announcement_id: int, _: None = Depends(require_admin_token)) -> dict[str, Any]:
    connection = connect_db()
    try:
        with connection:
            cursor = connection.execute("DELETE FROM announcements WHERE id = ?", (announcement_id,))
    finally:
        connection.close()
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="公告不存在")
    return {"ok": True}


@app.get("/manifest.json")
def manifest(request: Request) -> JSONResponse:
    data = load_manifest()
    if not data:
        raise HTTPException(status_code=404, detail="manifest not found")
    base_url = str(request.base_url).rstrip("/")
    pattern = r"\.(zip|dmg|pkg|exe|msi|json)$"

    def attach(entry: dict[str, Any]) -> None:
        key = re.sub(r"[^0-9a-zA-Z._-]", "", compact(entry.get("download_key"), 200))
        if key and re.search(pattern, key, re.I):
            url = f"{base_url}/download/{key}"
            entry["download_url"] = url
            entry["url"] = url

    platforms = data.get("platforms") if isinstance(data.get("platforms"), dict) else {}
    for entry in platforms.values():
        if isinstance(entry, dict):
            attach(entry)
    attach(data)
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
        detail = "验证码没能发出去，请稍后重试，或换一个邮箱"
        if "has not been verified" in str(exc):
            detail = "邮件服务正在维护，暂时发不出验证码，请稍后再试"
        elif "Invalid `to` field" in str(exc) or "testing email address" in str(exc) or "own email address" in str(exc):
            detail = "这个邮箱收不到信，请检查有没有写错，或换一个常用的邮箱"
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
    if payload.plan not in SELLABLE_PLAN_KEYS:
        raise HTTPException(status_code=400, detail="无效的产品版本")
    if payload.agree is not True:
        raise HTTPException(status_code=400, detail="请阅读并同意用户协议与隐私政策")
    plan = plan_meta(payload.plan)
    amount_cents = int(plan.get("amount_cents", 0))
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
            (email, payload.plan, amount_cents,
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
                 amount_cents, compact(payload.note, 500) or None, timestamp, timestamp,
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


def public_device_transfer(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "transfer_no": row["transfer_no"],
        "order_no": row["order_no"],
        "activation_code": row["activation_code"],
        "email": row["email"],
        "reason": row["reason"],
        "status": row["status"],
        "admin_note": row["admin_note"],
        "handled_at": row["handled_at"],
        "created_at": row["created_at"],
    }


@app.post("/api/v1/device-transfers")
def request_device_transfer(payload: DeviceTransferRequest, authorization: str = Header(default="")) -> dict[str, Any]:
    """换机申请：审核通过后解绑旧设备，用户可在新设备用同一激活码继续使用剩余天数"""
    session = read_session(authorization)
    email = normalize_email(session["email"] if session else payload.email)
    order_no = compact(payload.order_no, 40).upper()
    code = compact(payload.activation_code, 80).upper()
    if not is_valid_email(email) or not order_no or not code:
        raise HTTPException(status_code=400, detail="请填写订单号、下单邮箱与激活码")
    connection = connect_db()
    try:
        order = connection.execute(
            "SELECT * FROM orders WHERE order_no = ? AND email = ?", (order_no, email)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到匹配订单")
        if order["status"] != "paid":
            raise HTTPException(status_code=400, detail="仅已支付订单可申请换机")
        codes = {item["code"]: item for item in order_activation_codes(connection, order)}
        item = codes.get(code)
        if item is None:
            raise HTTPException(status_code=404, detail="该订单下未找到此激活码")
        if item["refunded"]:
            raise HTTPException(status_code=400, detail="该激活码已退款作废，无法换机")
        pending_refund = connection.execute(
            "SELECT 1 FROM refund_requests WHERE order_no = ? AND status = 'pending' "
            "AND (activation_code = ? OR activation_code IS NULL)",
            (order_no, code),
        ).fetchone()
        if pending_refund:
            raise HTTPException(status_code=400, detail="该激活码正在退款审核中，无法申请换机")
        if int(item["activated_devices"]) <= 0:
            raise HTTPException(status_code=400, detail="该激活码尚未在任何设备激活，直接在新设备激活即可，无需换机")
        existing = connection.execute(
            "SELECT * FROM device_transfer_requests WHERE order_no = ? AND activation_code = ? "
            "AND status = 'pending' ORDER BY created_at DESC LIMIT 1",
            (order_no, code),
        ).fetchone()
        if existing is not None:
            return {"ok": True, "already_pending": True, "transfer": public_device_transfer(existing)}
        machines = [
            row["machine_id"]
            for row in connection.execute(
                "SELECT machine_id FROM activations WHERE order_no = ? AND activation_code = ?",
                (order_no, code),
            ).fetchall()
        ]
        timestamp = now_iso()
        transfer_no = f"DT-{datetime.now(timezone.utc).date().strftime('%Y%m%d')}-{random.randrange(100000):06d}"
        with connection:
            connection.execute(
                """INSERT INTO device_transfer_requests
                   (id, transfer_no, order_no, activation_code, email, old_machines, reason, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (str(uuid.uuid4()), transfer_no, order_no, code, email,
                 json.dumps(machines, ensure_ascii=False), compact(payload.reason, 300) or None,
                 timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'device_transfer_requested', ?, ?)",
                (str(uuid.uuid4()), order["id"], transfer_no, timestamp),
            )
        row = connection.execute(
            "SELECT * FROM device_transfer_requests WHERE transfer_no = ?", (transfer_no,)
        ).fetchone()
    finally:
        connection.close()
    return {"ok": True, "transfer": public_device_transfer(row)}


@app.get("/api/v1/device-transfers")
def list_device_transfers(
    order_no: str = "", email: str = "", authorization: str = Header(default="")
) -> dict[str, Any]:
    """查询某个订单下的换机申请；游客需提供下单邮箱"""
    session = read_session(authorization)
    target_email = normalize_email(session["email"] if session else email)
    target_order = compact(order_no, 40).upper()
    if not target_order:
        raise HTTPException(status_code=400, detail="请提供订单号")
    if not is_valid_email(target_email):
        raise HTTPException(status_code=400, detail="请提供下单邮箱")
    connection = connect_db()
    try:
        order = connection.execute(
            "SELECT id FROM orders WHERE order_no = ? AND email = ?", (target_order, target_email)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="未找到匹配订单")
        rows = connection.execute(
            "SELECT * FROM device_transfer_requests WHERE order_no = ? ORDER BY created_at DESC LIMIT 20",
            (target_order,),
        ).fetchall()
    finally:
        connection.close()
    return {"transfers": [public_device_transfer(row) for row in rows]}


@app.post("/api/v1/admin/device-transfers/{transfer_no}")
async def decide_device_transfer(
    transfer_no: str,
    payload: DeviceTransferDecision,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    """审核换机申请：通过后解绑旧设备并拉黑，旧设备心跳立即失效"""
    target = compact(transfer_no, 40).upper()
    connection = connect_db()
    try:
        request_row = connection.execute(
            "SELECT * FROM device_transfer_requests WHERE transfer_no = ?", (target,)
        ).fetchone()
        if request_row is None:
            raise HTTPException(status_code=404, detail="未找到换机申请")
        if request_row["status"] != "pending":
            raise HTTPException(status_code=409, detail="该申请已处理，请刷新后查看")
        timestamp = now_iso()
        note = compact(payload.note, 300) or None
        order = connection.execute(
            "SELECT * FROM orders WHERE order_no = ?", (request_row["order_no"],)
        ).fetchone()
        if payload.status == "approved":
            if order is None or order["status"] != "paid":
                raise HTTPException(status_code=400, detail="订单状态异常，无法通过换机申请")
            code_row = connection.execute(
                "SELECT * FROM activation_codes WHERE code = ?", (request_row["activation_code"],)
            ).fetchone()
            if code_row is not None and code_row["revoked_at"]:
                raise HTTPException(status_code=400, detail="该激活码已作废，无法换机")
            pending_refund = connection.execute(
                "SELECT 1 FROM refund_requests WHERE order_no = ? AND status = 'pending' "
                "AND (activation_code = ? OR activation_code IS NULL)",
                (request_row["order_no"], request_row["activation_code"]),
            ).fetchone()
            if pending_refund:
                raise HTTPException(status_code=400, detail="该激活码正在退款审核中，请先处理退款")
            machines = [
                row["machine_id"]
                for row in connection.execute(
                    "SELECT machine_id FROM activations WHERE order_no = ? AND activation_code = ?",
                    (request_row["order_no"], request_row["activation_code"]),
                ).fetchall()
            ]
            with connection:
                for machine in machines:
                    connection.execute(
                        "INSERT OR IGNORE INTO activation_device_blocks (activation_code, machine_id, created_at) "
                        "VALUES (?, ?, ?)",
                        (request_row["activation_code"], machine, timestamp),
                    )
                connection.execute(
                    "DELETE FROM activations WHERE order_no = ? AND activation_code = ?",
                    (request_row["order_no"], request_row["activation_code"]),
                )
                connection.execute(
                    "UPDATE device_transfer_requests SET status = 'approved', admin_note = ?, handled_at = ?, "
                    "updated_at = ?, old_machines = ? WHERE id = ? AND status = 'pending'",
                    (note, timestamp, timestamp, json.dumps(machines, ensure_ascii=False), request_row["id"]),
                )
                if order is not None:
                    connection.execute(
                        "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'device_transfer_approved', ?, ?)",
                        (str(uuid.uuid4()), order["id"], request_row["activation_code"], timestamp),
                    )
        else:
            with connection:
                connection.execute(
                    "UPDATE device_transfer_requests SET status = 'rejected', admin_note = ?, handled_at = ?, "
                    "updated_at = ? WHERE id = ? AND status = 'pending'",
                    (note, timestamp, timestamp, request_row["id"]),
                )
        row = connection.execute(
            "SELECT * FROM device_transfer_requests WHERE id = ?", (request_row["id"],)
        ).fetchone()
    finally:
        connection.close()
    if payload.status == "approved":
        try:
            await send_email(
                row["email"],
                f"遂新脱敏 换机申请已通过 {row['transfer_no']}",
                (
                    f"<p>您的换机申请 {row['transfer_no']} 已审核通过。</p>"
                    f"<p>激活码 {row['activation_code']} 已解除原设备绑定，请在新设备上重新输入该激活码完成激活，"
                    f"授权剩余天数与到期时间保持不变。</p>"
                    f"<p>原设备将在下次联网时自动失效，如非本人操作请立即联系我们。</p>"
                ),
            )
        except Exception as exc:
            LOGGER.error("%s", exc)
    return {"ok": True, "transfer": public_device_transfer(row)}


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
        blocked = connection.execute(
            "SELECT 1 FROM activation_device_blocks WHERE activation_code = ? AND machine_id = ?",
            (code, machine),
        ).fetchone()
        if blocked is not None:
            return {"ok": False, "error": "该设备已申请换机并解除绑定，请在新设备上激活，如需恢复请联系支持邮箱"}
        if len(machines) >= limit:
            return {"ok": False,
                    "error": f"该激活码已绑定 {limit} 台设备，可在官网「订单查询 → 换机申请」提交解绑后重试",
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
            return {"ok": False,
                    "error": f"该激活码已绑定 {limit} 台设备，可在官网「订单查询 → 换机申请」提交解绑后重试",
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
        if order["payment_provider"] == "gift":
            raise HTTPException(status_code=400, detail="管理员赠送的激活码没有实际支付，不支持退款")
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
            raise HTTPException(status_code=400, detail=f"已超过 {REFUND_WINDOW_DAYS} 天退款申请期，无法申请退款")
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
    message = ""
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
        if payload.status == "approved":
            if order is None:
                raise HTTPException(status_code=404, detail="未找到对应订单，无法退款")
            auto_refunded, message = auto_refund(connection, order, refund)
            updated = connection.execute("SELECT * FROM refund_requests WHERE id = ?", (refund["id"],)).fetchone()
            if not auto_refunded:
                # 退款未真正完成（如商户余额不足），保持待处理并把原因留给后台排查
                with connection:
                    connection.execute(
                        "UPDATE refund_requests SET handled_note = ?, updated_at = ? WHERE id = ?",
                        (f"退款未完成：{message}", now_iso(), refund["id"]),
                    )
                raise HTTPException(status_code=409, detail=f"支付宝原路退款未完成：{message}")
        else:
            with connection:
                connection.execute(
                    "UPDATE refund_requests SET status = ?, handled_at = ?, handled_note = ?, updated_at = ? WHERE id = ?",
                    (payload.status, timestamp, compact(payload.note, 300) or None, timestamp, refund["id"]),
                )
            updated = connection.execute("SELECT * FROM refund_requests WHERE id = ?", (refund["id"],)).fetchone()
    finally:
        connection.close()
    return {"refund": public_refund(updated), "auto_refunded": payload.status == "approved", "message": message if payload.status == "approved" else ""}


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
        if not already_activated:
            blocked = connection.execute(
                "SELECT 1 FROM activation_device_blocks WHERE activation_code = ? AND machine_id = ?",
                (code, machine),
            ).fetchone()
            if blocked is not None:
                raise HTTPException(status_code=409, detail="该设备已申请换机并解除绑定，请在新设备上激活，如需恢复请联系支持邮箱")
        if not already_activated and len(machines) >= limit:
            raise HTTPException(status_code=409, detail=f"该激活码已绑定 {limit} 台设备，可在官网「订单查询 → 换机申请」提交解绑后重试")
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
                raise HTTPException(status_code=409, detail=f"该激活码已绑定 {limit} 台设备，可在官网「订单查询 → 换机申请」提交解绑后重试")
            except sqlite3.IntegrityError:
                pass  # 并发下同一机器已写入，视为已激活
        return {"license": license_data, "already_activated": already_activated}
    finally:
        connection.close()


def revoked_license_response(
    connection: sqlite3.Connection,
    license_id: str,
    machine: str,
    order: sqlite3.Row | dict[str, Any] | None = None,
) -> dict[str, Any]:
    trial = connection.execute(
        "SELECT * FROM trial_requests WHERE activated_machine = ? AND status IN ('issued', 'activated') "
        "ORDER BY expires_at DESC LIMIT 1",
        (machine,),
    ).fetchone()
    trial_expires = parse_iso(trial["expires_at"]) if trial is not None else None
    if trial is not None and trial_expires is not None and trial_expires > datetime.now(timezone.utc):
        return {"license": issue_trial_license(trial, machine), "fallback": "trial"}
    revoked_order = order or {"order_no": license_id, "email": "", "plan": "授权已删除"}
    return {"license": issue_expired_license(revoked_order, machine), "revoked": True}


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
                return revoked_license_response(connection, order_no, machine)
            return {"license": issue_trial_license(trial, machine)}
        bound = connection.execute(
            "SELECT 1 FROM activations WHERE order_no = ? AND machine_id = ?", (order_no, machine)
        ).fetchone()
        if bound is None:
            return revoked_license_response(connection, order_no, machine, order)
        machine_codes = connection.execute(
            "SELECT code, revoked_at FROM activation_codes WHERE order_no = ? AND code IN "
            "(SELECT activation_code FROM activations WHERE order_no = ? AND machine_id = ?)",
            (order_no, order_no, machine),
        ).fetchall()
        if order["status"] != "paid" or not machine_codes or all(row["revoked_at"] for row in machine_codes):
            # 激活码被删除、作废或订单非已支付时，当前设备必须收到失效许可证。
            return revoked_license_response(connection, order_no, machine, order)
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
    if payload.invoice_type not in {"normal", "special"}:
        raise HTTPException(status_code=400, detail="发票类型无效")
    if payload.invoice_type == "special" and payload.title_type != "company":
        raise HTTPException(status_code=400, detail="专用发票仅支持单位抬头（企业或个体工商户），个人抬头请选择普通发票")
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
                    """UPDATE invoices SET title_type = ?, invoice_type = ?, title = ?, taxpayer_id = ?, receive_email = ?,
                       phone = ?, remark = ?, amount_cents = ?, activation_code = NULL, slot = NULL,
                       status = 'pending', reject_reason = NULL, provider = NULL,
                       invoice_number = NULL, invoice_url = NULL, issued_at = NULL, updated_at = ?
                       WHERE id = ?""",
                    (
                        payload.title_type, payload.invoice_type, compact(payload.title, 200), payload.taxpayer_id.strip().upper() or None,
                        receive_email, compact(payload.phone, 40) or None, compact(payload.remark, 300) or None,
                        amount_cents, now_iso(), latest_invoice["id"],
                    ),
                )
        else:
            with connection:
                connection.execute(
                    """INSERT INTO invoices
                       (id, invoice_no, order_no, activation_code, slot, user_id, email, amount_cents, currency,
                        title_type, invoice_type, title, taxpayer_id, receive_email, phone, remark, status, created_at, updated_at)
                       VALUES (?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                    (
                        str(uuid.uuid4()), invoice_no, order_no, order["user_id"], email,
                        amount_cents, order["currency"], payload.title_type, payload.invoice_type,
                        compact(payload.title, 200),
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
            f"发票类型：{'专用发票' if invoice['invoice_type'] == 'special' else '普通发票'}\n"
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
    headers = ["申请编号", "订单号", "金额(元)", "抬头类型", "发票类型", "抬头名称",
               "纳税人识别号", "接收邮箱", "手机号", "备注", "申请时间"]
    lines = [",".join(headers)]
    for row in rows:
        amount = f"{row['amount_cents'] / 100:.2f}"
        lines.append(",".join([
            csv_safe_cell(row["invoice_no"]), csv_safe_cell(row["order_no"]), csv_safe_cell(amount),
            csv_safe_cell("企业单位" if row["title_type"] == "company" else "个人"),
            csv_safe_cell("专用发票" if (row["invoice_type"] or "normal") == "special" else "普通发票"),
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
        if order["payment_provider"] == "gift":
            raise HTTPException(status_code=400, detail="管理员赠送订单没有实际支付，无法退款")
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


class AdminGiftRequest(BaseModel):
    email: str
    days: int
    note: str | None = None


def gift_email_content(order: sqlite3.Row, codes: list[str], note: str | None) -> str:
    lines = [
        "管理员已为你赠送一份授权，可直接在客户端激活使用。",
        "",
        f"订单号：{order['order_no']}",
        f"产品：{plan_label(order['plan'])}",
        f"有效期：{gift_days_from_plan(order['plan']) or 0} 天（自首次激活起算）",
        f"下单邮箱：{order['email']}",
    ]
    if len(codes) == 1:
        lines.append(f"激活码：{codes[0]}")
    else:
        lines.append("激活码：")
        lines.extend(f"  {index}. {code}" for index, code in enumerate(codes, 1))
    if note:
        lines.extend(["", f"备注：{note}"])
    lines.extend([
        "",
        "使用方法：下载客户端后在激活页面输入上述激活码，并登录该邮箱即可；登录官网账号页可随时查看订单与激活码。",
        "如非本人操作，请忽略本邮件。",
    ])
    return "\n".join(lines)


@app.post("/api/v1/admin/users/gift")
async def admin_gift_license(
    payload: AdminGiftRequest,
    _: None = Depends(require_admin_token),
) -> dict[str, Any]:
    email = normalize_email(payload.email)
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="请填写有效的用户邮箱")
    days = int(payload.days or 0)
    if days < 1 or days > GIFT_MAX_DAYS:
        raise HTTPException(status_code=400, detail=f"赠送天数需在 1 到 {GIFT_MAX_DAYS} 天之间")
    plan = gift_plan_key(days)
    note = compact(payload.note, 500) or None
    order_no = f"BR-{datetime.now(timezone.utc).date().strftime('%Y%m%d')}-G{random.randrange(1000000):06d}"
    order_id = str(uuid.uuid4())
    timestamp = now_iso()
    connection = connect_db()
    try:
        user = connection.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if user is None:
            with connection:
                connection.execute(
                    "INSERT INTO users (id, email, email_verified, created_at, last_login_at) VALUES (?, ?, 1, ?, ?)",
                    (str(uuid.uuid4()), email, timestamp, timestamp),
                )
            user = connection.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        user_id = user["id"] if user is not None else None
        meta = plan_meta(plan, connection)
        amount_cents = int(meta.get("amount_cents", 0))
        with connection:
            connection.execute(
                """INSERT INTO orders
                   (id, order_no, email, user_id, plan, amount_cents, currency, status, note, created_at, updated_at, linked_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'CNY', 'pending', ?, ?, ?, ?)""",
                (order_id, order_no, email, user_id, plan, amount_cents,
                 note or f"管理员赠送 {days} 天", timestamp, timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'created', ?, ?)",
                (str(uuid.uuid4()), order_id,
                 json.dumps({"plan": plan, "days": days, "email": email, "gift": True}, ensure_ascii=False), timestamp),
            )
        order = connection.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        order = confirm_order_paid(connection, order, "gift", note or f"管理员赠送 {days} 天")
        codes = [
            row["code"]
            for row in connection.execute(
                "SELECT code FROM activation_codes WHERE order_no = ? ORDER BY slot", (order_no,)
            ).fetchall()
        ]
        public = public_order(order, connection)
    finally:
        connection.close()
    email_sent = False
    email_error: str | None = None
    try:
        await send_email(email, f"管理员已为你赠送 {plan_label(plan)} 授权", gift_email_content(order, codes, note))
        email_sent = True
    except Exception as exc:  # noqa: BLE001 - 邮件失败不影响授权已发放
        email_error = str(exc)
    return {
        "ok": True,
        "order": public,
        "order_no": order_no,
        "plan": plan,
        "plan_label": plan_label(plan),
        "days": days,
        "codes": codes,
        "email_sent": email_sent,
        "email_error": email_error,
    }
