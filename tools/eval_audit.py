#!/usr/bin/env python3
"""跨领域标书脱敏体检：把人工标注的 TP/FP/FN 汇总成发布前审计报告。

标注流程：
1. 把 8 领域标书放入 eval/audit_bench/docs/<domain>/；
2. 在 eval/audit_bench/bench_manifest.jsonl 登记来源；
3. 执行 `python tools/eval_audit.py --bootstrap` 生成复核标签；
4. 人工把 verdict 改成 TP / FP / FN；
5. 执行 `python tools/eval_audit.py` 输出报告。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
NER_CATEGORIES = ("PERSON", "COMPANY", "ADDRESS")
STRONG_CATEGORIES = ("PHONE", "IDCARD", "BANK", "EMAIL")
DOMAINS = (
    "municipal_construction",
    "power_energy",
    "water_conservancy",
    "it_procurement",
    "survey_design",
    "supervision",
    "goods_procurement",
    "finance_tax_service",
)
DOMAIN_NAMES = {
    "municipal_construction": "市政/房建",
    "power_energy": "电力能源",
    "water_conservancy": "水利",
    "it_procurement": "IT 采购",
    "survey_design": "勘察设计",
    "supervision": "监理",
    "goods_procurement": "货物采购",
    "finance_tax_service": "财税服务",
}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for number, line in enumerate(path.open(encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number} JSON 解析失败: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{number} 必须是 JSON 对象")
        rows.append(row)
    return rows


def load_manifest(path: Path) -> list[dict]:
    rows = load_jsonl(path)
    seen: set[str] = set()
    for number, row in enumerate(rows, 1):
        for key in ("doc_id", "domain", "file"):
            if not str(row.get(key) or "").strip():
                raise ValueError(f"{path}:{number} 缺少 {key}")
        if row["domain"] not in DOMAINS:
            raise ValueError(f"{path}:{number} 领域不合法: {row['domain']}")
        if row["doc_id"] in seen:
            raise ValueError(f"{path}:{number} doc_id 重复: {row['doc_id']}")
        seen.add(row["doc_id"])
        row["blind"] = bool(row.get("blind", False))
    return rows


def doc_quality(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"体检文档不存在: {path}")
    if path.suffix.lower() == ".docx":
        from docx import Document

        document = Document(str(path))
        return {
            "paragraphs": len(document.paragraphs),
            "tables": len(document.tables),
            "characters": sum(len(p.text) for p in document.paragraphs),
        }
    if path.suffix.lower() in {".txt", ".md", ".markdown"}:
        text = path.read_text(encoding="utf-8", errors="replace")
        return {"paragraphs": len(text.splitlines()), "tables": 0, "characters": len(text)}
    raise ValueError(f"体检文档暂不支持: {path}")


def bootstrap_labels(manifest: list[dict], root: Path, labels_dir: Path) -> list[Path]:
    import redactor

    created: list[Path] = []
    for item in manifest:
        path = root / item["file"]
        output = labels_dir / f"{item['doc_id']}.jsonl"
        if output.exists():
            continue
        analysis = redactor.analyze_document(path)
        with output.open("w", encoding="utf-8") as stream:
            for finding in analysis.findings:
                row = {
                    "doc_id": item["doc_id"],
                    "domain": item["domain"],
                    "category": finding["category"],
                    "value": finding["text"],
                    "count": finding["count"],
                    "context": finding["contexts"][0] if finding["contexts"] else "",
                    "verdict": "UNLABELED",
                    "note": "",
                }
                stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        created.append(output)
    return created


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def metric_counts(rows: list[dict], categories: tuple[str, ...] | None = None) -> dict:
    selected = rows if categories is None else [row for row in rows if row.get("category") in categories]
    counts = defaultdict(int)
    for row in selected:
        verdict = str(row.get("verdict") or "").upper()
        if verdict in {"TP", "FP", "FN"}:
            counts[verdict] += 1
    tp, fp, fn = counts["TP"], counts["FP"], counts["FN"]
    precision = ratio(tp, tp + fp)
    recall = ratio(tp, tp + fn)
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "miss_rate": ratio(fn, tp + fn),
        "review_tp_ratio": ratio(tp, tp + fp),
    }


def fmt(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def evaluate(manifest: list[dict], root: Path, labels_dir: Path, validate: bool) -> dict:
    doc_index = {item["doc_id"]: item for item in manifest}
    grouped: dict[str, list[dict]] = defaultdict(list)
    doc_reports: list[dict] = []
    for item in manifest:
        path = root / item["file"]
        quality = doc_quality(path) if validate else None
        label_path = labels_dir / f"{item['doc_id']}.jsonl"
        rows = load_jsonl(label_path)
        ner = metric_counts(rows, NER_CATEGORIES)
        strong = metric_counts(rows, STRONG_CATEGORIES)
        doc_reports.append({
            **item,
            "path": str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
            "quality": quality,
            "labels": len(rows),
            "ner": ner,
            "strong": strong,
        })
        grouped[item["domain"]].extend(rows)

    domain_rows = []
    for domain in DOMAINS:
        ner = metric_counts(grouped[domain], NER_CATEGORIES)
        strong = metric_counts(grouped[domain], STRONG_CATEGORIES)
        docs = [item for item in manifest if item["domain"] == domain]
        domain_rows.append({
            "domain": domain,
            "domain_name": DOMAIN_NAMES[domain],
            "documents": len(docs),
            "blind_documents": sum(1 for item in docs if item["blind"]),
            "labels": len(grouped[domain]),
            **ner,
            "strong_f1": strong["f1"],
        })

    all_rows = [row for rows in grouped.values() for row in rows]
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "manifest_documents": len(manifest),
        "label_files": len(list(labels_dir.glob("*.jsonl"))) if labels_dir.exists() else 0,
        "domains": domain_rows,
        "documents": doc_reports,
        "overall_ner": metric_counts(all_rows, NER_CATEGORIES),
        "overall_strong": metric_counts(all_rows, STRONG_CATEGORIES),
    }


def write_markdown(report: dict, output: Path) -> None:
    lines = [
        "# 跨领域标书脱敏体检报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 清单文档数：{report['manifest_documents']}",
        f"- 标注文件数：{report['label_files']}",
        "",
        "## 总体",
        "",
        "| 指标 | 数值 |",
        "|---|---:|",
        f"| K1 漏报率 | {fmt(report['overall_ner']['miss_rate'])} |",
        f"| K2 自动脱敏精度 | {fmt(report['overall_ner']['precision'])} |",
        f"| K3 NER 三类 F1 | {fmt(report['overall_ner']['f1'])} |",
        f"| K4 强形态 F1 | {fmt(report['overall_strong']['f1'])} |",
        f"| K5 复核清单 TP 比 | {fmt(report['overall_ner']['review_tp_ratio'])} |",
        "",
        "## 分领域",
        "",
        "| 领域 | 文档 | 盲测 | 标注 | TP | FP | FN | K1 | K2 | K3 | K4 | K5 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["domains"]:
        lines.append(
            f"| {row['domain_name']} | {row['documents']} | {row['blind_documents']} | "
            f"{row['labels']} | {row['tp']} | {row['fp']} | {row['fn']} | "
            f"{fmt(row['miss_rate'])} | {fmt(row['precision'])} | {fmt(row['f1'])} | "
            f"{fmt(row['strong_f1'])} | {fmt(row['review_tp_ratio'])} |"
        )
    lines.extend([
        "",
        "## 文档质量",
        "",
        "| 文档 | 领域 | 段落 | 表格 | 字符 | 标注 |",
        "|---|---|---:|---:|---:|---:|",
    ])
    for item in report["documents"]:
        quality = item.get("quality") or {}
        lines.append(
            f"| {item['doc_id']} | {DOMAIN_NAMES[item['domain']]} | "
            f"{quality.get('paragraphs', '—')} | {quality.get('tables', '—')} | "
            f"{quality.get('characters', '—')} | {item['labels']} |"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="跨领域标书脱敏体检")
    parser.add_argument("--root", type=Path, default=ROOT / "eval" / "audit_bench")
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--labels-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=ROOT / "eval" / "audit_bench" / "audit_report.md")
    parser.add_argument("--json-output", type=Path, default=ROOT / "eval" / "audit_bench" / "audit_report.json")
    parser.add_argument("--bootstrap", action="store_true", help="从当前管道生成 UNLABELED 标注草稿")
    parser.add_argument("--no-validate", action="store_true", help="跳过 docx 抽取质量检查")
    args = parser.parse_args()

    manifest_path = args.manifest or args.root / "bench_manifest.jsonl"
    labels_dir = args.labels_dir or args.root / "audit_labels"
    manifest = load_manifest(manifest_path)
    if args.bootstrap:
        created = bootstrap_labels(manifest, args.root, labels_dir)
        print(f"generated_labels={len(created)}")
        if not created:
            print("existing_labels_unchanged=true")
    report = evaluate(manifest, args.root, labels_dir, not args.no_validate)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(report, args.output)
    print(f"report={args.output}")
    print(f"json={args.json_output}")


if __name__ == "__main__":
    main()
