#!/usr/bin/env python3
"""Run the BidRedact NER and structured-field release gate."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import redactor
from ner_backend import LABEL_MAP, OnnxNer
from ner_filters import filter_hits

NER_CATEGORIES = tuple(redactor.CATEGORIES)
EXPECTED_LABEL_COUNT = len(NER_CATEGORIES) * 4 + 1
DOMAINS = (
    "bidding_finance",
    "legal",
    "finance_audit",
    "trade_cross_border",
    "medical_health",
    "hr_organization",
    "intellectual_property",
    "government_it",
)
# 门禁只对这三类 NER 实体设硬门槛（Macro-F1 也只覆盖有 gold 正例支持的类别）；
# 其余类别属规则层兜底，holdout 未标注，其预测在本集上全部落成误报但不计入三类门禁。
KEY_NER_CATEGORIES = ("PERSON", "COMPANY", "ADDRESS")


def group_discrepancies(items: list[dict],
                        key_categories: tuple[str, ...] = KEY_NER_CATEGORIES) -> dict:
    """把误报/漏报按「关键 NER 三类」与「规则层兜底类」分组。

    holdout 只标注三类 NER 实体，模型却预测 30 类，VEHICLE/CODE/IDENTITY 等规则层
    类别在 holdout 上 gold 标 O、全部计为误报——它们不计入三类 Macro-F1 门禁，单列
    出来便于观察跨层输出，避免淹没真正的 NER 误报信号。
    """
    key = [it for it in items if it.get("category") in key_categories]
    rule = [it for it in items if it.get("category") not in key_categories]
    by_category: dict[str, int] = {}
    for it in items:
        by_category[it["category"]] = by_category.get(it["category"], 0) + 1
    return {
        "key_ner_count": len(key),
        "rule_layer_count": len(rule),
        "key_ner": key,
        "rule_layer": rule,
        "by_category": by_category,
    }


def metrics_for(expected: set, predicted: set, category: str) -> dict:
    """逐类 P/R/F1。键的最后一个元素是类别，前面可以带文本序号（规则层用）。"""
    category_expected = {item for item in expected if item[-1] == category}
    category_predicted = {item for item in predicted if item[-1] == category}
    tp = len(category_expected & category_predicted)
    fp = len(category_predicted - category_expected)
    fn = len(category_expected - category_predicted)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}


def macro_summary(metrics: dict) -> dict:
    """按"有正例支持的类别"计算 Macro-F1 与最差类别，避免空类别把均值拉偏。"""
    scored = {category: item for category, item in metrics.items() if (item.get("tp", 0) + item.get("fn", 0)) > 0}
    if not scored:
        return {"macro_f1": 0.0, "worst_category": "", "worst_f1": 0.0, "categories": 0}
    worst_category, worst_item = min(scored.items(), key=lambda pair: pair[1]["f1"])
    return {
        "macro_f1": sum(item["f1"] for item in scored.values()) / len(scored),
        "worst_category": worst_category,
        "worst_f1": worst_item["f1"],
        "categories": len(scored),
    }


def evaluate_cases(model_dir: Path, cases_path: Path, max_fp: int = 0, max_fn: int = 0) -> dict:
    """回归固定集：误报/漏报不超过阈值才通过。默认零容忍，训练 worker 可用 --max-regression-fp/fn 放宽。"""
    if not cases_path.exists():
        return {"enabled": False, "passed": True, "cases": 0, "false_positives": [], "false_negatives": []}
    rows = [json.loads(line) for line in cases_path.open(encoding="utf-8") if line.strip()]
    model = OnnxNer(model_dir)
    false_positives: list[dict] = []
    false_negatives: list[dict] = []
    for row in rows:
        text = row["text"]
        gold = {
            (int(span["start"]), int(span["end"]), span["label"]): span.get("entity", text[int(span["start"]):int(span["end"])])
            for span in row.get("spans", [])
        }
        predicted = {
            (hit["start"], hit["end"], hit["category"]): hit["text"]
            for hit in filter_hits(text, model.detect(text))
        }
        for key in sorted(set(predicted) - set(gold)):
            false_positives.append({"text": text, "category": key[2], "prediction": predicted[key]})
        for key in sorted(set(gold) - set(predicted)):
            false_negatives.append({"text": text, "category": key[2], "expected": gold[key]})
    return {
        "enabled": True,
        "passed": len(false_positives) <= max_fp and len(false_negatives) <= max_fn,
        "cases": len(rows),
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "max_fp": max_fp,
        "max_fn": max_fn,
    }


def evaluate_pipeline_cases(cases_path: Path, max_fp: int = 0, max_fn: int = 0,
                            max_type_confusions: int = 0,
                            enforced: bool = False) -> dict:
    """全链路（规则层 + NER + 过滤层）串类回归。

    evaluate_cases 只跑模型输出，看不到规则层的串类（金额判成信用代码、
    证照判成项目代号）——那些错误在它那里永远是 0。这里跑 redactor.detect()
    完整链路，并把「同一片段被判成另一个类别」单独记成 type_confusion，
    避免同片段的错类被 FP/FN 两条互相抵消后看不出根因。

    只统计用例文件里出现过的 gold 类别（in_scope）；跨层多输出的其他类别
    （例如 holdout 里未标注的 IDENTITY）单独计数，不进门槛。
    """
    if not cases_path.exists():
        return {"enabled": False, "passed": True, "enforced": enforced, "cases": 0,
                "in_scope": [], "false_positives": [], "false_negatives": [],
                "type_confusions": [], "confusion": [], "out_of_scope": {},
                "max_fp": max_fp, "max_fn": max_fn,
                "max_type_confusions": max_type_confusions}
    rows = [json.loads(line) for line in cases_path.open(encoding="utf-8") if line.strip()]
    in_scope = sorted({str(span["label"]) for row in rows for span in row.get("spans", [])})
    scope = set(in_scope) or set(NER_CATEGORIES)
    false_positives: list[dict] = []
    false_negatives: list[dict] = []
    type_confusions: list[dict] = []
    out_of_scope: dict[str, int] = {}
    confusion: dict[tuple[str, str], int] = {}

    for row in rows:
        text = row["text"]
        gold = {
            (int(span["start"]), int(span["end"]), str(span["label"])):
                span.get("entity", text[int(span["start"]):int(span["end"])])
            for span in row.get("spans", [])
        }
        predicted: dict[tuple[int, int, str], str] = {}
        for hit in redactor.detect(text):
            if hit.category not in scope:
                out_of_scope[hit.category] = out_of_scope.get(hit.category, 0) + 1
                continue
            predicted[(hit.start, hit.end, hit.category)] = hit.text

        gold_by_span = {(start, end): label for (start, end, label) in gold}
        predicted_by_span = {(start, end): label for (start, end, label) in predicted}
        confused_spans: set[tuple[int, int]] = set()
        for span, label in gold_by_span.items():
            other = predicted_by_span.get(span)
            if other and other != label:
                confused_spans.add(span)
                confusion[(label, other)] = confusion.get((label, other), 0) + 1
                type_confusions.append({
                    "text": text, "category": label, "predicted": other,
                    "entity": gold.get((*span, label), ""),
                })
        gold_left = {key: value for key, value in gold.items()
                     if (key[0], key[1]) not in confused_spans}
        predicted_left = {key: value for key, value in predicted.items()
                          if (key[0], key[1]) not in confused_spans}
        for key in sorted(set(predicted_left) - set(gold_left)):
            false_positives.append({"text": text, "category": key[2],
                                    "prediction": predicted_left[key]})
        for key in sorted(set(gold_left) - set(predicted_left)):
            false_negatives.append({"text": text, "category": key[2],
                                    "expected": gold_left[key]})

    passed = (len(false_positives) <= max_fp and len(false_negatives) <= max_fn
              and len(type_confusions) <= max_type_confusions)
    return {
        "enabled": True,
        "enforced": enforced,
        "passed": passed,
        "cases": len(rows),
        "in_scope": in_scope,
        "max_fp": max_fp,
        "max_fn": max_fn,
        "max_type_confusions": max_type_confusions,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "type_confusions": type_confusions,
        "confusion": [{"gold": gold, "predicted": pred, "count": count}
                      for (gold, pred), count in
                      sorted(confusion.items(), key=lambda kv: (-kv[1], kv[0]))],
        "out_of_scope": out_of_scope,
    }


def compare_with_baseline(current: dict, baseline: dict, key_categories: tuple[str, ...],
                          max_drop: float, enforced: bool = True) -> dict:
    """关键类不允许回退；基线为样本内分数时只告警，不阻断发版。"""
    if not baseline:
        return {"enabled": False, "passed": True, "drops": [], "enforced": False}
    drops = []
    for category in key_categories:
        before = float((baseline.get(category) or {}).get("f1") or 0.0)
        after = float((current.get(category) or {}).get("f1") or 0.0)
        if before and before - after > max_drop:
            drops.append({"category": category, "baseline_f1": before, "candidate_f1": after,
                          "drop": round(before - after, 4)})
    return {"enabled": True, "passed": not drops, "drops": drops, "max_drop": max_drop,
            "enforced": enforced}


def evaluate_rule_layer(path: Path) -> dict:
    """规则层逐类 P/R/F1（关闭 NER 只跑规则）：只报告，暂不纳入门禁。

    gold span 支持可选 layer 字段：layer=ner 表示该实体只有 NER 能抓，
    既不计入期望，也从预测里剔除同位置项，避免规则层被自己抓不到的实体拖低分数。
    逐行收集误报与漏报：精确匹配下边界差一个字会同时记一条误报和一条漏报，
    必须落到清单里才能分辨是不是同一个问题。
    """
    if not path.exists():
        return {"enabled": False, "categories": {}, "macro_f1": 0.0, "sample_count": 0,
                "false_positives": [], "false_negatives": []}
    rows = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
    expected: set = set()
    predicted: set = set()
    false_positives: list[dict] = []
    false_negatives: list[dict] = []
    for row_index, row in enumerate(rows):
        text = row["text"]
        row_expected: set = set()
        ner_only: set[tuple[int, int]] = set()
        for span in row.get("spans") or []:
            key = (row_index, int(span["start"]), int(span["end"]), str(span["label"]))
            if str(span.get("layer") or "rule").lower() == "ner":
                ner_only.add((key[1], key[2]))
                continue
            row_expected.add(key)
        row_predicted = {(row_index, hit.start, hit.end, hit.category)
                         for hit in redactor.detect(text, use_smart=False)}
        row_predicted = {key for key in row_predicted if (key[1], key[2]) not in ner_only}
        expected |= row_expected
        predicted |= row_predicted
        for key in sorted(row_predicted - row_expected):
            false_positives.append({"text": text, "category": key[3],
                                    "prediction": text[key[1]:key[2]]})
        for key in sorted(row_expected - row_predicted):
            false_negatives.append({"text": text, "category": key[3],
                                    "expected": text[key[1]:key[2]]})
    categories = sorted({item[-1] for item in expected} | {item[-1] for item in predicted})
    metrics = {category: metrics_for(expected, predicted, category) for category in categories}
    scored = [item["f1"] for item in metrics.values() if (item["tp"] + item["fn"]) > 0]
    return {
        "enabled": True,
        "sample_count": len(rows),
        "categories": metrics,
        "macro_f1": (sum(scored) / len(scored)) if scored else 0.0,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def validate_dataset(path: Path) -> dict:
    """评测集自检（eval 口径）：脏 span、非法标签、域外值一律阻断。"""
    from tools.validate_ner_jsonl import validate_file
    if not path.exists():
        return {"enabled": False, "passed": False, "errors": [f"评测集不存在：{path}"], "warnings": []}
    result = validate_file(path, max_negative_ratio=1.0, warn_negative_ratio=0.0,
                           require_reason=False, strict_entity=True, kind="eval")
    return {"enabled": True, "passed": not result["errors"],
            "errors": result["errors"][:10], "warnings": result["warnings"][:10],
            "rows": result["rows"], "placeholders": 0}


def build_structured_cases() -> list[dict]:
    id_body = "11010519491231002"
    idcard = id_body + redactor.idcard_check_digit(id_body)
    uscc_body = "91330100MA2ABCDEF"
    uscc = uscc_body + redactor.uscc_check_digit(uscc_body)
    bank_prefix = "622202020011234567"
    bank = bank_prefix + redactor.luhn_check_digit(bank_prefix)
    text = (
        f"联系人张伟，电话13812345678，身份证号{idcard}，开户账号{bank}，"
        "邮箱zhang.wei@example.com，地址北京市海淀区中关村大街27号，"
        "投标报价8,600,000元，项目编号YDJT-2026-TX-006，"
        f"统一社会信用代码{uscc}，护照E12345678。"
    )
    expected = []
    for value, category in (
        ("张伟", "PERSON"),
        ("13812345678", "PHONE"),
        (idcard, "IDCARD"),
        (bank, "BANK"),
        ("zhang.wei@example.com", "EMAIL"),
        ("北京市海淀区中关村大街27号", "ADDRESS"),
        ("8,600,000元", "AMOUNT"),
        ("YDJT-2026-TX-006", "CODE"),
        (uscc, "CREDITCODE"),
        ("E12345678", "IDENTITY"),
    ):
        start = text.find(value)
        if start < 0:
            raise RuntimeError(f"structured case value missing: {value}")
        expected.append({"start": start, "end": start + len(value), "label": category, "entity": value})
    return [{"domain": "structured_fields", "text": text, "spans": expected}]


def check_model_labels(model_dir: Path) -> tuple[bool, str]:
    """校验模型确实训练了 30 类：labels.json 必须覆盖全部类别且共 30×4+1 个 BMESO 标签。"""
    labels_path = model_dir / "labels.json"
    if not labels_path.exists():
        return False, "缺少 labels.json"
    try:
        labels = json.loads(labels_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "labels.json 无法解析"
    covered = set()
    for label in labels:
        _, _, kind = str(label).partition("-")
        category = LABEL_MAP.get(kind.upper())
        if category:
            covered.add(category)
    missing = sorted(set(NER_CATEGORIES) - covered)
    if missing:
        return False, f"缺少 {len(missing)} 类（如 {missing[0]}），标签数 {len(labels)}"
    return len(labels) == EXPECTED_LABEL_COUNT, f"{len(labels)} 个标签，覆盖 {len(covered)} 类"


def evaluate_ner(model_dir: Path, dataset_path: Path) -> dict:
    rows = [json.loads(line) for line in dataset_path.open(encoding="utf-8") if line.strip()]
    model = OnnxNer(model_dir)
    total = {category: defaultdict(int) for category in NER_CATEGORIES}
    domains = {domain: {category: defaultdict(int) for category in NER_CATEGORIES} for domain in DOMAINS}
    false_positives: list[dict] = []
    false_negatives: list[dict] = []

    for row in rows:
        text = row["text"]
        domain = row["domain"]
        gold = {
            (int(span["start"]), int(span["end"]), span["label"]): span.get("entity", text[int(span["start"]):int(span["end"])])
            for span in row.get("spans", [])
            if span.get("label") in NER_CATEGORIES
        }
        predicted = {
            (hit["start"], hit["end"], hit["category"]): hit["text"]
            for hit in filter_hits(text, model.detect(text))
            if hit["category"] in NER_CATEGORIES
        }
        for category in NER_CATEGORIES:
            metrics = metrics_for(set(gold), set(predicted), category)
            for key in ("tp", "fp", "fn"):
                total[category][key] += metrics[key]
                domains[domain][category][key] += metrics[key]
        for key in set(predicted) - set(gold):
            false_positives.append({"domain": domain, "text": text, "prediction": predicted[key], "category": key[2]})
        for key in set(gold) - set(predicted):
            false_negatives.append({"domain": domain, "text": text, "expected": gold[key], "category": key[2]})

    domain_counts = {domain: sum(1 for row in rows if row["domain"] == domain) for domain in DOMAINS}
    domain_metrics = {
        domain: {category: metrics_for(
            {item for item in domains[domain][category].keys() if False} or set(),
            set(), category
        ) for category in NER_CATEGORIES} for domain in DOMAINS
    }
    # metrics_for above cannot reconstruct counts directly; calculate from stored counters.
    for domain in DOMAINS:
        for category in NER_CATEGORIES:
            counts = domains[domain][category]
            tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
            precision = tp / (tp + fp) if tp + fp else 0.0
            recall = tp / (tp + fn) if tp + fn else 0.0
            f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
            domain_metrics[domain][category] = {"precision": precision, "recall": recall, "f1": f1, **counts}

    final_metrics = {category: metrics_for(set(), set(), category) for category in NER_CATEGORIES}
    for category in NER_CATEGORIES:
        counts = total[category]
        tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        final_metrics[category] = {"precision": precision, "recall": recall, "f1": f1, **counts}

    return {
        "sample_count": len(rows),
        "domain_counts": domain_counts,
        "metrics": final_metrics,
        "domain_metrics": domain_metrics,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "fp_breakdown": group_discrepancies(false_positives),
        "fn_breakdown": group_discrepancies(false_negatives),
    }


def evaluate_structured() -> dict:
    rows = build_structured_cases()
    false_positives: list[dict] = []
    false_negatives: list[dict] = []
    for row in rows:
        text = row["text"]
        gold = {
            (int(span["start"]), int(span["end"]), span["label"]): span.get("entity", text[int(span["start"]):int(span["end"])])
            for span in row["spans"]
        }
        predicted = {
            (hit.start, hit.end, hit.category): hit.text
            for hit in redactor.detect(text)
        }
        for key in set(predicted) - set(gold):
            false_positives.append({"text": text, "prediction": predicted[key], "category": key[2]})
        for key in set(gold) - set(predicted):
            false_negatives.append({"text": text, "expected": gold[key], "category": key[2]})
    return {"sample_count": len(rows), "false_positives": false_positives, "false_negatives": false_negatives}


def run_regression() -> dict:
    started = time.time()
    result = subprocess.run(
        [sys.executable, str(ROOT / "test_ner_filters.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return {
        "passed": result.returncode == 0,
        "duration_seconds": round(time.time() - started, 3),
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-2000:],
    }


def write_markdown(report: dict, output_path: Path) -> None:
    ner = report["ner"]
    lines = [
        "# BidRedact 发布门槛报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 模型版本：{report['model_version']}",
        f"- 过滤层版本：{report['filter_version']}",
        f"- 应用版本：{report['app_version']}",
        f"- 总体结论：**{'通过' if report['passed'] else '未通过'}**",
        "",
        "## NER 保留集",
        "",
        f"- 样本数：{ner['sample_count']}",
        "",
        "| 类别 | 精确率 | 召回率 | F1 | 误报 | 漏报 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for category in NER_CATEGORIES:
        item = ner["metrics"][category]
        lines.append(
            f"| {category} | {item['precision']:.3f} | {item['recall']:.3f} | "
            f"{item['f1']:.3f} | {item['fp']} | {item['fn']} |"
        )
    fp = ner.get("fp_breakdown") or group_discrepancies(ner.get("false_positives", []))
    fn = ner.get("fn_breakdown") or group_discrepancies(ner.get("false_negatives", []))
    lines.extend([
        "",
        "## NER 误报/漏报分组",
        "",
        "> holdout 仅标注 PERSON/COMPANY/ADDRESS 三类 NER 实体；模型预测的其余类别属规则层兜底，",
        "> 在本集上 gold 标 O、全部计为误报，但不计入三类 Macro-F1 门禁——单列出来观察跨层输出，不阻断发版。",
        "",
        f"- 关键 NER 三类（计入门禁）：误报 {fp['key_ner_count']}，漏报 {fn['key_ner_count']}",
        f"- 规则层兜底类（跨层输出，仅观察）：误报 {fp['rule_layer_count']}，漏报 {fn['rule_layer_count']}",
        "",
    ])
    if fp["rule_layer_count"]:
        lines.extend(["规则层误报按类别：", "", "| 类别 | 误报数 |", "|---|---:|"])
        for cat, cnt in sorted(fp["by_category"].items(), key=lambda kv: (-kv[1], kv[0])):
            if cat not in KEY_NER_CATEGORIES:
                lines.append(f"| {cat} | {cnt} |")
        lines.append("")
    if fp["key_ner"]:
        shown = fp["key_ner"][:20]
        lines.extend([f"关键 NER 误报前 {len(shown)} 条（共 {fp['key_ner_count']} 条）：", "",
                      "| 类别 | 预测切片 | 原文 |", "|---|---|---|"])
        for it in shown:
            lines.append(f"| {it['category']} | {it.get('prediction', '')} | {it['text'][:60]} |")
        lines.append("")
    if fn["key_ner"]:
        shown = fn["key_ner"][:20]
        lines.extend([f"关键 NER 漏报前 {len(shown)} 条（共 {fn['key_ner_count']} 条）：", "",
                      "| 类别 | 期望切片 | 原文 |", "|---|---|---|"])
        for it in shown:
            lines.append(f"| {it['category']} | {it.get('expected', '')} | {it['text'][:60]} |")
        lines.append("")
    lines.extend([
        "",
        "## 综合指标与回归",
        "",
        f"- Macro-F1（有正例支持的 {report['macro']['categories']} 类）：{report['macro']['macro_f1']:.3f}",
        f"- 最差类别：{report['macro']['worst_category']} {report['macro']['worst_f1']:.3f}",
        f"- 回归固定集：{'未配置' if not report['regression_cases']['enabled'] else str(report['regression_cases']['cases']) + ' 条'}，"
        f"误报 {len(report['regression_cases']['false_positives'])}，漏报 {len(report['regression_cases']['false_negatives'])}",
        f"- 关键类回退检查：{'无基线报告' if not report['baseline_compare']['enabled'] else ('通过' if report['baseline_compare']['passed'] else '存在回退')}"
        + (f"（基线 {report['baseline_compare'].get('model_version') or '未标注'}，口径 {report['baseline_compare'].get('kind') or 'in_sample'}）" if report['baseline_compare']['enabled'] else "")
        + ("" if report['baseline_compare'].get('enforced') or not report['baseline_compare']['enabled'] else " —— 样本内基线，仅告警"),
        "",
        "> Macro-F1 只覆盖评测集中有正例支持的类别，其余类别的规则层由「结构化字段零漏报」与「过滤层回归」兜底。",
        f"> 规则层逐类指标见下方「规则层（只报告）」：{'未配置' if not report['rule_layer']['enabled'] else str(report['rule_layer']['sample_count']) + ' 条，Macro-F1 ' + format(report['rule_layer']['macro_f1'], '.3f')}",
        "",
        "## NER 真实公开黄金集",
        "",
        f"- 数据集：{report['golden_dataset']}",
        f"- 样本数：{report['golden_ner']['sample_count']}",
        "",
        "| 类别 | 精确率 | 召回率 | F1 | 误报 | 漏报 |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for category in NER_CATEGORIES:
        item = report["golden_ner"]["metrics"][category]
        lines.append(
            f"| {category} | {item['precision']:.3f} | {item['recall']:.3f} | "
            f"{item['f1']:.3f} | {item['fp']} | {item['fn']} |"
        )
    lines.extend([
        "",
        "## 规则层（只报告，不进 checks）",
        "",
    ])
    rule_layer = report.get("rule_layer") or {}
    if not rule_layer.get("enabled"):
        lines.append("- 未配置：`datasets/ner/rule_eval.jsonl`")
    else:
        lines.append(f"- 样本数：{rule_layer['sample_count']}，Macro-F1：{rule_layer['macro_f1']:.3f}")
        lines.extend(["", "| 类别 | 精确率 | 召回率 | F1 | 误报 | 漏报 |", "|---|---:|---:|---:|---:|---:|"])
        for category, item in rule_layer["categories"].items():
            lines.append(
                f"| {category} | {item['precision']:.3f} | {item['recall']:.3f} | "
                f"{item['f1']:.3f} | {item['fp']} | {item['fn']} |"
            )
        fps = rule_layer.get("false_positives") or []
        if fps:
            lines.extend(["", f"误报前 {min(len(fps), 20)} 条（共 {len(fps)} 条）：", "",
                          "| 类别 | 预测切片 | 原文 |", "|---|---|---|"])
            for item in sorted(fps, key=lambda it: (it["category"], it["prediction"]))[:20]:
                lines.append(f"| {item['category']} | {item['prediction']} | {item['text'][:60]} |")
        fns = rule_layer.get("false_negatives") or []
        if fns:
            lines.extend(["", f"漏报前 {min(len(fns), 20)} 条（共 {len(fns)} 条）：", "",
                          "| 类别 | 期望切片 | 原文 |", "|---|---|---|"])
            for item in sorted(fns, key=lambda it: (it["category"], it["expected"]))[:20]:
                lines.append(f"| {item['category']} | {item['expected']} | {item['text'][:60]} |")
    pipeline = report.get("pipeline_cases") or {}
    lines.extend(["", "## 全链路串类回归（规则层 + NER）", ""])
    if not pipeline.get("enabled"):
        lines.append("- 未配置：`datasets/ner/regression_pipeline.jsonl`")
    else:
        lines.extend([
            f"- 用例数：{pipeline['cases']}，口径：{'硬门禁' if pipeline.get('enforced') else '告警模式（不进 checks）'}",
            f"- 串类错误：{len(pipeline['type_confusions'])}（阈值 ≤{pipeline['max_type_confusions']}）",
            f"- 误报：{len(pipeline['false_positives'])}（阈值 ≤{pipeline['max_fp']}），"
            f"漏报：{len(pipeline['false_negatives'])}（阈值 ≤{pipeline['max_fn']}）",
            f"- 覆盖类别：{'、'.join(pipeline['in_scope'])}",
        ])
        if pipeline["confusion"]:
            lines.extend(["", "| 期望类别 | 实际判成 | 条数 |", "|---|---|---:|"])
            for item in pipeline["confusion"]:
                lines.append(f"| {item['gold']} | {item['predicted']} | {item['count']} |")
        if pipeline["type_confusions"]:
            shown = pipeline["type_confusions"][:20]
            lines.extend(["", f"串类明细前 {len(shown)} 条（共 {len(pipeline['type_confusions'])} 条）：", "",
                          "| 期望 | 实际 | 片段 | 原文 |", "|---|---|---|---|"])
            for item in shown:
                lines.append(f"| {item['category']} | {item['predicted']} | "
                             f"{item['entity']} | {item['text'][:60]} |")
        if pipeline["false_negatives"]:
            shown = pipeline["false_negatives"][:20]
            lines.extend(["", f"漏报前 {len(shown)} 条（共 {len(pipeline['false_negatives'])} 条）：", "",
                          "| 类别 | 期望切片 | 原文 |", "|---|---|---|"])
            for item in shown:
                lines.append(f"| {item['category']} | {item['expected']} | {item['text'][:60]} |")
        if pipeline["false_positives"]:
            shown = pipeline["false_positives"][:20]
            lines.extend(["", f"误报前 {len(shown)} 条（共 {len(pipeline['false_positives'])} 条）：", "",
                          "| 类别 | 预测切片 | 原文 |", "|---|---|---|"])
            for item in shown:
                lines.append(f"| {item['category']} | {item['prediction']} | {item['text'][:60]} |")
        if pipeline["out_of_scope"]:
            detail = "、".join(f"{cat}×{cnt}" for cat, cnt in
                               sorted(pipeline["out_of_scope"].items(), key=lambda kv: -kv[1]))
            lines.append(f"- 跨层多输出（不计门槛）：{detail}")
    lines.extend([
        "",
        "## 领域覆盖",
        "",
        "| 领域 | 样本数 | PERSON F1 | COMPANY F1 | ADDRESS F1 |",
        "|---|---:|---:|---:|---:|",
    ])
    for domain, values in ner["domain_metrics"].items():
        lines.append(
            f"| {domain} | {ner['domain_counts'][domain]} | "
            f"{values['PERSON']['f1']:.3f} | {values['COMPANY']['f1']:.3f} | "
            f"{values['ADDRESS']['f1']:.3f} |"
        )
    lines.extend([
        "",
        "## 结构化字段",
        "",
        f"- 用例数：{report['structured']['sample_count']}",
        f"- 误报：{len(report['structured']['false_positives'])}",
        f"- 漏报：{len(report['structured']['false_negatives'])}",
        "",
        "## 过滤层回归",
        "",
        f"- 结果：{'通过' if report['regression']['passed'] else '未通过'}",
        f"- 耗时：{report['regression']['duration_seconds']} 秒",
        "",
        "## 召回探针",
        "",
        f"- 结果：{'通过' if report['recall_gate']['passed'] else '未通过'}",
        f"- 覆盖文档：{len(report['recall_gate']['documents'])}",
        f"- 缺失必抓项：{len(report['recall_gate']['missing'])}",
        "",
        "## 门槛结果",
        "",
    ])
    for check in report["checks"]:
        lines.append(f"- {'✅' if check['passed'] else '❌'} {check['name']}: {check['detail']}")
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def evaluate_recall_gate() -> dict:
    manifest_path = ROOT / "datasets" / "ner" / "recall_gate.jsonl"
    if not manifest_path.exists():
        return {"enabled": False, "passed": True, "documents": [], "missing": []}
    from tools.recall_probe import scan_document

    documents: list[dict] = []
    missing: list[dict] = []
    for number, line in enumerate(manifest_path.open(encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{manifest_path}:{number} JSON 解析失败") from exc
        path = ROOT / row["file"]
        expected = {(item["category"], item["value"]) for item in row.get("expected", [])}
        candidates = scan_document(path)
        found = {
            (category, item["value"])
            for category, items in candidates.items()
            for item in items
        }
        missing_here = [
            {"category": category, "value": value}
            for category, value in sorted(expected - found)
        ]
        documents.append({
            "doc_id": row.get("doc_id", path.name),
            "probe_candidates": sum(len(items) for items in candidates.values()),
        })
        missing.extend({"doc_id": row.get("doc_id", path.name), **item} for item in missing_here)
    return {"enabled": True, "passed": not missing, "documents": documents, "missing": missing}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "ner")
    parser.add_argument("--dataset", type=Path, default=ROOT / "datasets" / "ner" / "holdout.jsonl")
    parser.add_argument("--golden-dataset", type=Path, default=ROOT / "datasets" / "ner" / "eval" / "golden_real.jsonl")
    parser.add_argument("--app-version", default="1.0.4")
    parser.add_argument("--output", type=Path, default=ROOT / "datasets" / "ner" / "release-gate-report.json")
    parser.add_argument("--markdown", type=Path, default=ROOT / "docs" / "RELEASE_GATE.md")
    parser.add_argument("--min-total-samples", type=int, default=1000)
    parser.add_argument("--min-domain-samples", type=int, default=100)
    parser.add_argument("--min-person-f1", type=float, default=0.88)
    parser.add_argument("--min-company-f1", type=float, default=0.92)
    parser.add_argument("--min-address-f1", type=float, default=0.90)
    parser.add_argument("--min-golden-samples", type=int, default=10)
    parser.add_argument("--min-golden-person-f1", type=float, default=0.85)
    parser.add_argument("--min-golden-company-f1", type=float, default=0.90)
    parser.add_argument("--min-golden-address-f1", type=float, default=0.85)
    parser.add_argument("--min-macro-f1", type=float, default=0.75)
    parser.add_argument("--min-worst-class-f1", type=float, default=0.55)
    parser.add_argument("--regression-cases", type=Path,
                        default=ROOT / "datasets" / "ner" / "regression_cases.jsonl")
    parser.add_argument("--max-regression-fp", type=int, default=0,
                        help="回归固定集允许的最大误报数，默认 0（零容忍）")
    parser.add_argument("--max-regression-fn", type=int, default=0,
                        help="回归固定集允许的最大漏报数，默认 0（零容忍）")
    parser.add_argument("--pipeline-cases", type=Path,
                        default=ROOT / "datasets" / "ner" / "regression_pipeline.jsonl",
                        help="全链路（规则层 + NER）串类回归用例；默认只告警不阻断")
    parser.add_argument("--max-pipeline-fp", type=int, default=0,
                        help="全链路串类回归允许的最大误报数")
    parser.add_argument("--max-pipeline-fn", type=int, default=0,
                        help="全链路串类回归允许的最大漏报数")
    parser.add_argument("--max-pipeline-type-confusions", type=int, default=0,
                        help="全链路串类回归允许的最大串类数（同片段判成别的类别）")
    parser.add_argument("--enforce-pipeline", action="store_true",
                        help="把全链路串类回归升为硬门禁（规则层整改完成后启用）")
    parser.add_argument("--baseline-report", type=Path,
                        default=ROOT / "datasets" / "ner" / "baseline-release-gate.json",
                        help="冻结的基线报告；只在确认换基线时手动更新")
    parser.add_argument("--update-baseline", action="store_true",
                        help="把本次报告写成新基线（需显式确认，禁止自动覆盖）")
    parser.add_argument("--max-f1-drop", type=float, default=0.01)
    parser.add_argument("--baseline-kind", choices=("in_sample", "out_of_sample"), default="",
                        help="基线口径；in_sample 时回退检查只告警，out_of_sample 才硬拦")
    parser.add_argument("--enforce-baseline", action="store_true",
                        help="强制把回退检查当硬门禁（仅确认基线为样本外分数时使用）")
    parser.add_argument("--rule-eval", type=Path,
                        default=ROOT / "datasets" / "ner" / "rule_eval.jsonl",
                        help="规则层评测集（只报告，不进 checks）")
    parser.add_argument("--check-consistency", action="store_true")
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--mapping-password", default=None)
    parser.add_argument("--redacted", type=Path)
    args = parser.parse_args()

    # 结构化字段/召回探针走 redactor.detect()，默认加载线上模型 models/ner；
    # 这里显式指向 --model，保证门禁评测的是候选模型而不是线上模型。
    os.environ["BIDREACT_NER_MODEL_DIR"] = str(args.model.resolve())

    try:
        import webapp
        app_version = str(webapp.APP_VERSION)
    except Exception:
        app_version = args.app_version
    meta_path = args.model / "model_meta.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    model_version = str(metadata.get("version", "unknown"))
    import ner_filters
    filter_version = ner_filters.FILTER_VERSION

    ner = evaluate_ner(args.model, args.dataset)
    golden = evaluate_ner(args.model, args.golden_dataset) if args.golden_dataset.exists() else {
        "sample_count": 0,
        "domain_counts": {domain: 0 for domain in DOMAINS},
        "metrics": {category: metrics_for(set(), set(), category) for category in NER_CATEGORIES},
        "domain_metrics": {},
        "false_positives": [],
        "false_negatives": [],
        "fp_breakdown": group_discrepancies([]),
        "fn_breakdown": group_discrepancies([]),
    }
    structured = evaluate_structured()
    regression = run_regression()
    recall_gate = evaluate_recall_gate()
    cases = evaluate_cases(args.model, args.regression_cases,
                           max_fp=args.max_regression_fp, max_fn=args.max_regression_fn)
    pipeline = evaluate_pipeline_cases(
        args.pipeline_cases,
        max_fp=args.max_pipeline_fp,
        max_fn=args.max_pipeline_fn,
        max_type_confusions=args.max_pipeline_type_confusions,
        enforced=args.enforce_pipeline,
    )
    macro = macro_summary(ner["metrics"])
    dataset_check = validate_dataset(args.dataset)
    rule_layer = evaluate_rule_layer(args.rule_eval)
    baseline_metrics: dict = {}
    baseline_path = args.baseline_report
    baseline_version = ""
    baseline_kind = args.baseline_kind or "in_sample"
    if baseline_path and baseline_path.exists():
        try:
            baseline_payload = json.loads(baseline_path.read_text(encoding="utf-8")) or {}
            baseline_metrics = baseline_payload.get("ner", {}).get("metrics", {})
            baseline_version = str(baseline_payload.get("model_version") or "")
            baseline_kind = args.baseline_kind or str(baseline_payload.get("baseline_kind") or "in_sample")
        except (OSError, ValueError):
            baseline_metrics = {}
    enforce_baseline = args.enforce_baseline or baseline_kind == "out_of_sample"
    baseline_cmp = compare_with_baseline(
        ner["metrics"], baseline_metrics, ("PERSON", "COMPANY", "ADDRESS"),
        args.max_f1_drop, enforced=enforce_baseline)
    baseline_cmp["source"] = str(baseline_path) if baseline_path else ""
    baseline_cmp["model_version"] = baseline_version
    baseline_cmp["kind"] = baseline_kind
    labels_ok, labels_detail = check_model_labels(args.model)
    consistency = {"enabled": bool(args.check_consistency), "passed": True, "checked_formulae": 0, "failures": [], "warnings": []}
    if args.check_consistency:
        if not args.mapping:
            consistency.update({"passed": False, "failures": [{"error": "启用 --check-consistency 时必须提供 --mapping"}]})
        else:
            consistency = redactor.check_mapping_consistency(
                args.mapping, args.mapping_password, args.redacted)
            consistency["enabled"] = True

    checks = [
        {
            "name": "模型覆盖 30 类敏感信息",
            "passed": labels_ok,
            "detail": labels_detail,
        },
        {
            "name": "评测集数据自检",
            "passed": dataset_check["passed"],
            "detail": (f"{dataset_check.get('rows', 0)} 条" if dataset_check["passed"]
                       else "；".join(dataset_check["errors"][:3])),
        },
        {
            "name": "NER 总样本量",
            "passed": ner["sample_count"] >= args.min_total_samples,
            "detail": f"{ner['sample_count']} >= {args.min_total_samples}",
        },
        {
            "name": "每个领域样本量",
            "passed": all(count >= args.min_domain_samples for count in ner["domain_counts"].values()),
            "detail": f"每领域 >= {args.min_domain_samples}",
        },
        {
            "name": "PERSON F1",
            "passed": ner["metrics"]["PERSON"]["f1"] >= args.min_person_f1,
            "detail": f"{ner['metrics']['PERSON']['f1']:.3f} >= {args.min_person_f1:.2f}",
        },
        {
            "name": "COMPANY F1",
            "passed": ner["metrics"]["COMPANY"]["f1"] >= args.min_company_f1,
            "detail": f"{ner['metrics']['COMPANY']['f1']:.3f} >= {args.min_company_f1:.2f}",
        },
        {
            "name": "ADDRESS F1",
            "passed": ner["metrics"]["ADDRESS"]["f1"] >= args.min_address_f1,
            "detail": f"{ner['metrics']['ADDRESS']['f1']:.3f} >= {args.min_address_f1:.2f}",
        },
        {
            "name": "Macro-F1（有正例支持的类别）",
            "passed": macro["macro_f1"] >= args.min_macro_f1,
            "detail": f"{macro['macro_f1']:.3f} >= {args.min_macro_f1:.2f}（{macro['categories']} 类）",
        },
        {
            "name": "最差类别 F1",
            "passed": macro["worst_f1"] >= args.min_worst_class_f1,
            "detail": f"{macro['worst_category'] or '-'} {macro['worst_f1']:.3f} >= {args.min_worst_class_f1:.2f}",
        },
        {
            "name": "关键类不回退",
            "passed": baseline_cmp["passed"] or not baseline_cmp.get("enforced", False),
            "detail": "无基线报告，跳过" if not baseline_cmp["enabled"] else (
                ("、".join(f"{item['category']} {item['baseline_f1']:.3f}→{item['candidate_f1']:.3f}"
                          for item in baseline_cmp["drops"]) or f"允许下降 ≤ {args.max_f1_drop:.2f}")
                + ("" if baseline_cmp.get("enforced") else "（基线为样本内分数，仅告警不阻断）")
            ),
        },
        {
            "name": "回归固定集",
            "passed": cases["passed"],
            "detail": "未配置" if not cases["enabled"] else
                      f"{cases['cases']} 条，FP={len(cases['false_positives'])}(≤{cases['max_fp']})，"
                      f"FN={len(cases['false_negatives'])}(≤{cases['max_fn']})",
        },
        {
            "name": "全链路串类回归",
            "passed": pipeline["passed"] or not pipeline.get("enforced"),
            "detail": "未配置" if not pipeline["enabled"] else (
                f"{pipeline['cases']} 条，串类 {len(pipeline['type_confusions'])}"
                f"(≤{pipeline['max_type_confusions']})，"
                f"FP={len(pipeline['false_positives'])}(≤{pipeline['max_fp']})，"
                f"FN={len(pipeline['false_negatives'])}(≤{pipeline['max_fn']})"
                + ("" if pipeline.get("enforced") else " —— 告警模式")),
        },
        {
            "name": "真实公开黄金集样本量",
            "passed": golden["sample_count"] >= args.min_golden_samples,
            "detail": f"{golden['sample_count']} >= {args.min_golden_samples}",
        },
        {
            "name": "真实公开黄金集 PERSON F1",
            "passed": golden["metrics"]["PERSON"]["f1"] >= args.min_golden_person_f1,
            "detail": f"{golden['metrics']['PERSON']['f1']:.3f} >= {args.min_golden_person_f1:.2f}",
        },
        {
            "name": "真实公开黄金集 COMPANY F1",
            "passed": golden["metrics"]["COMPANY"]["f1"] >= args.min_golden_company_f1,
            "detail": f"{golden['metrics']['COMPANY']['f1']:.3f} >= {args.min_golden_company_f1:.2f}",
        },
        {
            "name": "真实公开黄金集 ADDRESS F1",
            "passed": golden["metrics"]["ADDRESS"]["f1"] >= args.min_golden_address_f1,
            "detail": f"{golden['metrics']['ADDRESS']['f1']:.3f} >= {args.min_golden_address_f1:.2f}",
        },
        {
            "name": "结构化字段零漏报",
            "passed": not structured["false_negatives"] and not structured["false_positives"],
            "detail": f"FP={len(structured['false_positives'])}, FN={len(structured['false_negatives'])}",
        },
        {
            "name": "过滤层回归",
            "passed": regression["passed"],
            "detail": "test_ner_filters.py",
        },
        {
            "name": "召回探针必抓项",
            "passed": recall_gate["passed"],
            "detail": "未配置" if not recall_gate["enabled"] else f"缺失 {len(recall_gate['missing'])} 项",
        },
        {
            "name": "替换一致性",
            "passed": consistency["passed"],
            "detail": "未启用" if not consistency["enabled"] else f"公式 {consistency['checked_formulae']} 条，失败 {len(consistency['failures'])} 条",
        },
    ]
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "app_version": app_version,
        "model_version": model_version,
        "filter_version": filter_version,
        "dataset": str(args.dataset.relative_to(ROOT)),
        "golden_dataset": str(args.golden_dataset.relative_to(ROOT)) if args.golden_dataset.exists() else str(args.golden_dataset),
        "thresholds": {
            "min_total_samples": args.min_total_samples,
            "min_domain_samples": args.min_domain_samples,
            "min_person_f1": args.min_person_f1,
            "min_company_f1": args.min_company_f1,
            "min_address_f1": args.min_address_f1,
            "min_golden_samples": args.min_golden_samples,
            "min_golden_person_f1": args.min_golden_person_f1,
            "min_golden_company_f1": args.min_golden_company_f1,
            "min_golden_address_f1": args.min_golden_address_f1,
            "min_macro_f1": args.min_macro_f1,
            "min_worst_class_f1": args.min_worst_class_f1,
            "max_f1_drop": args.max_f1_drop,
        },
        "ner": ner,
        "golden_ner": golden,
        "macro": macro,
        "regression_cases": cases,
        "pipeline_cases": pipeline,
        "dataset_check": dataset_check,
        "rule_layer": rule_layer,
        "baseline_kind": baseline_kind,
        "baseline_compare": baseline_cmp,
        "structured": structured,
        "regression": regression,
        "recall_gate": recall_gate,
        "consistency": consistency,
        "checks": checks,
        "passed": all(check["passed"] for check in checks),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.update_baseline:
        report["baseline_kind"] = args.baseline_kind or baseline_kind
        args.baseline_report.parent.mkdir(parents=True, exist_ok=True)
        args.baseline_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"基线已更新：{args.baseline_report}（model_version={model_version}, kind={report['baseline_kind']}）")
    write_markdown(report, args.markdown)
    print(json.dumps({"passed": report["passed"], "report": str(args.output), "markdown": str(args.markdown)}, ensure_ascii=False))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
