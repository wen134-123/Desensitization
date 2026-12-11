#!/usr/bin/env python3
"""后台反馈审核 -> 训练 -> 发版接口的回归测试。

运行：
  python3 tools/test_feedback_training_flow.py
使用临时数据库，不会接触线上数据。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = tempfile.mkdtemp()
os.environ["BIDREACT_DATA_DIR"] = TMP
os.environ["BIDREACT_DB_PATH"] = os.path.join(TMP, "test.db")
os.environ["BIDREACT_RELEASE_DIR"] = os.path.join(TMP, "releases")
sys.path.insert(0, str(ROOT / "aliyun-server"))

import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    (PASSED if condition else FAILED).append(name)
    print(("PASS " if condition else "FAIL ") + name + (f" -> {detail}" if detail else ""))


def seed_submission(conn, submission_id: str, mode: str, records: list[tuple]) -> None:
    now = app.now_iso()
    conn.execute(
        "INSERT INTO feedback_submissions (submission_id, app_version, model_version, filter_version, platform, domain, submitted_at, record_count, review_status) "
        "VALUES (?,?,?,?,?,?,?,?, 'approved')",
        (submission_id, "1.0.20", "v5", "v2", "darwin", "bidding_finance", now, len(records)),
    )
    conn.execute("INSERT INTO feedback_submission_privacy (submission_id, context_mode) VALUES (?, ?)",
                 (submission_id, mode))
    for index, (category, entity, decision, context) in enumerate(records, start=1):
        conn.execute(
            "INSERT INTO feedback_records (submission_id, category, entity, decision, context, occurrence_id) "
            "VALUES (?,?,?,?,?,?)",
            (submission_id, category, entity, decision, context, f"{submission_id}-{index}"),
        )


def main() -> int:
    app.ADMIN_TOKEN = "admin"
    app.TRAINING_WORKER_TOKEN = "worker"
    app.FEEDBACK_UPLOAD_TOKEN = "upload"
    app.FEEDBACK_EXPORT_TOKEN = "export"
    app.init_db()

    release_dir = Path(TMP) / "releases"
    release_dir.mkdir(parents=True, exist_ok=True)
    (release_dir / "manifest.json").write_text(json.dumps({"version": "1.0.20"}), encoding="utf-8")

    now = app.now_iso()
    stale = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat().replace("+00:00", "Z")
    conn = app.connect_db()
    with conn:
        seed_submission(conn, "sub-train", "short", [
            ("COMPANY", "电力集团", "accept", "由⟦电力集团⟧负责"),
            ("COMPANY", "纳入集团", "reject", "本项目⟦纳入集团⟧管理"),
        ])
        seed_submission(conn, "sub-hash", "hash", [("PERSON", "hash:abc12345", "accept", "")])
    conn.close()

    client = TestClient(app.app)
    admin = {"Authorization": "Bearer admin"}
    worker = {"X-BidRedact-Training-Token": "worker"}

    # 令牌隔离
    check("上传令牌不能导出",
          client.get("/api/v1/feedback/export.jsonl",
                     headers={"X-BidRedact-Feedback-Token": "upload"}).status_code == 401)
    check("导出令牌可导出",
          client.get("/api/v1/feedback/export.jsonl",
                     headers={"X-BidRedact-Feedback-Token": "export"}).status_code == 200)

    # 只能训练有上下文的样本
    job = app.create_training_job(True)
    check("仅统计可训练样本", job["sample_count"] == 2, str(job))

    # 原子领取
    first = client.get("/api/v1/training/jobs/next", headers=worker).json()
    second = client.get("/api/v1/training/jobs/next", headers=worker).json()
    check("任务不会被重复领取", first["job"]["job_no"] == job["job_no"] and second["job"] is None)

    # 训练未完成时不能发版
    r = client.post(f"/api/v1/admin/training/jobs/{job['job_no']}/release", headers=admin,
                    json={"version": "1.0.21", "notes": "x"})
    check("训练未完成时禁止发版", r.status_code == 400 and "尚未完成" in r.text, str(r.json()))

    # 门禁未通过禁止发版：另建一个只上报门禁失败的任务
    conn = app.connect_db()
    with conn:
        seed_submission(conn, "sub-gate", "short", [
            ("COMPANY", "测试集团", "accept", "由⟦测试集团⟧负责"),
        ])
    conn.close()
    gate_job = app.create_training_job(True)
    client.get("/api/v1/training/jobs/next", headers=worker)  # 领取并占用 gate_job
    r = client.post(f"/api/v1/training/jobs/{gate_job['job_no']}/status", headers=worker,
                    json={"status": "completed", "sample_count": 1,
                          "gate_status": "failed", "gate_report": "{\"passed\": false}"})
    check("上报门禁失败", r.status_code == 200, str(r.json()))
    r = client.post(f"/api/v1/admin/training/jobs/{gate_job['job_no']}/release", headers=admin,
                    json={"version": "1.0.21", "notes": "x"})
    check("门禁未通过时禁止发版", r.status_code == 400 and "门禁" in r.text, str(r.json()))

    # 上报主任务门禁通过
    r = client.post(f"/api/v1/training/jobs/{job['job_no']}/status", headers=worker,
                    json={"status": "completed", "sample_count": 2,
                          "gate_status": "passed", "gate_report": "{\"passed\": true}"})
    check("上报训练完成", r.status_code == 200, str(r.json()))
    check("已完成任务不能再改写",
          client.post(f"/api/v1/training/jobs/{job['job_no']}/status", headers=worker,
                      json={"status": "failed"}).status_code == 409)

    # 版本号必须递增
    r = client.post(f"/api/v1/admin/training/jobs/{job['job_no']}/release", headers=admin,
                    json={"version": "1.0.20", "notes": "x"})
    check("低版本号被拒绝", r.status_code == 400 and "高于" in r.text, r.text)

    r = client.post(f"/api/v1/admin/training/jobs/{job['job_no']}/release", headers=admin,
                    json={"version": "1.0.21", "notes": "模型更新"})
    release_no = r.json().get("release_no", "")
    check("创建发版任务", r.status_code == 200 and bool(release_no), str(r.json()))
    check("同一训练任务不能重复发版",
          client.post(f"/api/v1/admin/training/jobs/{job['job_no']}/release", headers=admin,
                      json={"version": "1.0.22", "notes": "x"}).status_code == 409)

    # 领取发版任务并上传
    claimed = client.get("/api/v1/training/releases/next", headers=worker).json()["job"]
    check("发版任务可领取", claimed["release_no"] == release_no, str(claimed))

    payload = b"fake-dmg"
    bad = hashlib.sha256(b"other").hexdigest()
    r = client.post(f"/api/v1/training/releases/{release_no}/publish", headers=worker,
                    data={"version": "1.0.21", "notes": "x", "sha256": bad, "size": str(len(payload))},
                    files={"file": ("BidRedact-1.0.21.dmg", payload)})
    check("哈希不一致被拒绝", r.status_code == 400, str(r.json()))

    digest = hashlib.sha256(payload).hexdigest()
    r = client.post(f"/api/v1/training/releases/{release_no}/publish", headers=worker,
                    data={"version": "1.0.21", "notes": "x", "sha256": digest, "size": str(len(payload))},
                    files={"file": ("BidRedact-1.0.21.dmg", payload)})
    check("发布成功", r.status_code == 200, str(r.json()))
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    check("清单版本已更新", manifest["version"] == "1.0.21" and manifest["sha256"] == digest)
    check("已发布任务不能重复发布",
          client.post(f"/api/v1/training/releases/{release_no}/publish", headers=worker,
                      data={"version": "1.0.21", "notes": "x", "sha256": digest, "size": str(len(payload))},
                      files={"file": ("BidRedact-1.0.21.dmg", payload)}).status_code == 409)

    # 超时回收
    conn = app.connect_db()
    with conn:
        conn.execute(
            "INSERT INTO training_jobs (job_no, status, requested_by, submission_ids, sample_count, created_at, started_at) "
            "VALUES (?,?,?,?,?,?,?)",
            ("TR-20261210-000009", "running", "admin", "[]", 0, now, stale),
        )
    conn.close()
    reclaimed = client.get("/api/v1/training/jobs/next", headers=worker).json()
    check("超时任务被回收并重新领取",
          reclaimed["job"]["job_no"] == "TR-20261210-000009", str(reclaimed.get("job")))

    # 审核详情
    detail = client.get("/api/v1/admin/feedback/sub-hash", headers=admin).json()
    check("仅哈希提交标注不可训练", detail["trainable"] is False and detail["context_mode"] == "hash")

    print(f"\n通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for name in FAILED:
        print(f"  - {name}")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
