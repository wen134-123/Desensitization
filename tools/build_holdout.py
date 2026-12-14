#!/usr/bin/env python3
"""从训练池中按实体分组划出一次性留出集（holdout），训练侧完全不可见。

留出集是发版门禁的评测基准：一旦生成就进版本库，永不回流训练，
也永不参与调参。需要更新时显式重跑并提交，随版本记录。

用法：
    python tools/build_holdout.py --ratio 0.15
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.ner_training_data import group_buckets, load_jsonl, sample_entity_keys

DATASET_DIR = ROOT / "datasets" / "ner"
DEFAULT_SOURCES = ("seed_core.jsonl", "synthetic.jsonl", "targeted.jsonl", "hard_negatives.jsonl")
PLACEHOLDER_MARKS = ("某某", "某公司", "某集团", "某单位")
HARD_NEG_KEYWORDS = ("法》第", "条之规定", "车牌", "型号", "规格", "编号", "目标公司",
                     "担保公司", "研究院", "采购中心", "商行", "配套部", "经销部")


def main() -> None:
    parser = argparse.ArgumentParser(description="构建留出评估集")
    parser.add_argument("--ratio", type=float, default=0.15)
    parser.add_argument("--min-per-domain", type=int, default=120)
    parser.add_argument("--min-negatives", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--out", type=Path, default=DATASET_DIR / "holdout.jsonl")
    parser.add_argument("--sources", nargs="+", default=list(DEFAULT_SOURCES))
    args = parser.parse_args()

    pool: list[dict] = []
    dropped_placeholder = 0
    seen_texts: set[str] = set()
    for name in args.sources:
        path = DATASET_DIR / name
        rows = load_jsonl(path)
        for row in rows:
            text = str(row.get("text") or "")
            if not text or text in seen_texts:
                continue
            if any(mark in text for mark in PLACEHOLDER_MARKS):
                dropped_placeholder += 1
                continue
            spans = row.get("spans") or []
            if any(not isinstance(span, dict) or "start" not in span for span in spans):
                continue
            seen_texts.add(text)
            pool.append({"domain": row.get("domain") or "bidding_finance", "text": text,
                         "spans": spans,
                         "hard_negative_reason": row.get("hard_negative_reason") or "",
                         "source": f"holdout:{name}"})

    by_domain: dict[str, list[dict]] = defaultdict(list)
    for row in pool:
        by_domain[row["domain"]].append(row)

    rng = random.Random(args.seed)
    # 全局按实体连通分量分组：同一实体不能既在留出集又在训练池
    buckets = group_buckets(pool)
    rng.shuffle(buckets)
    targets = {domain: max(args.min_per_domain, round(len(rows) * args.ratio))
               for domain, rows in by_domain.items()}
    counts: dict[str, int] = defaultdict(int)
    selected: list[dict] = []
    for bucket in buckets:
        domain_of = [row["domain"] for row in bucket]
        if not any(counts[domain] < targets[domain] for domain in domain_of):
            continue
        if any(counts[domain] + len(bucket) > targets[domain] * 2 for domain in domain_of):
            continue
        selected.extend(bucket)
        for domain in domain_of:
            counts[domain] += 1

    selected.sort(key=lambda item: (item["domain"], item["text"]))
    # 难负例切片：车牌、规格、法条、泛指主体等易混句式只进留出集，撑住 precision 结论
    chosen = {row["text"] for row in selected}
    negatives = [row for row in pool if not row["spans"] and row["text"] not in chosen]
    negatives.sort(key=lambda row: (-sum(1 for word in HARD_NEG_KEYWORDS if word in row["text"]),
                                    0 if row["source"].endswith("hard_negatives.jsonl") else 1,
                                    row["text"]))
    need = max(0, args.min_negatives - sum(1 for row in selected if not row["spans"]))
    for row in negatives[:need]:
        selected.append(row)
    selected.sort(key=lambda item: (item["domain"], item["text"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as stream:
        for row in selected:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    domains = defaultdict(int)
    positives = 0
    for row in selected:
        domains[row["domain"]] += 1
        if row["spans"]:
            positives += 1
    print(f"池子 {len(pool)} 条（丢弃占位符 {dropped_placeholder} 条），留出 {len(selected)} 条 → {args.out}")
    print(f"正例 {positives} / 负例 {len(selected) - positives}")
    for domain in sorted(domains):
        print(f"  {domain}: {domains[domain]}")


if __name__ == "__main__":
    main()
