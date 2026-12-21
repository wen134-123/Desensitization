# -*- coding: utf-8 -*-
"""编号前缀路由回放工具。

用法：
    python tools/code_route_replay.py <样本.docx> [--name 1430]

产出：
    datasets/ner/code_route_replay_<name>.json   机器可读回放结果
    docs/CODE_ROUTE_REPLAY_<name>.md             人工核对报告
    datasets/ner/code_route_feedback_<name>.jsonl 回流样本（含误路由与未匹配）

统计口径：
    - 前缀命中率：命中 PREFIX_ROUTE_TABLE 的编号 / 目标编号总数
    - 桶位正确率：检出类别与期望类别一致的编号 / 目标编号总数
    - 误路由：检出类别与期望不一致
    - 未匹配兜底：前缀未命中，运行期按 CODE 中置信遮蔽并标记 route=unmatched
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import redactor  # noqa: E402
from docx import Document  # noqa: E402

logging.disable(logging.WARNING)

# 期望口径：正则 -> (期望类别, 分组名)。新增台账时在这里补前缀即可。
EXPECTED_RULES = (
    (re.compile(r"^JG-[0-9]{6}-[0-9]{4}$"), "ORGCODE", "机构编码"),
    (re.compile(r"^MA[0-9A-Z]{6,8}-[0-9A-Z]$"), "ORGCODE", "机构编码"),
    (re.compile(r"^(?:SLSB|JSQ|LCFA|PGBG|CLHT|TZHG|DAGL)-[A-Z]{2}-\d{4}-\d{4}$"),
     "DOCNO", "文书号"),
    (re.compile(r"^(?:ZK|PW|BH)-[A-Za-z0-9-]+$"), "CODE", "项目代号"),
)
TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]{1,15}[-_][A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*)(?![A-Za-z0-9])")
# 台账列头路由：只回放台账列里的编号，避免把正文中同前缀的设备号混入统计
HEADER_ROUTES = (
    (re.compile(r"机构编码|组织机构代码|机构代码"), "ORGCODE", "机构编码"),
    (re.compile(r"文书/业务编号|文书编号|业务编号|文号|案号"), "DOCNO", "文书号"),
    (re.compile(r"项目代号|项目编号"), "CODE", "项目代号"),
)


def expected_category(value: str):
    for pattern, category, group in EXPECTED_RULES:
        if pattern.match(value):
            return category, group
    return None


def collect_targets(doc) -> dict[str, dict]:
    """从台账列（机构编码/文书编号/项目代号）收集目标编号，去重。"""
    targets: dict[str, dict] = {}

    def add_value(text: str, expected: str, group: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        tokens = [match.group(1) for match in TOKEN_RE.finditer(text)] or [text]
        for value in tokens:
            spec = expected_category(value)
            if spec:
                targets.setdefault(value, {"expected": expected, "group": group})

    for table in doc.tables:
        if not table.rows:
            continue
        headers = [cell.text.strip() for cell in table.rows[0].cells]
        columns: dict[int, tuple[str, str]] = {}
        for index, header in enumerate(headers):
            for pattern, category, group in HEADER_ROUTES:
                if pattern.search(header):
                    columns[index] = (category, group)
                    break
        if not columns:
            continue
        for row in table.rows[1:]:
            cells = row.cells
            for index, (category, group) in columns.items():
                if index < len(cells):
                    add_value(cells[index].text, category, group)

    if not targets:
        for para in redactor.iter_paragraphs(doc):
            for match in TOKEN_RE.finditer(redactor.paragraph_text(para)):
                value = match.group(1)
                spec = expected_category(value)
                if spec:
                    targets.setdefault(value, {"expected": spec[0], "group": spec[1]})
    return targets


def collect_hits(doc) -> tuple[dict[str, list[object]], dict[str, dict]]:
    records, _ = redactor._collect_docx(doc, [], [], True)
    hits: dict[str, list[object]] = {}
    runtime_unmatched: dict[str, dict] = {}
    for _, _, row_hits in records:
        for hit in row_hits:
            hits.setdefault(hit.text, []).append(hit)
            if getattr(hit, "route", "") == "unmatched":
                runtime_unmatched.setdefault(hit.text, {
                    "value": hit.text,
                    "category": hit.category,
                    "confidence": hit.confidence,
                    "route": hit.route,
                })
    return hits, runtime_unmatched


def baseline_category(value: str) -> str:
    """修复前口径：无前缀路由，MA 靠「组织机构代码」标签进 ORGCODE，其余编号一律 CODE。"""
    return "ORGCODE" if value.upper().startswith("MA") else "CODE"


def replay(src: Path) -> dict:
    doc = Document(str(src))
    targets = collect_targets(doc)
    hits, runtime_unmatched = collect_hits(doc)

    rows = []
    for value, spec in targets.items():
        expected = spec["expected"]
        matched = hits.get(value, [])
        categories = sorted({hit.category for hit in matched})
        confidences = sorted({hit.confidence for hit in matched})
        routes = sorted({hit.route for hit in matched if getattr(hit, "route", "")})
        if not matched:
            status = "missed"
            predicted = ""
        elif expected in categories:
            status = "routed"
            predicted = expected
        else:
            status = "misrouted"
            predicted = categories[0]
        prefix_hit = any(route.startswith("prefix:") for route in routes)
        unmatched = "unmatched" in routes or (not matched)
        rows.append({
            "value": value,
            "group": spec["group"],
            "expected": expected,
            "predicted": predicted,
            "status": status,
            "prefix_hit": prefix_hit,
            "unmatched": unmatched,
            "routes": routes,
            "confidences": confidences,
            "occurrences": len(matched),
        })

    total = len(rows)
    routed = [row for row in rows if row["status"] == "routed"]
    misrouted = [row for row in rows if row["status"] == "misrouted"]
    missed = [row for row in rows if row["status"] == "missed"]
    unmatched = [row for row in rows if row["unmatched"]]
    prefix_hits = [row for row in rows if row["prefix_hit"]]
    baseline_correct = [row for row in rows if baseline_category(row["value"]) == row["expected"]]
    baseline_misrouted = [
        dict(row, predicted=baseline_category(row["value"]))
        for row in rows if baseline_category(row["value"]) != row["expected"]
    ]
    groups: dict[str, dict] = {}
    for row in rows:
        group = groups.setdefault(row["group"], {"total": 0, "routed": 0, "misrouted": 0, "missed": 0})
        group["total"] += 1
        group[row["status"]] += 1

    return {
        "source": str(src),
        "total": total,
        "routed": len(routed),
        "bucket_accuracy": round(len(routed) / total, 4) if total else 0.0,
        "baseline_routed": len(baseline_correct),
        "baseline_accuracy": round(len(baseline_correct) / total, 4) if total else 0.0,
        "baseline_misrouted_list": baseline_misrouted,
        "prefix_match_rate": round(len(prefix_hits) / total, 4) if total else 0.0,
        "prefix_hits": len(prefix_hits),
        "misrouted": len(misrouted),
        "missed": len(missed),
        "unmatched": len(unmatched),
        "groups": groups,
        "rows": rows,
        "misrouted_list": misrouted,
        "unmatched_list": unmatched,
        "missed_list": missed,
        "runtime_unmatched": list(runtime_unmatched.values()),
    }


def write_outputs(result: dict, name: str) -> tuple[Path, Path, Path]:
    data_dir = ROOT / "datasets" / "ner"
    docs_dir = ROOT / "docs"
    data_dir.mkdir(parents=True, exist_ok=True)
    docs_dir.mkdir(parents=True, exist_ok=True)

    json_path = data_dir / f"code_route_replay_{name}.json"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    feedback_path = data_dir / f"code_route_feedback_{name}.jsonl"
    with feedback_path.open("w", encoding="utf-8") as fh:
        for row in result["rows"]:
            confirmed = row["status"] == "routed"
            record = {
                "domain": "medical_registration",
                "text": row["value"],
                "spans": [{
                    "start": 0,
                    "end": len(row["value"]),
                    "label": row["expected"],
                    "entity": row["value"],
                }],
                "review_status": "confirmed" if confirmed else "pending",
                "source": "code_route_replay",
                "route": "+".join(row["routes"]),
                "predicted": row["predicted"],
                "note": "" if confirmed else "前缀未命中/桶位不一致，待人工复核后回流",
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        for item in result.get("runtime_unmatched", []):
            record = {
                "domain": "medical_registration",
                "text": item["value"],
                "spans": [{
                    "start": 0,
                    "end": len(item["value"]),
                    "label": item["category"],
                    "entity": item["value"],
                }],
                "review_status": "pending",
                "source": "code_route_replay",
                "route": item["route"],
                "predicted": item["category"],
                "note": "前缀未命中，运行期保守遮蔽为 CODE，待人工复核",
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    md = [
        f"# 编号前缀路由回放 · {name}",
        "",
        f"- 样本：`{result['source']}`",
        f"- 目标编号：**{result['total']}** 个（去重）",
        f"- 桶位正确率：**{result['bucket_accuracy'] * 100:.1f}%**（{result['routed']}/{result['total']}）"
        f"；修复前口径 **{result['baseline_accuracy'] * 100:.1f}%**（{result['baseline_routed']}/{result['total']}）",
        f"- 前缀命中率：**{result['prefix_match_rate'] * 100:.1f}%**（{result['prefix_hits']}/{result['total']}）",
        f"- 误路由：{result['misrouted']}；漏检：{result['missed']}；未匹配兜底：{result['unmatched']}",
        "",
        "## 分组统计",
        "",
        "| 分组 | 总数 | 正确 | 误路由 | 漏检 |",
        "|---|---|---|---|---|",
    ]
    for group, stat in result["groups"].items():
        md.append(f"| {group} | {stat['total']} | {stat['routed']} | {stat['misrouted']} | {stat['missed']} |")

    def section(title: str, items: list[dict]) -> None:
        md.extend(["", f"## {title}", ""])
        if not items:
            md.append("无。")
            return
        md.extend(["| 编号 | 分组 | 期望桶 | 实际桶 | 路由 |", "|---|---|---|---|---|"])
        for row in items:
            md.append(
                f"| `{row['value']}` | {row['group']} | {row['expected']} | "
                f"{row['predicted'] or '—'} | {'+'.join(row['routes']) or '—'} |")

    section("误路由清单（当前版本）", result["misrouted_list"])
    baseline_rows = [
        dict(row, routes=["无（旧版直落 CODE）"])
        for row in result.get("baseline_misrouted_list", [])
    ]
    section("修复前误路由清单（基线，已由前缀路由纠正）", baseline_rows)
    section("未匹配兜底清单（台账 22 条口径）", result["unmatched_list"])
    runtime_rows = [
        {
            "value": item["value"],
            "group": "运行期",
            "expected": "—",
            "predicted": item["category"],
            "routes": [item["route"]],
        }
        for item in result.get("runtime_unmatched", [])
    ]
    section("运行期未匹配兜底（全文档，CODE 中置信 + route=unmatched）", runtime_rows)
    section("漏检清单", result["missed_list"])
    md.extend(["", "## 明细", "", "| 编号 | 分组 | 期望桶 | 实际桶 | 状态 | 前缀命中 |", "|---|---|---|---|---|---|"])
    for row in result["rows"]:
        md.append(
            f"| `{row['value']}` | {row['group']} | {row['expected']} | {row['predicted'] or '—'} | "
            f"{row['status']} | {'是' if row['prefix_hit'] else '否'} |")

    md_path = docs_dir / f"CODE_ROUTE_REPLAY_{name}.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    return json_path, md_path, feedback_path


def main() -> None:
    parser = argparse.ArgumentParser(description="编号前缀路由回放")
    parser.add_argument("src", help="样本 docx 路径")
    parser.add_argument("--name", default="", help="产出文件后缀，默认取样本文件名")
    args = parser.parse_args()
    src = Path(args.src).expanduser()
    if not src.exists():
        raise SystemExit(f"样本不存在：{src}")
    name = args.name or re.sub(r"[^\w-]+", "_", src.stem)
    result = replay(src)
    json_path, md_path, feedback_path = write_outputs(result, name)
    print(json.dumps({
        "total": result["total"],
        "bucket_accuracy": result["bucket_accuracy"],
        "prefix_match_rate": result["prefix_match_rate"],
        "misrouted": result["misrouted"],
        "missed": result["missed"],
        "unmatched": result["unmatched"],
        "json": str(json_path),
        "markdown": str(md_path),
        "feedback": str(feedback_path),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
