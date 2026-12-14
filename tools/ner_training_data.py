#!/usr/bin/env python3
"""Normalize BidRedact review feedback into positive and negative NER samples."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Iterable

from redactor import CATEGORIES as CATEGORY_DEFINITIONS

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = set(CATEGORY_DEFINITIONS)
FEEDBACK_STATUSES = {"confirmed", "removed", "edited"}
NEGATIVE_DECISIONS = {"reject", "removed", "rejected"}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for line in path.open(encoding="utf-8"):
        if line.strip():
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
    return rows


def sample_entity_keys(sample: dict) -> list[str]:
    """原子分组键：每个实体值单独成键，负例按模板骨架成键。"""
    text = sample["text"]
    spans = sample.get("spans") or []
    if not spans:
        skeleton = re.sub(r"[0-9A-Za-z]", "#", text)[:24]
        return [f"neg:{skeleton}:{len(text) // 20}"]
    keys = []
    for span in spans:
        entity = span.get("entity") or text[int(span["start"]):int(span["end"])]
        keys.append(f"ent:{entity}")
    return sorted(set(keys))


def group_buckets(samples: list[dict]) -> list[list[dict]]:
    """按实体连通分量分组：共享任一实体的样本必进同一侧，杜绝跨组泄漏。"""
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    keys_of: list[list[str]] = []
    for sample in samples:
        keys = sample_entity_keys(sample)
        keys_of.append(keys)
        for key in keys[1:]:
            union(keys[0], key)

    buckets: dict[str, list[dict]] = {}
    for sample, keys in zip(samples, keys_of):
        buckets.setdefault(find(keys[0]), []).append(sample)
    return list(buckets.values())


def group_key(sample: dict) -> str:
    """防泄漏分组键：实体值相同的样本归入同一组，负例按模板骨架归组。"""
    text = sample["text"]
    spans = sample.get("spans") or []
    if spans:
        values = []
        for span in spans:
            entity = span.get("entity") or text[int(span["start"]):int(span["end"])]
            values.append(str(entity))
        return "pos:" + "|".join(sorted(set(values)))
    skeleton = re.sub(r"[0-9A-Za-z]", "#", text)[:24]
    return f"neg:{skeleton}:{len(text) // 20}"


def _valid_span(span: dict, text_length: int) -> bool:
    try:
        start = int(span.get("start", -1))
        end = int(span.get("end", -1))
    except (TypeError, ValueError):
        return False
    return 0 <= start < end <= text_length and span.get("label") in CATEGORIES


def _marked_span(marked_context: str, text: str) -> dict | None:
    start_marker = marked_context.find("⟦")
    if start_marker < 0:
        return None
    end_marker = marked_context.find("⟧", start_marker + 1)
    if end_marker < start_marker + 1:
        return None
    entity = marked_context[start_marker + 1:end_marker]
    start = text.find(entity)
    if start < 0:
        return None
    return {"start": start, "end": start + len(entity), "entity": entity}


def normalize_feedback_sample(sample: dict) -> dict | None:
    """Turn one review row into an unambiguous positive/boundary/negative record.

    Older exports use ``review_status=confirmed`` for both accepted and rejected
    rows. Rejected rows keep the hit in ``marked_context`` but leave ``spans``
    empty, so the rejected span must be recovered from the markers.
    """
    text = str(sample.get("text") or "")
    if not text:
        return None
    status = str(sample.get("review_status") or "").strip().lower()
    if status not in FEEDBACK_STATUSES:
        return None

    normalized = copy.deepcopy(sample)
    normalized["text"] = text
    explicit_spans = [span for span in sample.get("spans") or [] if _valid_span(span, len(text))]
    positive_spans: list[dict] = []
    negative_spans: list[dict] = []

    for span in explicit_spans:
        decision = str(span.get("decision") or "").lower()
        if decision in NEGATIVE_DECISIONS:
            negative_spans.append(span)
        else:
            positive_spans.append(span)

    removed = status == "removed" or str(sample.get("decision") or "").lower() in NEGATIVE_DECISIONS
    rejected_hit = str((sample.get("model_hit") or {}).get("status") or "").lower() == "reject"
    marked = _marked_span(str(sample.get("marked_context") or ""), text)
    if not explicit_spans and (removed or rejected_hit or marked or sample.get("hard_negative_reason")):
        if marked:
            negative_spans.append(marked)

    if status == "edited" and not positive_spans and not negative_spans:
        return None
    if status == "removed" and marked and not negative_spans:
        negative_spans.append(marked)

    normalized["spans"] = positive_spans
    normalized["negative_spans"] = negative_spans
    if negative_spans and not normalized.get("hard_negative_reason"):
        normalized["hard_negative_reason"] = "人工复核判定为误识别"
    return normalized


def _negative_window(sample: dict, span: dict, radius: int) -> dict | None:
    text = str(sample.get("text") or "")
    try:
        start = max(0, int(span["start"]))
        end = min(len(text), int(span["end"]))
    except (KeyError, TypeError, ValueError):
        return None
    if start >= end:
        return None
    window_start = max(0, start - max(0, radius))
    window_end = min(len(text), end + max(0, radius))
    entity_start = start - window_start
    entity_end = end - window_start
    window_text = text[window_start:window_end]
    return {
        "domain": sample.get("domain", "bidding_finance"),
        "text": window_text,
        "review_status": "confirmed",
        "source": sample.get("source", "human_review") + "_hard_negative_window",
        "spans": [],
        "negative_spans": [{
            "start": entity_start,
            "end": entity_end,
            "label": span.get("label"),
            "entity": window_text[entity_start:entity_end],
        }],
        "hard_negative_reason": sample.get("hard_negative_reason") or "人工复核判定为误识别",
    }


def _dedupe(samples: Iterable[dict]) -> list[dict]:
    result: dict[tuple[str, str], dict] = {}
    for sample in samples:
        key = (str(sample.get("domain") or ""), str(sample.get("text") or ""))
        previous = result.get(key)
        if previous is None:
            result[key] = sample
            continue
        previous_positive = bool(previous.get("spans"))
        current_positive = bool(sample.get("spans"))
        if current_positive and not previous_positive:
            result[key] = sample
    return list(result.values())


def build_training_samples(
    feedback_samples: Iterable[dict],
    hard_negatives: Iterable[dict],
    negative_window_radius: int = 20,
) -> list[dict]:
    """Create positive records plus narrow hard-negative windows.

    Narrow windows reduce the chance that an unannotated correct entity in a
    longer rejected context is accidentally taught as ``O``.
    """
    normalized_feedback: list[dict] = []
    for sample in feedback_samples:
        normalized = normalize_feedback_sample(sample)
        if normalized:
            normalized_feedback.append(normalized)

    normalized_hard_negatives: list[dict] = []
    for sample in hard_negatives:
        text = str(sample.get("text") or "")
        if not text:
            continue
        normalized = copy.deepcopy(sample)
        normalized["spans"] = [span for span in sample.get("spans") or [] if _valid_span(span, len(text))]
        normalized["negative_spans"] = [
            span for span in sample.get("negative_spans") or [] if _valid_span(span, len(text))
        ]
        if normalized["spans"] or normalized["negative_spans"] or normalized.get("hard_negative_reason"):
            normalized_hard_negatives.append(normalized)

    training: list[dict] = []
    for sample in normalized_feedback:
        if sample.get("spans"):
            training.append(sample)
        elif sample.get("negative_spans"):
            for span in sample["negative_spans"]:
                window = _negative_window(sample, span, negative_window_radius)
                if window:
                    training.append(window)
        elif sample.get("hard_negative_reason"):
            training.append(sample)

    for sample in normalized_hard_negatives:
        if sample.get("spans"):
            training.append(sample)
        elif sample.get("negative_spans"):
            training.append(sample)
        elif sample.get("hard_negative_reason"):
            # 纯负例行（spans=[]、无 negative_spans、只有 reason）：
            # 整句全 O 也是有效训练信号（"周末安排值班…"里没有任何实体）
            training.append(sample)

    return _dedupe(training)


EVAL_FILE_HINTS = ("golden", "eval", "regression", "release_gate", "release-gate",
                   "holdout", "known_gaps", "rule_eval", "recall_gate")


def is_eval_file(path: Path) -> bool:
    """评测/门禁/回归文件不得当反馈训练样本；文件名命中即跳过。"""
    stem = path.stem.lower()
    return stem.startswith("eval") or any(hint in stem for hint in EVAL_FILE_HINTS)


def load_local_feedback() -> list[dict]:
    roots = [ROOT / "datasets" / "ner" / "raw_feedback"]
    user_root = Path.home() / "Library" / "Application Support" / "BidRedact" / "datasets" / "ner" / "raw_feedback"
    samples: list[dict] = []
    for root in roots:
        for path in sorted(root.rglob("*.jsonl")):
            if is_eval_file(path):
                print(f"警告：跳过评测集副本，不作为反馈训练：{path}")
                continue
            samples.extend(load_jsonl(path))
    if user_root.exists():
        for path in sorted(user_root.rglob("*.jsonl")):
            if is_eval_file(path):
                print(f"警告：跳过评测集副本，不作为反馈训练：{path}")
                continue
            samples.extend(load_jsonl(path))
    return samples
