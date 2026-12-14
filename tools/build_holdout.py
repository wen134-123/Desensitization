#!/usr/bin/env python3
"""从训练池中按实体分组划出一次性留出集（holdout），训练侧完全不可见。

留出集是发版门禁的评测基准：一旦生成就进版本库，永不回流训练，
也永不参与调参。需要更新时显式重跑并提交，随版本记录。

confusable_negatives.jsonl 属于「只进留出集」的难负例源：整体并入留出集，
既不参与分桶抽选，也不进训练源列表；训练侧由 exclude_eval_sets 按文本兜底。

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
# 只进留出集、永不进训练的难负例源：整体并入留出集，不参与分桶与负例填充基数
DEFAULT_EXCLUSIVE_SOURCES = ("confusable_negatives.jsonl",)
PLACEHOLDER_MARKS = ("某某", "某公司", "某集团", "某单位")
HARD_NEG_KEYWORDS = ("法》第", "条之规定", "车牌", "型号", "规格", "编号", "目标公司",
                     "担保公司", "研究院", "采购中心", "商行", "配套部", "经销部")


def load_rows(path: Path, source_tag: str, seen_texts: set[str]) -> tuple[list[dict], int]:
    """读取一个源文件并做文本去重与占位符过滤，返回 (行, 丢弃占位符数)。"""
    rows: list[dict] = []
    dropped = 0
    for row in load_jsonl(path):
        text = str(row.get("text") or "")
        if not text or text in seen_texts:
            continue
        if any(mark in text for mark in PLACEHOLDER_MARKS):
            dropped += 1
            continue
        spans = row.get("spans") or []
        if any(not isinstance(span, dict) or "start" not in span for span in spans):
            continue
        seen_texts.add(text)
        rows.append({"domain": row.get("domain") or "bidding_finance", "text": text,
                     "spans": spans,
                     "hard_negative_reason": row.get("hard_negative_reason") or "",
                     "source": source_tag})
    return rows, dropped


def main() -> None:
    parser = argparse.ArgumentParser(description="构建留出评估集")
    parser.add_argument("--ratio", type=float, default=0.15)
    parser.add_argument("--min-per-domain", type=int, default=120)
    parser.add_argument("--min-negatives", type=int, default=200)
    parser.add_argument("--min-negatives-per-domain", type=int, default=25,
                        help="每个域的负例下限（域级 precision 的最小样本保障）")
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--out", type=Path, default=DATASET_DIR / "holdout.jsonl")
    parser.add_argument("--sources", nargs="+", default=list(DEFAULT_SOURCES))
    parser.add_argument("--exclusive-sources", nargs="+", default=list(DEFAULT_EXCLUSIVE_SOURCES),
                        help="只进留出集的源文件（难负例），不参与分桶与负例填充基数")
    args = parser.parse_args()

    seen_texts: set[str] = set()
    pool: list[dict] = []
    dropped_placeholder = 0
    for name in args.sources:
        rows, dropped = load_rows(DATASET_DIR / name, f"holdout:{name}", seen_texts)
        dropped_placeholder += dropped
        pool.extend(rows)
    exclusive: list[dict] = []
    for name in args.exclusive_sources:
        rows, dropped = load_rows(DATASET_DIR / name, f"holdout:{name}", seen_texts)
        dropped_placeholder += dropped
        exclusive.extend(rows)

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
    # 难负例切片：按域配额补齐（域级 precision 需要最小样本量），关键词优先排序
    used = {row["text"] for row in selected}

    def neg_priority(row: dict) -> tuple:
        return (-sum(1 for word in HARD_NEG_KEYWORDS if word in row["text"]),
                0 if row["source"].endswith("hard_negatives.jsonl") else 1,
                row["text"])

    negatives_by_domain: dict[str, list[dict]] = defaultdict(list)
    for row in pool:
        if not row["spans"] and row["text"] not in used:
            negatives_by_domain[row["domain"]].append(row)
    for rows in negatives_by_domain.values():
        rows.sort(key=neg_priority)

    for domain, rows in negatives_by_domain.items():
        have = sum(1 for row in selected if row["domain"] == domain and not row["spans"])
        need = max(0, args.min_negatives_per_domain - have)
        for row in rows:
            if need <= 0:
                break
            if row["text"] in used:
                continue
            selected.append(row)
            used.add(row["text"])
            need -= 1

    # 总量下限兜底：域配额仍凑不够时继续按优先级补
    total_negatives = sum(1 for row in selected if not row["spans"])
    for rows in negatives_by_domain.values():
        for row in rows:
            if total_negatives >= args.min_negatives:
                break
            if row["text"] in used:
                continue
            selected.append(row)
            used.add(row["text"])
            total_negatives += 1

    # 只进留出集的难负例源：整体并入，不参与上面的分桶与配额计算
    exclusive_added = 0
    for row in exclusive:
        if row["text"] in used:
            continue
        selected.append(row)
        used.add(row["text"])
        exclusive_added += 1

    selected.sort(key=lambda item: (item["domain"], item["text"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as stream:
        for row in selected:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    domains = defaultdict(int)
    per_domain_neg: dict[str, int] = defaultdict(int)
    positives = 0
    for row in selected:
        domains[row["domain"]] += 1
        if row["spans"]:
            positives += 1
        else:
            per_domain_neg[row["domain"]] += 1
    print(f"池子 {len(pool)} 条 + 专属难负例 {len(exclusive)} 条"
          f"（丢弃占位符 {dropped_placeholder} 条），留出 {len(selected)} 条 → {args.out}")
    print(f"正例 {positives} / 负例 {len(selected) - positives}（专属难负例并入 {exclusive_added} 条）")
    for domain in sorted(domains):
        print(f"  {domain}: {domains[domain]}（负例 {per_domain_neg[domain]}）")


if __name__ == "__main__":
    main()
