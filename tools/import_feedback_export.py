#!/usr/bin/env python3
"""把云端反馈导出文件导入本地 NER 训练数据目录。

支持两种输入：
1. /api/v1/feedback/export.jsonl 或 .csv 的扁平记录；
2. /api/v1/feedback/export.training.jsonl 的训练格式记录（原样接收）。

导入后，tools/train_ner_from_feedback.py 会自动读取这些样本。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from redactor import CATEGORIES as CATEGORY_DEFINITIONS

DEFAULT_OUTPUT_DIR = ROOT / "datasets" / "ner" / "raw_feedback" / "imported"
CATEGORIES = set(CATEGORY_DEFINITIONS)


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [dict(row) for row in csv.DictReader(stream)]


def _read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            line = line.strip()
            if not line:
                continue
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
    return rows


def read_rows(path: Path) -> list[dict]:
    if path.suffix.lower() == ".csv":
        return _read_csv(path)
    return _read_jsonl(path)


def _expand_inputs(inputs: Iterable[str]) -> list[Path]:
    files: list[Path] = []
    for value in inputs:
        path = Path(value).expanduser()
        if path.is_dir():
            files.extend(sorted(path.glob("*.jsonl")))
            files.extend(sorted(path.glob("*.csv")))
        elif path.is_file():
            files.append(path)
        else:
            raise SystemExit(f"输入文件不存在：{path}")
    return files


def is_training_sample(row: dict) -> bool:
    return bool(row.get("text")) and ("marked_context" in row or "spans" in row)


def convert_export_row(row: dict, index: int) -> dict | None:
    category = str(row.get("category") or "").upper()
    decision = str(row.get("decision") or "").lower()
    entity = str(row.get("entity") or "").strip()
    context = str(row.get("context") or "")
    if category not in CATEGORIES or decision not in {"accept", "reject"} or not entity:
        return None
    if not context or entity.startswith("hash:"):
        return None

    start = context.find("⟦")
    end = context.find("⟧", start + 1) if start >= 0 else -1
    if start >= 0 and end > start + 1:
        marked_entity = context[start + 1:end]
        plain = context[:start] + marked_entity + context[end + 1:]
        span_start = start
        span_end = start + len(marked_entity)
        entity = marked_entity
    else:
        span_start = context.find(entity)
        if span_start < 0:
            return None
        plain = context
        span_end = span_start + len(entity)

    submission_id = str(row.get("submission_id") or "manual")
    return {
        "id": f"{submission_id}-{index:05d}",
        "version": "v1",
        "domain": str(row.get("domain") or "bidding_finance"),
        "doc_type": "cloud_feedback",
        "source": "cloud_feedback",
        "review_status": "confirmed",
        "text": plain,
        "marked_context": context,
        "context_before": span_start,
        "context_after": max(0, len(plain) - span_end),
        "spans": [] if decision != "accept" else [{
            "start": span_start,
            "end": span_end,
            "label": category,
            "entity": entity,
            "decision": decision,
            "reason": "云端复核确认",
        }],
        "hard_negative_reason": "云端复核判定为误识别" if decision != "accept" else None,
        "model_hit": {"status": decision},
        "created_at": str(row.get("submitted_at") or ""),
    }


def _dedupe(samples: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    result: list[dict] = []
    for sample in samples:
        spans = tuple(
            (span.get("start"), span.get("end"), span.get("label"))
            for span in sample.get("spans") or []
        )
        key = (sample.get("domain"), sample.get("text"), spans)
        if key in seen:
            continue
        seen.add(key)
        result.append(sample)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="导入云端反馈到 NER 训练数据目录")
    parser.add_argument("input", nargs="+", help="导出文件或目录（.jsonl / .csv）")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    files = _expand_inputs(args.input)
    if not files:
        raise SystemExit("没有找到可导入的文件")

    samples: list[dict] = []
    skipped = 0
    for path in files:
        for index, row in enumerate(read_rows(path), start=1):
            if is_training_sample(row):
                samples.append(row)
                continue
            sample = convert_export_row(row, index)
            if sample is None:
                skipped += 1
            else:
                samples.append(sample)

    samples = _dedupe(samples)
    if not samples:
        raise SystemExit(f"没有可导入的训练样本（跳过 {skipped} 条无上下文/哈希模式记录）")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    output_path = args.output_dir / f"feedback-cloud-{stamp}.jsonl"
    with output_path.open("w", encoding="utf-8") as stream:
        for sample in samples:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")

    print(f"导入样本：{len(samples)} 条")
    print(f"跳过记录：{skipped} 条（hash/result 模式或缺少上下文）")
    print(f"输出文件：{output_path}")
    print("下一步训练：")
    print(f"  .venv-build/bin/python tools/train_ner_from_feedback.py --epochs 3")


if __name__ == "__main__":
    main()
