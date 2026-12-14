#!/usr/bin/env python3
"""遂新脱敏 · 服务巡检与邮件告警

检查项：
  1. 站点存活：GET /healthz 是否返回 200 且可解析
  2. HTTPS 证书：剩余有效天数是否 ≥ CERT_MIN_DAYS（默认 5 天）
  3. 磁盘空间：/var/lib/bidredact 所在分区使用率是否 < DISK_MAX_PERCENT
  4. 数据库备份：最新备份文件是否在 BACKUP_MAX_HOURS 小时内（默认 36 小时）

告警方式：Resend 邮件（复用服务端 .env 中的 RESEND_API_KEY / EMAIL_FROM）。
收件人由 .env 中的 ALERT_EMAIL_TO 指定（多个邮箱用英文逗号分隔）。
为避免刷屏，同一异常只在「状态变化」或「持续超过 RENOTIFY_HOURS」时发送。

用法（服务器 crontab，每 5 分钟一次）：
  */5 * * * * /usr/bin/python3 /opt/bidredact/deploy/watchdog.py >> /var/log/bidredact-watchdog.log 2>&1
"""

from __future__ import annotations

import json
import os
import shutil
import ssl
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ENV_FILE = Path(os.environ.get("BIDREDACT_ENV_FILE", "/opt/bidredact/aliyun-server/.env"))
STATE_FILE = Path(os.environ.get("BIDREDACT_WATCHDOG_STATE", "/var/lib/bidredact/watchdog-state.json"))
BACKUP_DIR = Path(os.environ.get("BIDREDACT_BACKUP_DIR", "/var/lib/bidredact/backups"))
DATA_DIR = Path(os.environ.get("BIDREDACT_DATA_DIR", "/var/lib/bidredact"))

SITE_HOST = os.environ.get("BIDREDACT_SITE_HOST", "sxwork.top")
HEALTH_URL = os.environ.get("BIDREDACT_HEALTH_URL", f"https://{SITE_HOST}/healthz")
CERT_MIN_DAYS = int(os.environ.get("CERT_MIN_DAYS", "5"))
DISK_MAX_PERCENT = float(os.environ.get("DISK_MAX_PERCENT", "85"))
BACKUP_MAX_HOURS = float(os.environ.get("BACKUP_MAX_HOURS", "36"))
RENOTIFY_HOURS = float(os.environ.get("RENOTIFY_HOURS", "6"))


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_FILE.is_file():
        for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    for key in ("RESEND_API_KEY", "EMAIL_FROM", "ALERT_EMAIL_TO"):
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def check_health() -> tuple[bool, str]:
    request = urllib.request.Request(HEALTH_URL, headers={"User-Agent": "bidredact-watchdog"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read(200).decode("utf-8", "replace")
            if response.status != 200:
                return False, f"/healthz 返回 HTTP {response.status}"
            return True, f"/healthz 正常（{body[:60]}）"
    except urllib.error.HTTPError as exc:
        return False, f"/healthz 返回 HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - 网络异常都要能告警
        return False, f"/healthz 无法访问：{exc}"


def check_certificate() -> tuple[bool, str]:
    context = ssl.create_default_context()
    try:
        with socket.create_connection((SITE_HOST, 443), timeout=10) as sock:
            with context.wrap_socket(sock, server_hostname=SITE_HOST) as tls:
                cert = tls.getpeercert()
    except Exception as exc:  # noqa: BLE001
        return False, f"HTTPS 证书读取失败：{exc}"
    not_after = cert.get("notAfter") if cert else None
    if not not_after:
        return False, "HTTPS 证书缺少到期时间"
    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), tz=timezone.utc)
    days_left = (expires - datetime.now(timezone.utc)).total_seconds() / 86400
    if days_left < CERT_MIN_DAYS:
        return False, f"证书将在 {days_left:.1f} 天后到期（{expires:%Y-%m-%d %H:%M} UTC），Caddy 续期可能已失败"
    return True, f"证书剩余 {days_left:.0f} 天"


def check_disk() -> tuple[bool, str]:
    target = DATA_DIR if DATA_DIR.exists() else Path("/")
    usage = shutil.disk_usage(target)
    percent = usage.used / usage.total * 100 if usage.total else 0
    if percent >= DISK_MAX_PERCENT:
        return False, f"磁盘使用率 {percent:.1f}%（{usage.used // 2**30}G / {usage.total // 2**30}G）"
    return True, f"磁盘使用率 {percent:.1f}%"


def check_backup() -> tuple[bool, str]:
    if not BACKUP_DIR.is_dir():
        return False, f"备份目录不存在：{BACKUP_DIR}"
    files = list(BACKUP_DIR.glob("bidredact-*.db")) + list(BACKUP_DIR.glob("bidredact-*.db.gz"))
    if not files:
        return False, "尚未发现任何数据库备份文件"
    newest = max(files, key=lambda path: path.stat().st_mtime)
    age_hours = (time.time() - newest.stat().st_mtime) / 3600
    if age_hours > BACKUP_MAX_HOURS:
        return False, f"最新备份 {newest.name} 已 {age_hours:.1f} 小时未更新"
    return True, f"最新备份 {newest.name}（{age_hours:.1f} 小时前）"


CHECKS = {
    "health": ("站点存活", check_health),
    "certificate": ("HTTPS 证书", check_certificate),
    "disk": ("磁盘空间", check_disk),
    "backup": ("数据库备份", check_backup),
}


def load_state() -> dict:
    if STATE_FILE.is_file():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_state(state: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"[warn] 状态写入失败：{exc}")


def send_alert(env: dict[str, str], subject: str, body: str) -> None:
    api_key = env.get("RESEND_API_KEY", "").strip()
    sender = env.get("EMAIL_FROM", "").strip()
    recipients = [item.strip() for item in env.get("ALERT_EMAIL_TO", "").split(",") if item.strip()]
    if not api_key or not sender or not recipients:
        print("[warn] 邮件告警未配置（需要 RESEND_API_KEY、EMAIL_FROM、ALERT_EMAIL_TO）")
        return
    payload = json.dumps({"from": sender, "to": recipients, "subject": subject, "text": body}).encode("utf-8")
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status >= 400:
                print(f"[warn] 邮件发送失败：HTTP {response.status}")
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 邮件发送失败：{exc}")


def main() -> int:
    env = load_env()
    state = load_state()
    now = time.time()
    problems: list[str] = []
    summary: list[str] = []

    for key, (label, checker) in CHECKS.items():
        try:
            ok, detail = checker()
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"检查异常：{exc}"
        summary.append(f"- {label}：{'正常' if ok else '异常'} · {detail}")
        item = state.setdefault(key, {"ok": True, "last_alert": 0})
        if ok:
            if not item.get("ok", True):
                send_alert(env, f"【恢复】遂新脱敏 {label} 恢复正常", "\n".join(summary))
            item["ok"] = True
            item["last_alert"] = 0
            continue
        problems.append(f"{label}：{detail}")
        item["ok"] = False
        should_alert = (now - float(item.get("last_alert") or 0)) >= RENOTIFY_HOURS * 3600
        item["last_alert"] = now if should_alert else item.get("last_alert", 0)
        if should_alert:
            send_alert(
                env,
                f"【告警】遂新脱敏 {label} 异常",
                "\n".join(summary) + "\n\n排查建议：docker compose ps / docker compose logs --tail=200 backend",
            )

    save_state(state)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] " + ("；".join(problems) if problems else "全部检查正常"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
