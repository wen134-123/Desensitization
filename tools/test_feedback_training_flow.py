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


def seed_submission(conn, submission_id: str, mode: str, records: list[tuple],
                    app_version: str = "1.0.20") -> None:
    now = app.now_iso()
    conn.execute(
        "INSERT INTO feedback_submissions (submission_id, app_version, model_version, filter_version, platform, domain, submitted_at, record_count, review_status) "
        "VALUES (?,?,?,?,?,?,?,?, 'approved')",
        (submission_id, app_version, "v5", "v2", "darwin", "bidding_finance", now, len(records)),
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
            # 旧版客户端错位/截断标记：切片与实体不一致，服务端过渡兜底应跳过
            ("COMPANY", "电力集团", "accept", "由⟦电力⟧负责"),
            # 旧版客户端重复实体：find() 把标记标到第一次出现处，切片与实体同串，内容比较无法识别
            ("COMPANY", "华筑建设", "accept", "甲方北京⟦华筑建设⟧有限公司与乙方华筑建设签署合同"),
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

    # 过渡期兜底：截断与错位分开计数，正常样本 span 切片必须等于实体
    train_rows = app.training_rows(["sub-train"])
    check("截断与错位样本被分别计数并跳过",
          len(train_rows) == 2
          and app.MARKER_TRUNCATED_SKIPS == 1 and app.MARKER_MISALIGNED_SKIPS == 1,
          f"samples={len(train_rows)} truncated={app.MARKER_TRUNCATED_SKIPS} "
          f"misaligned={app.MARKER_MISALIGNED_SKIPS}")
    check("服务端 span 切片等于实体",
          all(row["text"][span["start"]:span["end"]] == span["entity"]
              for row in train_rows for span in row["spans"]),
          str([row["spans"] for row in train_rows]))
    # 版本门槛按数值比较：≥修复版客户端允许重复实体，旧版/空版本一律丢弃。
    # 门槛为 1.0.31（线上 ≤1.0.30 不含标记修复），故 1.0.21/1.0.30 仍判错位。
    dup_fixed = "甲方北京华筑建设有限公司与乙方⟦华筑建设⟧签署合同"
    dup_old = "甲方北京⟦华筑建设⟧有限公司与乙方华筑建设签署合同"
    check("新版客户端(>=门槛)重复实体样本放行",
          app.marker_skip_reason(dup_fixed, "华筑建设", "华筑建设", "1.0.31") is None)
    check("线上1.0.30不含标记修复，重复实体仍判错位",
          app.marker_skip_reason(dup_old, "华筑建设", "华筑建设", "1.0.30") == "misaligned")
    check("1.0.21低于门槛也判错位",
          app.marker_skip_reason(dup_old, "华筑建设", "华筑建设", "1.0.21") == "misaligned")
    check("旧版客户端重复实体样本判错位",
          app.marker_skip_reason(dup_old, "华筑建设", "华筑建设", "1.0.20") == "misaligned")
    check("版本号按数值比较而非字符串",
          app.marker_skip_reason("甲⟦电力⟧乙电力", "电力", "电力", "1.0.9") == "misaligned")
    check("空 app_version 按旧版处理",
          app.marker_skip_reason("甲⟦电力⟧乙电力", "电力", "电力", "") == "misaligned")

    # 偏移错但可唯一定位：观察期先计数（严格口径切换需先拿到历史修正行数，暂不放行拒绝）
    spans_fixed, span_err, repaired_count = app._parse_explicit_spans(
        [{"start": 0, "end": 1, "label": "PERSON", "entity": "张三"}],
        "原告张三诉被告某公司", "accept")
    check("偏移错但可唯一定位的行被自动修正并计数",
          span_err is None and repaired_count == 1
          and spans_fixed[0]["start"] == 2 and spans_fixed[0]["end"] == 4,
          str(spans_fixed))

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

    # 发版进度上报（后台进度条数据来源）
    r = client.post(f"/api/v1/training/releases/{release_no}/progress", headers=worker,
                    json={"progress": 42.5, "note": "打包中（编译字节码）"})
    check("发版进度可上报", r.status_code == 200, str(r.json()))
    summary = client.get("/api/v1/admin/flywheel/summary", headers=admin).json()
    latest_release = summary.get("release_job") or {}
    check("后台可见发版进度",
          latest_release.get("release_no") == release_no and latest_release.get("progress") == 42.5,
          str(latest_release))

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

    # 手动导入训练样本：标记式 + 负例 + 错误行混合。
    # 导入侧的 30% 负例占比闸按「单批」计算（validate_training_samples），训练侧另有
    # check_pool_ratio 按「合并后的训练池」计算；夹具必须让单批占比落在 30% 以内，
    # 否则批内的正常负例会被自己的闸拦下（7 正 2 负 = 22.2%）。
    jsonl = (
        '{"domain":"bidding_finance","text":"合同由⟦测试公司⟧签署","label":"COMPANY","decision":"accept"}\n'
        '{"domain":"legal","text":"原告⟦王五⟧诉被告","label":"PERSON","decision":"accept"}\n'
        '{"domain":"bidding_finance","text":"项目由⟦宏远建设有限公司⟧中标","label":"COMPANY","decision":"accept"}\n'
        '{"domain":"legal","text":"委托代理人⟦李静⟧到庭参加诉讼","label":"PERSON","decision":"accept"}\n'
        '{"domain":"bidding_finance","text":"供货地点为⟦北京市海淀区中关村大街27号⟧","label":"ADDRESS","decision":"accept"}\n'
        '{"domain":"legal","text":"被告住所地为⟦上海市浦东新区世纪大道100号⟧","label":"ADDRESS","decision":"accept"}\n'
        '{"domain":"bidding_finance","text":"联系人为⟦赵敏⟧，负责商务对接","label":"PERSON","decision":"accept"}\n'
        '{"domain":"bidding_finance","text":"无实体的普通句子","spans":[],"hard_negative_reason":"无实体","decision":"reject"}\n'
        '{"domain":"legal","text":"该条款不涉及任何主体信息","spans":[],"hard_negative_reason":"无实体","decision":"reject"}\n'
        '{"domain":"bidding_finance","text":"偏移⟦坏样本","label":"COMPANY"}\n'
    )
    check("导入训练样本需管理员令牌",
          client.post("/api/v1/admin/training/samples/import",
                      files={"file": ("s.jsonl", jsonl)}).status_code == 401)
    imp = client.post("/api/v1/admin/training/samples/import", headers=admin,
                      files={"file": ("s.jsonl", jsonl)}).json()
    check("导入训练样本",
          imp.get("inserted") == 9 and imp.get("parsed") == 9 and len(imp.get("errors", [])) == 1,
          str(imp))
    imp2 = client.post("/api/v1/admin/training/samples/import", headers=admin,
                       files={"file": ("s.jsonl", jsonl)}).json()
    check("重复导入训练样本被去重",
          imp2.get("inserted") == 0 and imp2.get("skipped_duplicate") == 9, str(imp2))
    # 云端样本已被前面任务锁定，此时仅手动样本也能创建训练任务
    job2 = app.create_training_job(True)
    check("手动样本可独立创建训练任务",
          job2["sample_count"] == 9 and job2.get("manual_count") == 9, str(job2))
    claimed2 = client.get("/api/v1/training/jobs/next", headers=worker).json()
    check("worker 领取到手动导入样本",
          claimed2["job"]["job_no"] == job2["job_no"] and len(claimed2["samples"]) == 9,
          f"job={claimed2['job']['job_no']} samples={len(claimed2['samples'])}")

    # 两个历史任务的样本可合并重训：原样本保持软删除，新任务通过引用读取
    for finished_job_no in ("TR-20261210-000009", job2["job_no"]):
        client.post(f"/api/v1/training/jobs/{finished_job_no}/status", headers=worker,
                    json={"status": "completed", "gate_status": "passed", "gate_report": "{\"passed\": true}"})
    second_jsonl = (
        '{"domain":"bidding_finance","text":"第二批由⟦示例建设有限公司⟧签署","label":"COMPANY","decision":"accept"}\n'
        '{"domain":"legal","text":"第二批原告⟦赵六⟧起诉","label":"PERSON","decision":"accept"}\n'
    )
    client.post("/api/v1/admin/training/samples/import", headers=admin,
                files={"file": ("second.jsonl", second_jsonl)})
    job3 = app.create_training_job(True)
    claimed3 = client.get("/api/v1/training/jobs/next", headers=worker).json()
    check("第二个样本任务可领取", claimed3["job"]["job_no"] == job3["job_no"], str(claimed3))
    client.post(f"/api/v1/training/jobs/{job3['job_no']}/status", headers=worker,
                json={"status": "completed", "gate_status": "passed", "gate_report": "{\"passed\": true}"})

    r = client.post("/api/v1/admin/training/jobs/merge", headers=admin,
                    json={"job_nos": [job2["job_no"], gate_job["job_no"]]})
    gate_retry = r.json()
    check("原任务门禁未通过也可合并重训", r.status_code == 200 and gate_retry.get("job_no"), r.text)
    r = client.post(f"/api/v1/admin/training/jobs/{gate_retry['job_no']}/cancel", headers=admin)
    check("待领取合并任务可取消", r.status_code == 200, r.text)
    r = client.post("/api/v1/admin/training/jobs/merge", headers=admin,
                    json={"job_nos": [job2["job_no"], job3["job_no"]]})
    merged = r.json()
    check("创建合并重训任务",
          r.status_code == 200 and merged.get("sample_count") == 11 and merged.get("manual_count") == 11,
          str(merged))
    claimed_merged = client.get("/api/v1/training/jobs/next", headers=worker).json()
    merged_samples = claimed_merged.get("samples", [])
    check("合并任务领取两个历史任务的样本",
          claimed_merged["job"]["job_no"] == merged["job_no"] and len(merged_samples) == 11,
          f"job={claimed_merged.get('job')} samples={len(merged_samples)}")
    conn = app.connect_db()
    original_deleted = conn.execute(
        "SELECT COUNT(*) AS c FROM training_samples WHERE training_job_no IN (?, ?) AND deleted_at IS NOT NULL",
        (job2["job_no"], job3["job_no"]),
    ).fetchone()["c"]
    ref_count = conn.execute("SELECT COUNT(*) AS c FROM training_job_sample_refs WHERE job_no = ?",
                             (merged["job_no"],)).fetchone()["c"]
    conn.close()
    check("合并不恢复原样本且保留引用", original_deleted == 11 and ref_count == 11,
          f"deleted={original_deleted} refs={ref_count}")
    r = client.post("/api/v1/admin/training/jobs/merge", headers=admin,
                    json={"job_nos": [job2["job_no"], job3["job_no"]]})
    check("合并任务进行中禁止重复合并", r.status_code == 409, r.text)
    client.post(f"/api/v1/training/jobs/{merged['job_no']}/status", headers=worker,
                json={"status": "completed", "gate_status": "passed", "gate_report": "{\"passed\": true}"})
    r = client.post(f"/api/v1/admin/training/jobs/{merged['job_no']}/release", headers=admin,
                    json={"version": "1.0.22", "notes": "合并模型更新"})
    check("合并模型只创建一个发版任务", r.status_code == 200 and r.json().get("release_no"), r.text)

    # 失败任务会把样本退回样本池；重置必须把样本重新绑定回来，否则重领会因「没有可训练样本」秒失败
    reset_jsonl = (
        '{"domain":"bidding_finance","text":"重置用例由⟦示例科技有限公司⟧签署","label":"COMPANY","decision":"accept"}\n'
        '{"domain":"legal","text":"重置用例原告⟦孙丽⟧起诉","label":"PERSON","decision":"accept"}\n'
    )
    client.post("/api/v1/admin/training/samples/import", headers=admin,
                files={"file": ("reset.jsonl", reset_jsonl)})
    job4 = app.create_training_job(True)
    client.get("/api/v1/training/jobs/next", headers=worker)
    client.post(f"/api/v1/training/jobs/{job4['job_no']}/status", headers=worker,
                json={"status": "failed", "note": "门禁未通过：模拟", "gate_status": "failed"})
    conn = app.connect_db()
    bound_after_fail = conn.execute(
        "SELECT COUNT(*) AS c FROM training_samples WHERE training_job_no = ?",
        (job4["job_no"],)).fetchone()["c"]
    conn.close()
    check("失败后样本退回样本池", bound_after_fail == 0, f"bound={bound_after_fail}")

    r = client.post(f"/api/v1/admin/training/jobs/{job4['job_no']}/reset", headers=admin)
    check("重置任务", r.status_code == 200, r.text)
    conn = app.connect_db()
    restored = conn.execute(
        "SELECT COUNT(*) AS c FROM training_samples WHERE training_job_no = ?",
        (job4["job_no"],)).fetchone()["c"]
    conn.close()
    check("重置后样本重新绑定回任务",
          restored == job4["sample_count"], f"restored={restored} expected={job4['sample_count']}")
    reclaimed4 = client.get("/api/v1/training/jobs/next", headers=worker).json()
    check("重置后重领仍带可训练样本",
          reclaimed4["job"]["job_no"] == job4["job_no"]
          and len(reclaimed4["samples"]) == job4["sample_count"],
          f"samples={len(reclaimed4.get('samples') or [])}")
    client.post(f"/api/v1/training/jobs/{job4['job_no']}/status", headers=worker,
                json={"status": "completed", "gate_status": "passed", "gate_report": "{\"passed\": true}"})

    print(f"\n通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for name in FAILED:
        print(f"  - {name}")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
