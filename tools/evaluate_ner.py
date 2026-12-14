#!/usr/bin/env python3
"""Evaluate NER candidates on reviewed feedback and optional regression cases."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ner_backend import OnnxNer
from ner_filters import filter_hits
from redactor import CATEGORIES as CATEGORY_DEFINITIONS
from tools.release_gate import group_discrepancies  # noqa: E402  复用门禁侧的分组口径

CATEGORIES = tuple(CATEGORY_DEFINITIONS)


def load_feedback() -> list[dict]:
    roots = [ROOT / "datasets" / "ner" / "raw_feedback"]
    roots.append(Path.home() / "Library" / "Application Support" / "BidRedact" / "datasets" / "ner" / "raw_feedback")
    seen: dict[tuple[str, str], dict] = {}
    for root in roots:
        for path in sorted(root.glob("*/*.jsonl")):
            for line in path.open(encoding="utf-8"):
                if not line.strip():
                    continue
                sample = json.loads(line)
                if sample.get("review_status") == "confirmed":
                    seen.setdefault((sample["domain"], sample["text"]), sample)
    return list(seen.values())


def load_cases(path: Path) -> list[dict]:
    if not path.exists():
        return []
    cases = []
    for line in path.open(encoding="utf-8"):
        if line.strip():
            cases.append(json.loads(line))
    return cases


def add_metrics(bucket: dict, gold: set, predicted: set, category: str) -> None:
    category_gold = {item for item in gold if item[2] == category}
    category_predicted = {item for item in predicted if item[2] == category}
    bucket[category]["tp"] += len(category_gold & category_predicted)
    bucket[category]["fp"] += len(category_predicted - category_gold)
    bucket[category]["fn"] += len(category_gold - category_predicted)


def summarize(bucket: dict) -> list[dict]:
    rows = []
    for category in CATEGORIES:
        counts = bucket[category]
        precision = counts["tp"] / (counts["tp"] + counts["fp"]) if counts["tp"] + counts["fp"] else 0
        recall = counts["tp"] / (counts["tp"] + counts["fn"]) if counts["tp"] + counts["fn"] else 0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
        rows.append({"category": category, "precision": precision, "recall": recall, "f1": f1, **counts})
    return rows


def evaluate(model: OnnxNer, samples: list[dict], mode: str = "filtered") -> dict:
    bucket: dict = {category: defaultdict(int) for category in CATEGORIES}
    false_positives = []
    false_negatives = []
    for sample in samples:
        text = sample["text"]
        gold = {
            (int(span["start"]), int(span["end"]), span["label"]): span.get("entity", text[span["start"]:span["end"]])
            for span in sample.get("spans", [])
        }
        raw_hits = model.detect(text)
        hits = filter_hits(text, raw_hits) if mode == "filtered" else raw_hits
        predicted = {
            (hit["start"], hit["end"], hit["category"]): hit["text"]
            for hit in hits
        }
        for category in CATEGORIES:
            add_metrics(bucket, set(gold), set(predicted), category)
        for key, value in predicted.items():
            if key not in gold:
                false_positives.append({"text": text, "prediction": value, "category": key[2]})
        for key, value in gold.items():
            if key not in predicted:
                false_negatives.append({"text": text, "expected": value, "category": key[2]})
    return {
        "metrics": summarize(bucket),
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "fp_breakdown": group_discrepancies(false_positives),
        "fn_breakdown": group_discrepancies(false_negatives),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=ROOT / "models" / "ner")
    parser.add_argument("--cases", type=Path, default=ROOT / "datasets" / "ner" / "regression_cases.jsonl")
    parser.add_argument("--dataset", type=Path, help="评测集 JSONL；默认 datasets/ner/holdout.jsonl（留出集，训练侧不可见）")
    parser.add_argument("--include-feedback", action="store_true", help="Also evaluate reviewed feedback snippets")
    parser.add_argument("--mode", choices=("filtered", "raw"), default="filtered", help="filtered=完整管道；raw=模型裸输出")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--output", type=Path, help="Write the JSON report here")
    args = parser.parse_args()

    samples: list[dict] = []
    if args.include_feedback:
        samples.extend(load_feedback())
    if args.dataset:
        samples.extend(load_cases(args.dataset))
    samples.extend(load_cases(args.cases))
    seen = {(sample["domain"], sample["text"]): sample for sample in samples}
    unique_samples = list(seen.values())
    if args.limit:
        unique_samples = unique_samples[: args.limit]

    if not unique_samples:
        raise SystemExit("No evaluation samples found; pass --dataset or --cases")

    report = {"sample_count": len(unique_samples), "mode": args.mode, "models": {}}
    for name, model_dir in (("baseline", args.baseline), ("candidate", args.candidate)):
        model = OnnxNer(model_dir)
        report["models"][name] = evaluate(model, unique_samples, args.mode)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report["models"]["baseline"]["metrics"], ensure_ascii=False, indent=2))
    print(json.dumps(report["models"]["candidate"]["metrics"], ensure_ascii=False, indent=2))
    print(f"baseline_false_positives={len(report['models']['baseline']['false_positives'])}")
    print(f"candidate_false_positives={len(report['models']['candidate']['false_positives'])}")
    for name in ("baseline", "candidate"):
        fp = report["models"][name]["fp_breakdown"]
        print(f"{name}_fp_key_ner={fp['key_ner_count']} {name}_fp_rule_layer={fp['rule_layer_count']} "
              f"by_category={fp['by_category']}")


if __name__ == "__main__":
    main()
