#!/usr/bin/env python3
"""训练前数据自检：入库/训练前跑一遍，任何硬错误都会以非 0 退出码阻断流程。

用法：
    python tools/validate_ner_jsonl.py datasets/ner/xxx.jsonl [...]
    python tools/validate_ner_jsonl.py --max-negative-ratio 0.30 datasets/ner/*.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import redactor

NER_CATEGORIES = set(redactor.CATEGORIES)
EVAL_NAME_HINTS = ("release_gate", "release-gate", "holdout", "regression", "recall_gate",
                   "golden", "rule_eval")
# 专项负例池：天然高负例占比，只查结构不查训练配比
NEGATIVE_POOL_HINTS = ("hard_negatives", "hard-negatives", "confusable")
# 缺口台账：schema 是 expected_category/current_error/status，不是训练样本
LEDGER_NAME_HINTS = ("known_gaps", "known-gaps")
DOMAINS = {
    "bidding_finance",
    "legal",
    "finance_audit",
    "trade_cross_border",
    "medical_health",
    "hr_organization",
    "intellectual_property",
    "government_it",
}


def load_rows(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append({"__line": number, **json.loads(line)})
            except json.JSONDecodeError as exc:
                rows.append({"__line": number, "__parse_error": str(exc)})
    return rows


def _validate_ledger(path: Path) -> dict:
    """缺口台账口径：只查 JSON 可用性与台账必填字段，不套训练样本 schema。"""
    rows = load_rows(path)
    errors: list[str] = []
    for row in rows:
        line = row.get("__line")
        if "__parse_error" in row:
            errors.append(f"第 {line} 行 JSON 解析失败：{row['__parse_error']}")
            continue
        if not isinstance(row.get("text"), str) or not str(row.get("text") or "").strip():
            errors.append(f"第 {line} 行缺少 text")
        for field in ("expected_category", "current_error", "layer", "status"):
            if not str(row.get(field) or "").strip():
                errors.append(f"第 {line} 行缺少台账字段 {field}")
    return {
        "file": str(path),
        "rows": len(rows),
        "positives": 0,
        "negatives": 0,
        "negative_ratio": 0.0,
        "entities": 0,
        "labels": {},
        "duplicated": 0,
        "entity_mismatch": 0,
        "missing_negative_reason": 0,
        "errors": errors,
        "warnings": [],
    }


def validate_file(path: Path, *, max_negative_ratio: float, warn_negative_ratio: float,
                  require_reason: bool, strict_entity: bool, kind: str = "train") -> dict:
    """kind=train 查训练配比纪律；eval/negpool 跳过配比；ledger 只查台账字段。"""
    if kind == "ledger":
        return _validate_ledger(path)
    rows = load_rows(path)
    errors: list[str] = []
    warnings: list[str] = []
    label_counter: Counter[str] = Counter()
    positives = negatives = 0
    positive_texts: set[str] = set()
    negative_texts: set[str] = set()
    seen: Counter[tuple[str, str]] = Counter()
    entity_mismatch = 0
    missing_reason = 0

    for row in rows:
        line = row.get("__line")
        if "__parse_error" in row:
            errors.append(f"第 {line} 行 JSON 解析失败：{row['__parse_error']}")
            continue
        text = row.get("text")
        domain = row.get("domain")
        spans = row.get("spans")
        if not isinstance(text, str) or not text.strip():
            errors.append(f"第 {line} 行缺少 text 或 text 为空")
            continue
        if domain not in DOMAINS:
            errors.append(f"第 {line} 行域不在白名单：{domain!r}")
        if spans is None:
            errors.append(f"第 {line} 行缺少 spans 字段（空数组也要显式给出）")
            continue
        if not isinstance(spans, list):
            errors.append(f"第 {line} 行 spans 不是数组")
            continue

        seen[(str(domain), text)] += 1
        span_errors, mismatches = _span_errors(text, spans, line)
        errors.extend(span_errors)
        entity_mismatch += mismatches
        if spans:
            positives += 1
            positive_texts.add(text)
            for span in spans:
                label_counter[str(span.get("label"))] += 1
        else:
            negatives += 1
            negative_texts.add(text)
            if not str(row.get("hard_negative_reason") or "").strip():
                missing_reason += 1

    if entity_mismatch:
        message = (f"{entity_mismatch} 个 span 的 entity 与 text 切片不一致"
                   f"（常见于 text 已脱敏、entity 仍保留原值）")
        (errors if strict_entity else warnings).append(message)
    if missing_reason:
        message = f"{missing_reason} 条负例缺少 hard_negative_reason 说明"
        (errors if (require_reason and kind == "train") else warnings).append(message)

    conflict = positive_texts & negative_texts
    if conflict:
        sample = "、".join(list(conflict)[:3])
        errors.append(f"存在正负例冲突（同一 text 既有实体又标注为负例）：{len(conflict)} 条，例如 {sample}")

    duplicated = sum(count - 1 for count in seen.values() if count > 1)
    if duplicated:
        warnings.append(f"文本级重复 {duplicated} 条（建议先做去重）")

    total = positives + negatives
    ratio = (negatives / total) if total else 0.0
    if kind in ("eval", "negpool"):
        # 评测集与专项负例池保留真实分布，不套训练配比纪律
        pass
    elif total and ratio > max_negative_ratio:
        errors.append(
            f"负例占比 {ratio:.1%} 超过上限 {max_negative_ratio:.0%}（正例 {positives} / 负例 {negatives}）"
        )
    elif total and ratio < warn_negative_ratio:
        warnings.append(f"负例占比仅 {ratio:.1%}，低于建议区间 {warn_negative_ratio:.0%} 起")

    return {
        "file": str(path),
        "rows": len(rows),
        "positives": positives,
        "negatives": negatives,
        "negative_ratio": round(ratio, 4),
        "entities": sum(label_counter.values()),
        "labels": dict(sorted(label_counter.items())),
        "duplicated": duplicated,
        "entity_mismatch": entity_mismatch,
        "missing_negative_reason": missing_reason,
        "errors": errors,
        "warnings": warnings,
    }


def _span_errors(text: str, spans: list, line: int | None, *, strict_entity: bool = False) -> tuple[list[str], int]:
    errors: list[str] = []
    mismatches = 0
    for index, span in enumerate(spans):
        prefix = f"第 {line} 行第 {index + 1} 个 span"
        if not isinstance(span, dict):
            errors.append(f"{prefix} 不是对象")
            continue
        label = span.get("label")
        if label not in NER_CATEGORIES:
            errors.append(f"{prefix} 标签不在 30 类内：{label!r}")
        try:
            start = int(span.get("start"))
            end = int(span.get("end"))
        except (TypeError, ValueError):
            errors.append(f"{prefix} start/end 不是整数")
            continue
        if start < 0 or end > len(text) or start >= end:
            errors.append(f"{prefix} 偏移越界：start={start} end={end} len={len(text)}")
            continue
        entity = span.get("entity")
        if entity is not None and str(entity) != text[start:end]:
            mismatches += 1
            if strict_entity:
                errors.append(f"{prefix} 偏移与实体不一致：{text[start:end]!r} != {entity!r}")
    return errors, mismatches


def resolve_kind(path: Path, kind: str) -> str:
    """auto 口径：评测集/负例池/台账按各自规则校验，其余按训练配比。"""
    if kind in ("train", "eval", "negpool", "ledger"):
        return kind
    stem = path.stem.lower()
    if any(hint in stem for hint in LEDGER_NAME_HINTS):
        return "ledger"
    if any(hint in stem for hint in NEGATIVE_POOL_HINTS):
        return "negpool"
    if stem.startswith("eval") or any(hint in stem for hint in EVAL_NAME_HINTS):
        return "eval"
    return "train"


def main() -> None:
    parser = argparse.ArgumentParser(description="训练前数据自检")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--kind", choices=("auto", "train", "eval", "negpool", "ledger"),
                        default="auto",
                        help="train 查训练配比；eval/negpool 跳过配比；ledger 只查缺口台账字段")
    parser.add_argument("--max-negative-ratio", type=float, default=0.30)
    parser.add_argument("--warn-negative-ratio", type=float, default=0.15)
    parser.add_argument("--require-negative-reason", action="store_true",
                        help="负例缺少 reason 直接判失败（默认仅警告）")
    parser.add_argument("--allow-entity-mismatch", action="store_true",
                        help="eval 集也允许 entity 与切片不一致（默认阻断）")
    parser.add_argument("--json", action="store_true", help="输出机器可读结果")
    args = parser.parse_args()

    results = []
    for path in args.files:
        kind = resolve_kind(path, args.kind)
        results.append(validate_file(
            path,
            max_negative_ratio=args.max_negative_ratio,
            warn_negative_ratio=args.warn_negative_ratio,
            require_reason=args.require_negative_reason,
            strict_entity=(kind in ("eval", "negpool")) and not args.allow_entity_mismatch,
            kind=kind,
        ))
        results[-1]["kind"] = kind
    failed = any(item["errors"] for item in results)

    if args.json:
        print(json.dumps({"passed": not failed, "files": results}, ensure_ascii=False, indent=2))
    else:
        for item in results:
            print(f"== {item['file']}（{item['kind']} 口径）")
            print(f"   样本 {item['rows']} 条：正例 {item['positives']} / 负例 {item['negatives']}"
                  f"（负例占比 {item['negative_ratio']:.1%}），实体 {item['entities']} 个")
            if item["labels"]:
                print("   标签分布：" + "，".join(f"{k} {v}" for k, v in item["labels"].items()))
            for warning in item["warnings"]:
                print(f"   [警告] {warning}")
            for error in item["errors"]:
                print(f"   [错误] {error}")
        print("结论：" + ("未通过" if failed else "通过"))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
