#!/usr/bin/env python3
"""Golden 回归：读取 datasets/golden/*.jsonl 用例，逐条跑 detect() 断言命中。

用法：
  python tools/golden_regression.py                # 跑全部 golden 文件
  python tools/golden_regression.py --domain legal # 只跑指定领域

golden JSONL 每行格式：
  {"text": "...", "expect": [{"category": "PERSON", "text": "林知夏"}],
   "reject": [{"category": "AMOUNT", "text": "6.2%"}]}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
GOLDEN_DIR = BASE / "datasets" / "golden"


def load_golden(domain: str | None = None) -> list[dict]:
    cases: list[dict] = []
    for path in sorted(GOLDEN_DIR.glob("*.jsonl")):
        if domain and path.stem != domain:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                cases.append({"domain": path.stem, **json.loads(line)})
    return cases


def run_case(case: dict, use_smart: bool = False) -> tuple[bool, list[str]]:
    from redactor import detect

    text = case.get("text", "")
    hits = detect(text, use_smart=use_smart)
    actual = {(h.category, h.text) for h in hits}
    errors: list[str] = []

    for exp in case.get("expect", []):
        key = (exp["category"], exp["text"])
        if key not in actual:
            errors.append(f"MISS: {exp['category']} '{exp['text']}'")
    for rej in case.get("reject", []):
        key = (rej["category"], rej["text"])
        if key in actual:
            errors.append(f"FALSE_POSITIVE: {rej['category']} '{rej['text']}'")
    return len(errors) == 0, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Golden regression for NER detection")
    parser.add_argument("--domain", help="Only run golden files matching this domain")
    parser.add_argument("--smart", action="store_true", help="Enable smart NER (slower)")
    args = parser.parse_args()

    cases = load_golden(args.domain)
    if not cases:
        print("No golden cases found. Add JSONL files to datasets/golden/.")
        return 0

    passed = failed = 0
    for i, case in enumerate(cases, 1):
        ok, errors = run_case(case, use_smart=args.smart)
        if ok:
            passed += 1
        else:
            failed += 1
            print(f"FAIL [{case['domain']}] case {i}:")
            for err in errors:
                print(f"  {err}")
            print(f"  text: {case.get('text', '')[:80]}...")

    total = passed + failed
    print(f"\n{'='*40}")
    print(f"Golden regression: {passed}/{total} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
