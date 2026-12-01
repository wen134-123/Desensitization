#!/usr/bin/env python3
"""独立召回探针：先找全候选，再与主工具命中做差集。

探针刻意不做语义过滤，宁可多报，不可漏报。差集由人工判定后回流规则或训练集。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.oxml.ns import qn


COMPANY_SUFFIXES = (
    "股份有限公司", "有限责任公司", "集团有限公司", "有限公司", "集团公司",
    "分公司", "子公司", "集团", "公司", "工程局", "建设局", "管理局",
    "研究院", "设计院", "事务所", "银行", "分行", "支行", "营业部",
    "信用社", "合作社", "大学", "学院", "医院", "妇幼保健院", "卫生院",
    "急救中心", "血站", "养老院", "厂", "店",
)
COMPANY_SUFFIX_RE = re.compile("|".join(
    sorted((re.escape(item) for item in COMPANY_SUFFIXES), key=len, reverse=True)))
GENERIC_COMPANY_SUFFIXES = {"公司", "厂", "银行", "医院", "集团", "中心", "店"}
COMPANY_PREFIX_STOPWORDS = (
    "纳入", "结果", "上报", "通知", "配合", "使用", "租用", "交给", "交",
    "从", "由", "以", "按", "对", "向", "是", "为", "和", "或", "及",
)
ROLE_PERSON_RE = re.compile(
    r"(?:姓名|法人|项目经理|项目负责人|技术负责人|安全负责人|质量负责人|总工程师|"
    r"项目总监|授权代表|委托代理人|投标人代表|联系人|负责人|编制|审核|审定|批准|"
    r"授权委托(?:我方|本人)?)"
    r"\s*[:：]?[\s（(]?\s*([\u4e01-\u9fa5]{2,4})"
)
PROJECT_LABEL_RE = re.compile(r"项目名称|服务项目|同类项目|业绩")
AMOUNT_RE = re.compile(
    r"(?:[￥¥]\s*[\d,，.]+|[\d,，]+(?:\.\d+)?\s*(?:元|万元|亿元)|"
    r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]{4,}(?:元|圆)[零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分]*整?)"
)
RATIO_AMOUNT_RE = re.compile(r"(?<![0-9.%％])\d{1,3}(?:\.\d{1,2})?(?:%|％)(?![0-9%])")
CODE_LABEL_RE = re.compile(
    r"(?:编号|证号|注册号|代码|代号|证书编号)\s*[:：]\s*([A-Za-z0-9〔〕\[\]（）()\-_/—－.]{5,30})"
)
ISO_RE = re.compile(r"(?<![0-9A-Za-z])[0-9]{4,6}[QES][0-9]{4,6}R[0-9][Mm](?![0-9A-Za-z])")
USCC_RE = re.compile(r"(?<![0-9A-Z])[0-9A-HJKMNPQRTUWXY]{18}(?![0-9A-Z])")
DATE_RE = re.compile(r"\d{4}\s*[年.\-/]\s*\d{1,2}\s*[月.\-/]\s*\d{1,2}\s*日?")
STRONG_NUMBER_RE = re.compile(r"(?<![0-9])[0-9](?:[0-9 \t\-－—]*[0-9])+(?![0-9])")
CONTRACT_HEADER_RE = re.compile(r"合同(?:额|金额)")
CONTRACT_VALUE_RE = re.compile(r"(?<![0-9.,，])\d{1,3}(?:[,，]\d{3})+(?:\.\d{1,2})?(?![0-9.,，%])")


def _docx_texts(path: Path) -> tuple[list[str], list[dict]]:
    document = Document(str(path))
    paragraphs: list[str] = []
    table_rows: list[dict] = []
    for element in document.element.body.iter(qn("w:p")):
        paragraphs.append(Paragraph(element, document).text)
    for table_index, table_element in enumerate(document.element.body.iter(qn("w:tbl"))):
        table = Table(table_element, document)
        for row_index, row in enumerate(table.rows):
            cells = [cell.text.strip() for cell in row.cells]
            table_rows.append({
                "table": table_index + 1,
                "row": row_index + 1,
                "cells": cells,
            })
    return paragraphs, table_rows


def _add(candidates: dict[str, dict[str, dict]], category: str, value: str, context: str) -> None:
    value = value.strip(" \t\r\n，。；：、,.;:!?！？“”\"'")
    if not value or len(value) > 100:
        return
    item = candidates[category].setdefault(value, {"category": category, "value": value, "count": 0, "contexts": []})
    item["count"] += 1
    context = re.sub(r"\s+", " ", context).strip()
    if context and context not in item["contexts"] and len(item["contexts"]) < 2:
        item["contexts"].append(context[:180])


def _scan_company(text: str, candidates: dict[str, dict[str, dict]], context: str) -> None:
    for match in COMPANY_SUFFIX_RE.finditer(text):
        start = match.start()
        while start > 0 and start > match.start() - 60:
            char = text[start - 1]
            if char in "，。；：、,.;:!?！？（）()《》【】[]{}<> \t\r\n":
                break
            start -= 1
        value = text[start:match.end()]
        if not _is_generic_company(value):
            _add(candidates, "COMPANY", value, context)


def _is_generic_company(value: str) -> bool:
    for suffix in COMPANY_SUFFIXES:
        if not value.endswith(suffix):
            continue
        prefix = value[:-len(suffix)]
        if suffix in GENERIC_COMPANY_SUFFIXES and len(prefix) < 3:
            return True
        return any(prefix.startswith(stop) for stop in COMPANY_PREFIX_STOPWORDS)
    return False


def _scan_person(paragraphs: list[str], table_rows: list[dict],
                 candidates: dict[str, dict[str, dict]]) -> None:
    for text in paragraphs:
        for match in ROLE_PERSON_RE.finditer(text):
            _add(candidates, "PERSON", match.group(1), text[max(0, match.start() - 16):match.end() + 16])
    tables: dict[int, list[dict]] = defaultdict(list)
    for row in table_rows:
        tables[row["table"]].append(row)
    for rows in tables.values():
        for row_index, row in enumerate(rows):
            if row_index != 0:
                continue
            cells = row["cells"]
            person_columns = []
            for column, cell in enumerate(cells[:12]):
                compact = cell.strip()
                if compact in ("姓名", "负责人") or "姓名" in compact:
                    person_columns.append(column)
            if not person_columns:
                continue
            for later in rows[row_index + 1:]:
                for column in person_columns:
                    later_cells = later["cells"]
                    if column >= len(later_cells):
                        continue
                    value = later_cells[column].strip(" \t\r\n，。；：、,.;:!?！？（）()《》【】[]{}")
                    if re.fullmatch(r"[\u4e01-\u9fa5]{2,4}", value):
                        _add(candidates, "PERSON", value, f"表格 {later['table']} 行 {later['row']}")


def _scan_contract_amounts(table_rows: list[dict], candidates: dict[str, dict[str, dict]]) -> None:
    tables: dict[int, list[dict]] = defaultdict(list)
    for row in table_rows:
        tables[row["table"]].append(row)
    for rows in tables.values():
        contract_columns = [
            column for column, cell in enumerate(rows[0]["cells"])
            if CONTRACT_HEADER_RE.search(cell)
        ]
        if not contract_columns:
            continue
        for row in rows[1:]:
            for column in contract_columns:
                if column >= len(row["cells"]):
                    continue
                text = row["cells"][column]
                for match in CONTRACT_VALUE_RE.finditer(text):
                    _add(candidates, "CONTRACT", match.group(),
                         f"表格 {row['table']} 行 {row['row']}")


def _scan_strong_numbers(text: str, candidates: dict[str, dict[str, dict]], context: str) -> None:
    for match in STRONG_NUMBER_RE.finditer(text):
        if " " not in match.group() and "-" not in match.group():
            continue
        digits = re.sub(r"[^0-9Xx]", "", match.group())
        if not 10 <= len(digits) <= 20:
            continue
        category = ""
        if len(digits) == 18 and re.fullmatch(r"\d{17}[\dXx]", digits):
            category = "IDCARD"
        elif len(digits) == 11 and digits.startswith("1"):
            category = "PHONE"
        elif 13 <= len(digits) <= 20:
            category = "BANK"
        if category:
            _add(candidates, category, match.group(), context)


def scan_document(path: Path) -> dict[str, list[dict]]:
    paragraphs, table_rows = _docx_texts(path)
    candidates: dict[str, dict[str, dict]] = defaultdict(dict)
    for text in paragraphs:
        _scan_company(text, candidates, text)
        _scan_strong_numbers(text, candidates, text)
        for category, pattern in (("AMOUNT", AMOUNT_RE), ("CODE", CODE_LABEL_RE),
                                  ("CREDITCODE", USCC_RE), ("CERT", ISO_RE), ("DATE", DATE_RE)):
            for match in pattern.finditer(text):
                value = match.group(1) if pattern is CODE_LABEL_RE else match.group()
                _add(candidates, category, value, text)
    _scan_person(paragraphs, table_rows, candidates)
    tables: dict[int, list[dict]] = defaultdict(list)
    for row in table_rows:
        tables[row["table"]].append(row)
    for rows in tables.values():
        for row_index, row in enumerate(rows):
            cells = row["cells"]
            if row_index == 0:
                project_columns = [column for column, cell in enumerate(cells)
                                   if PROJECT_LABEL_RE.search(cell)]
            if project_columns and row_index > 0:
                for column in project_columns:
                    if column >= len(cells):
                        continue
                    value = cells[column].strip(" \t\r\n，。；：、,.;:!?！？“”\"'")
                    if 4 <= len(value) <= 60 and "【材料粘贴处】" not in value:
                        _add(candidates, "PROJECTNAME", value,
                             f"表格 {row['table']} 行 {row['row']}")
    for row in table_rows:
        cells = row["cells"]
        for cell in cells:
            _scan_company(cell, candidates, f"表格 {row['table']} 行 {row['row']}")
            _scan_strong_numbers(cell, candidates, f"表格 {row['table']} 行 {row['row']}")
            for category, pattern in (("AMOUNT", AMOUNT_RE), ("CODE", CODE_LABEL_RE),
                                      ("CREDITCODE", USCC_RE), ("CERT", ISO_RE),
                                      ("DATE", DATE_RE), ("AMOUNT", RATIO_AMOUNT_RE)):
                for match in pattern.finditer(cell):
                    value = match.group(1) if pattern is CODE_LABEL_RE else match.group()
                    _add(candidates, category, value, f"表格 {row['table']} 行 {row['row']}")
    _scan_contract_amounts(table_rows, candidates)
    return {category: sorted(items.values(), key=lambda item: (item["value"], -item["count"]))
            for category, items in sorted(candidates.items())}


def load_tool_hits(path: Path) -> dict[tuple[str, str], dict]:
    hits: dict[tuple[str, str], dict] = {}
    for number, line in enumerate(path.open(encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number} JSON 解析失败") from exc
        category = str(row.get("category") or row.get("label") or "")
        value = str(row.get("value") or row.get("text") or row.get("entity") or "")
        if category and value:
            key = (category, value)
            if key not in hits or int(row.get("count", 1) or 1) > int(hits[key].get("count", 1) or 1):
                hits[key] = row
    return hits


def _same_hit(category: str, probe_value: str, tool_value: str) -> bool:
    if probe_value == tool_value:
        return True
    if category == "AMOUNT":
        probe_number = re.sub(r"[^0-9.]", "", probe_value)
        tool_number = re.sub(r"[^0-9.]", "", tool_value)
        return bool(probe_number and probe_number == tool_number)
    if category in {"COMPANY", "ADDRESS", "PERSON"}:
        return probe_value in tool_value or tool_value in probe_value
    return False


def write_markdown(path: Path, result: dict, output: Path) -> None:
    lines = [
        "# 召回探针漏检差集",
        "",
        f"- 文档：{path}",
        f"- 探针候选：{result['probe_count']}",
        f"- 主工具已命中：{result['matched_count']}",
        f"- 待人工判定差集：{result['missed_count']}",
        "",
    ]
    if not result["missed"]:
        lines.append("无差集。注意：探针差集为零不代表语义无误报，仅代表这些高召回候选已被主工具覆盖。")
    for category, items in result["missed"].items():
        lines += [f"## {category}", ""]
        for item in items:
            context = item["contexts"][0] if item["contexts"] else ""
            lines.append(f"- `{item['value']}` × {item['count']}  \n  {context}")
        lines.append("")
    output.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="独立扫描标书高召回候选并输出主工具漏检差集")
    parser.add_argument("document", type=Path)
    parser.add_argument("--diff", type=Path, help="主工具命中 JSONL（category/value 或 label/entity）")
    parser.add_argument("--jsonl", action="store_true", help="输出探针候选 JSONL")
    parser.add_argument("--output", type=Path, help="输出 Markdown 报告；默认为文档同目录")
    args = parser.parse_args()

    candidates = scan_document(args.document)
    if args.jsonl:
        for items in candidates.values():
            for item in items:
                print(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
        return 0
    if not args.diff:
        parser.error("未提供 --diff；若只想查看候选，请加 --jsonl")
    tool_hits = load_tool_hits(args.diff)
    matched: dict[str, list[dict]] = defaultdict(list)
    missed: dict[str, list[dict]] = defaultdict(list)
    for category, items in candidates.items():
        if category == "COMPANY":
            items = [item for item in items if not _is_generic_company(item["value"])]
        for item in items:
            hit = any(_same_hit(category, item["value"], tool_value)
                      for tool_category, tool_value in tool_hits
                      if tool_category == category)
            target = matched if hit else missed
            target[category].append(item)
    matched_count = sum(len(items) for items in matched.values())
    missed_count = sum(len(items) for items in missed.values())
    result = {
        "document": str(args.document),
        "probe_count": sum(len(items) for items in candidates.values()),
        "matched_count": matched_count,
        "missed_count": missed_count,
        "matched": dict(matched),
        "missed": dict(missed),
    }
    output = args.output or args.document.with_name(args.document.stem + "-missed_report.md")
    write_markdown(args.document, result, output)
    print(json.dumps({
        "document": str(args.document),
        "probe_count": result["probe_count"],
        "matched_count": matched_count,
        "missed_count": missed_count,
        "report": str(output),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
