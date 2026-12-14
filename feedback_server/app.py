"""Minimal opt-in receiver for BidRedact quality feedback."""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field


DATA_DIR = Path(os.environ.get("REDACT_FEEDBACK_DATA_DIR", "feedback_data"))
ACCESS_TOKEN = os.environ.get("REDACT_FEEDBACK_TOKEN", "").strip()
MAX_RECORDS = int(os.environ.get("REDACT_FEEDBACK_MAX_RECORDS", "2000"))
MAX_BODY_BYTES = int(os.environ.get("REDACT_FEEDBACK_MAX_BODY_BYTES", str(2 * 1024 * 1024)))
CONTEXT_MODES = {"hash", "result", "short", "full"}

app = FastAPI(title="BidRedact Feedback Receiver", docs_url=None, redoc_url=None)


class FeedbackSpan(BaseModel):
    category: str
    entity: str
    decision: str
    context: str = Field(default="", max_length=500)
    occurrence_id: str = Field(default="", max_length=200)


class FeedbackPayload(BaseModel):
    schema_version: int = Field(ge=1, le=1)
    submission_id: str = Field(min_length=8, max_length=64)
    app_version: str = Field(max_length=40)
    model_version: str = Field(default="", max_length=80)
    filter_version: str = Field(default="", max_length=80)
    platform: str = Field(max_length=40)
    domain: str
    context_mode: str
    records: list[FeedbackSpan]
    submitted_at: str = Field(max_length=40)


VALID_DOMAINS = {
    "bidding_finance", "legal", "finance_audit", "trade_cross_border",
    "medical_health", "hr_organization", "intellectual_property", "government_it",
}
# 与 redactor.CATEGORIES 的 30 个类别 key 保持一致；接收服务独立部署，不依赖客户端代码
VALID_CATEGORIES = {
    "COMPANY", "PERSON", "PHONE", "IDCARD", "BANK", "EMAIL", "ADDRESS",
    "AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST", "FINANCE_METRIC",
    "REG_CAPITAL", "AMOUNT_DEPOSIT", "MATERIAL_SPEC", "GOV_UNIT", "PUBLIC_PLACE",
    "CODE", "CREDITCODE", "IDENTITY", "CONTACT", "ORGCODE", "DOCNO",
    "PROJECTNAME", "FINANCE", "CERT", "VEHICLE", "DATE", "BRAND", "BANK_BRANCH",
}
VALID_DECISIONS = {"accept", "reject"}


@app.get("/healthz")
def health():
    return {"ok": True, "configured": bool(ACCESS_TOKEN)}


@app.post("/api/v1/feedback")
def receive_feedback(
    payload: FeedbackPayload,
    request: Request,
    x_bidredact_feedback_token: str = Header(default="", alias="X-BidRedact-Feedback-Token"),
) -> dict:
    if not ACCESS_TOKEN:
        raise HTTPException(503, "REDACT_FEEDBACK_TOKEN is not configured")
    if x_bidredact_feedback_token != ACCESS_TOKEN:
        raise HTTPException(401, "invalid feedback token")
    request_body_size = int(request.headers.get("content-length") or 0)
    if payload.domain not in VALID_DOMAINS:
        raise HTTPException(400, "invalid domain")
    if payload.context_mode not in CONTEXT_MODES:
        raise HTTPException(400, "invalid context_mode")
    if len(payload.records) == 0 or len(payload.records) > MAX_RECORDS:
        raise HTTPException(413, "invalid record count")
    if request_body_size > MAX_BODY_BYTES:
        raise HTTPException(413, "payload too large")

    normalized: list[dict] = []
    for record in payload.records:
        category = record.category.upper()
        decision = record.decision.lower()
        entity = record.entity.strip()
        if category not in VALID_CATEGORIES or not entity or decision not in VALID_DECISIONS:
            continue
        if payload.context_mode == "hash" and (
            not entity.startswith("hash:") or record.context
        ):
            continue
        if payload.context_mode == "result" and record.context:
            continue
        if payload.context_mode == "short" and (
            not record.context or len(record.context) > 200 or entity not in record.context
        ):
            continue
        if payload.context_mode == "full" and (
            not record.context or entity not in record.context
        ):
            continue
        normalized.append(record.model_dump(exclude_none=True))
    if not normalized:
        raise HTTPException(400, "no valid feedback records")

    date_dir = DATA_DIR / datetime.now(timezone.utc).strftime("%Y-%m-%d")
    date_dir.mkdir(parents=True, exist_ok=True)
    output_path = date_dir / f"{payload.submission_id}.jsonl"
    envelope = payload.model_dump(exclude={"records"}, exclude_none=True)
    envelope["normalized_record_count"] = len(normalized)
    envelope["received_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with output_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n")
            for record in normalized:
                stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError as exc:
        raise HTTPException(500, "failed to persist feedback") from exc

    return {"accepted": True, "records": len(normalized)}
