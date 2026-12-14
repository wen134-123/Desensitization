#!/usr/bin/env python3
"""Regression checks for the NER feedback-to-training normalizer."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from redactor import CATEGORIES
from tools.ner_training_data import build_training_samples, normalize_feedback_sample



def test_rejected_feedback_becomes_narrow_negative() -> None:
    sample = {
        "domain": "bidding_finance",
        "review_status": "confirmed",
        "text": "项目报价满足招标文件要求。",
        "marked_context": "项目报价⟦满足⟧招标文件要求。",
        "spans": [],
        "model_hit": {"status": "reject"},
    }
    normalized = normalize_feedback_sample(sample)
    assert normalized and normalized["spans"] == []
    assert normalized["negative_spans"][0]["entity"] == "满足"

    records = build_training_samples([sample], [], negative_window_radius=4)
    assert len(records) == 1
    assert records[0]["text"] == "项目报价满足招标文件"
    assert records[0]["spans"] == []


def test_positive_feedback_is_preserved() -> None:
    sample = {
        "domain": "bidding_finance",
        "review_status": "confirmed",
        "text": "项目负责人张三负责实施。",
        "marked_context": "项目负责人⟦张三⟧负责实施。",
        "spans": [{"start": 5, "end": 7, "label": "PERSON", "entity": "张三", "decision": "accept"}],
        "model_hit": {"status": "accept"},
    }
    records = build_training_samples([sample], [], negative_window_radius=4)
    assert len(records) == 1
    assert records[0]["spans"] == sample["spans"]


def test_boundary_correction_keeps_positive_and_ignores_overreach() -> None:
    hard_negative = {
        "domain": "bidding_finance",
        "review_status": "confirmed",
        "text": "完成后神佳米公司应继续履行义务。",
        "spans": [{"start": 3, "end": 8, "label": "COMPANY", "entity": "神佳米公司"}],
        "negative_spans": [{"start": 0, "end": 8, "label": "COMPANY", "entity": "完成后神佳米公司"}],
    }
    records = build_training_samples([], [hard_negative])
    assert len(records) == 1
    assert records[0]["spans"][0]["entity"] == "神佳米公司"


def test_plain_hard_negative_sentences_survive() -> None:
    """51 行 hard_negatives.jsonl 里 41 行只有 reason、无 spans/negative_spans——
    旧逻辑会静默丢弃它们；修复后必须全量进训练。"""
    plain = {
        "domain": "bidding_finance",
        "review_status": "confirmed",
        "source": "hard_negative",
        "text": "周末安排值班，不作为工期顺延依据。",
        "spans": [],
        "hard_negative_reason": "周末是时间词，不是PERSON",
    }
    records = build_training_samples([], [plain])
    assert len(records) == 1, "纯负例行（只有 reason）被丢弃了"
    assert records[0]["spans"] == []


def test_all_sensitive_categories_are_preserved() -> None:
    """官网 30 类实体必须全部进入训练归一化，不能在数据加载阶段被过滤。"""
    text = "；".join(f"实体{index}" for index in range(len(CATEGORIES)))
    spans = []
    cursor = 0
    labels = []
    for index, label in enumerate(CATEGORIES):
        entity = f"实体{index}"
        spans.append({
            "start": cursor,
            "end": cursor + len(entity),
            "label": label,
            "entity": entity,
            "decision": "accept",
        })
        labels.append(label)
        cursor += len(entity) + 1
    sample = {
        "domain": "bidding_finance",
        "review_status": "confirmed",
        "text": text,
        "spans": spans,
    }
    records = build_training_samples([sample], [])
    assert len(records) == 1
    assert [span["label"] for span in records[0]["spans"]] == labels
    assert len(labels) == 30


if __name__ == "__main__":
    test_rejected_feedback_becomes_narrow_negative()
    test_positive_feedback_is_preserved()
    test_boundary_correction_keeps_positive_and_ignores_overreach()
    test_plain_hard_negative_sentences_survive()
    test_all_sensitive_categories_are_preserved()
    print("NER training data checks passed")
