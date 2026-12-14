#!/usr/bin/env python3
"""Validate BidRedact NER JSONL samples."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from redactor import CATEGORIES

ALLOWED_LABELS = set(CATEGORIES)
ALLOWED_DOMAINS = {
    "bidding_finance", "legal", "finance_audit", "trade_cross_border",
    "medical_health", "hr_organization", "intellectual_property", "government_it",
}


def validate_file(path: Path) -> tuple[int, list[str]]:
    errors: list[str] = []
    count = 0
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            count += 1
            try:
                sample = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"{path.name}:{line_number}: invalid JSON ({exc})")
                continue

            text = sample.get("text", "")
            if not text:
                errors.append(f"{path.name}:{line_number}: missing text")
            if sample.get("domain") not in ALLOWED_DOMAINS:
                errors.append(f"{path.name}:{line_number}: invalid domain")
            if sample.get("review_status") != "confirmed":
                errors.append(f"{path.name}:{line_number}: sample is not confirmed")

            spans = sample.get("spans", [])
            if not spans and not sample.get("hard_negative_reason"):
                errors.append(f"{path.name}:{line_number}: negative sample needs a reason")
            previous_end = 0
            for index, span in enumerate(sorted(spans, key=lambda item: item.get("start", -1))):
                start = span.get("start", -1)
                end = span.get("end", -1)
                label = span.get("label")
                entity = span.get("entity", "")
                if label not in ALLOWED_LABELS:
                    errors.append(f"{path.name}:{line_number}: invalid label {label}")
                if start < previous_end or end <= start or end > len(text):
                    errors.append(f"{path.name}:{line_number}: invalid span bounds [{start},{end})")
                elif text[start:end] != entity:
                    errors.append(
                        f"{path.name}:{line_number}: span mismatch "
                        f"expected={text[start:end]!r}, entity={entity!r}"
                    )
                previous_end = max(previous_end, end)
    return count, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*", type=Path, help="JSONL files; defaults to seed_core.jsonl")
    args = parser.parse_args()
    files = args.files or [ROOT / "seed_core.jsonl"]
    total = 0
    all_errors: list[str] = []
    for path in files:
        if not path.exists():
            all_errors.append(f"file not found: {path}")
            continue
        count, errors = validate_file(path)
        total += count
        all_errors.extend(errors)
        print(f"{path}: {count} samples")
    if all_errors:
        print("\n".join(all_errors), file=__import__("sys").stderr)
        print(f"FAILED: {len(all_errors)} errors", file=__import__("sys").stderr)
        return 1
    print(f"OK: {total} samples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
