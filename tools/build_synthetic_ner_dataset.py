#!/usr/bin/env python3
"""Generate synthetic, privacy-safe NER samples for BidRedact domains."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOMAINS = [
    "bidding_finance",
    "legal",
    "finance_audit",
    "trade_cross_border",
    "medical_health",
    "hr_organization",
    "intellectual_property",
    "government_it",
]

SURNAMES = [
    "张", "李", "王", "刘", "陈", "杨", "赵", "黄", "周", "吴",
    "徐", "孙", "胡", "朱", "高", "林", "何", "郭", "马", "罗",
    "梁", "宋", "郑", "谢", "韩", "唐", "冯", "于", "董", "萧",
    "程", "曹", "袁", "邓", "许", "傅", "沈", "曾", "彭", "吕",
    "苏", "卢", "蒋", "蔡", "贾", "丁", "魏", "薛", "叶", "阎",
]
GIVEN_NAMES = [
    "伟", "芳", "娜", "敏", "静", "磊", "军", "洋", "勇", "艳",
    "杰", "娟", "涛", "明", "超", "秀兰", "霞", "平", "刚", "桂英",
    "文轩", "思远", "振国", "佳怡", "雨桐", "宇轩", "浩然", "梓涵", "若曦", "浩宇",
    "立恒", "书华", "嘉树", "明哲", "清扬", "亦然", "泽楷", "思齐", "知行", "望舒",
]

COMPANY_PREFIXES = [
    "华信", "宏远", "蓝海", "云鼎", "天工", "中兴", "恒泰", "景明", "瑞成", "新程",
    "正弘", "联创", "嘉禾", "博远", "启元", "弘毅", "同和", "兴华", "开元", "德胜",
    "南风", "北望", "东岳", "西岭", "中曜", "久安", "明诚", "致远", "常青", "智汇",
]
COMPANY_MIDDLES = [
    "建设", "科技", "工程", "咨询", "能源", "环保", "软件", "数据", "医疗", "网络",
    "教育", "传媒", "物流", "贸易", "文化", "信息", "智能", "生物", "法律", "税务",
]
COMPANY_SUFFIXES = [
    "有限公司", "有限责任公司", "股份有限公司", "集团有限公司",
    "事务所", "研究院", "研究所", "中心",
]

PROVINCES = [
    "北京市", "上海市", "天津市", "重庆市", "广州市", "深圳市",
    "杭州市", "南京市", "成都市", "武汉市", "西安市", "苏州市",
]
DISTRICTS = [
    "海淀区", "朝阳区", "浦东新区", "西湖区", "天河区", "武侯区",
    "雁塔区", "江宁区", "南山区", "静安区", "和平区", "江汉区",
]
STREETS = [
    "幸福路", "康宁路", "科技大道", "云台路", "望江路", "景明街",
    "明诚大道", "开源路", "同和街", "致远路", "常青街", "启元路",
]

NEGATIVE_TEXTS = [
    "周末",
    "印花税",
    "万元",
    "管理层",
    "管理费",
    "路径一",
    "路径二",
    "金额页",
    "解除",
    "计取",
    "封面",
    "顾问",
    "水务",
    "满足",
    "主持公司",
    "合同签订日至神佳米公司",
    "有限责任公司",
    "下属公司",
    "税务师事务所",
    "先与主管区县税务机关就适用路",
    "负责神木至佳县路",
    "纳入集团管理",
    "电力能源类集团",
    "中标通知书",
    "投标保证金",
    "项目经理部",
    "联系人",
    "负责人",
    "代理人",
    "委托人",
]


def sample_name(rng: random.Random) -> str:
    surname = rng.choice(SURNAMES)
    given = rng.choice(GIVEN_NAMES)
    return surname + given


def sample_company(rng: random.Random) -> str:
    prefix = rng.choice(COMPANY_PREFIXES)
    middle = rng.choice(COMPANY_MIDDLES)
    suffix = rng.choice(COMPANY_SUFFIXES)
    return prefix + middle + suffix


def sample_address(rng: random.Random) -> str:
    province = rng.choice(PROVINCES)
    district = rng.choice(DISTRICTS)
    street = rng.choice(STREETS)
    number = rng.randint(1, 999)
    return f"{province}{district}{street}{number}号"


def add_span(text: str, entity: str, label: str, spans: list[dict]) -> None:
    start = text.find(entity)
    if start < 0:
        raise ValueError(f"entity {entity!r} not found in text {text!r}")
    spans.append({"start": start, "end": start + len(entity), "label": label, "entity": entity})


def make_positive(domain: str, rng: random.Random) -> dict:
    company = sample_company(rng)
    person = sample_name(rng)
    address = sample_address(rng)
    patterns = [
        ("{company}的{person}负责本项工作。", ["COMPANY", "PERSON"]),
        ("{company}委托{person}处理相关事项。", ["COMPANY", "PERSON"]),
        ("{person}代表{company}签署文件。", ["PERSON", "COMPANY"]),
        ("{company}位于{address}。", ["COMPANY", "ADDRESS"]),
        ("{person}的办公地址为{address}。", ["PERSON", "ADDRESS"]),
        ("{company}由{person}负责，地址为{address}。", ["COMPANY", "PERSON", "ADDRESS"]),
    ]
    pattern, labels = rng.choice(patterns)
    values = {"company": company, "person": person, "address": address}
    text = pattern.format(**values)
    spans: list[dict] = []
    for label in labels:
        add_span(text, values[label.lower()], label, spans)
    spans.sort(key=lambda span: span["start"])
    return {
        "domain": domain,
        "text": text,
        "review_status": "confirmed",
        "source": "synthetic",
        "spans": spans,
    }


def make_negative(domain: str, rng: random.Random) -> dict:
    text = rng.choice(NEGATIVE_TEXTS)
    suffix = rng.choice([
        "", "。", "，需进一步确认。", "，相关材料已归档。", "，本项目暂不涉及。",
    ])
    full_text = text + suffix
    return {
        "domain": domain,
        "text": full_text,
        "review_status": "confirmed",
        "source": "synthetic",
        "spans": [],
        "hard_negative_reason": "人工确认非实体",
    }


def build(count_per_domain: int, positive_ratio: float, seed: int) -> list[dict]:
    rng = random.Random(seed)
    samples: list[dict] = []
    for domain in DOMAINS:
        positive_count = round(count_per_domain * positive_ratio)
        negative_count = count_per_domain - positive_count
        for _ in range(positive_count):
            samples.append(make_positive(domain, rng))
        for _ in range(negative_count):
            samples.append(make_negative(domain, rng))
    seen = set()
    unique = []
    for sample in samples:
        key = (sample["domain"], sample["text"])
        if key not in seen:
            seen.add(key)
            unique.append(sample)
    return unique


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count-per-domain", type=int, default=120)
    parser.add_argument("--positive-ratio", type=float, default=0.7)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=ROOT / "datasets" / "ner" / "synthetic.jsonl")
    args = parser.parse_args()
    samples = build(args.count_per_domain, args.positive_ratio, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as stream:
        for sample in samples:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"写入 {len(samples)} 条样本到 {args.output}")


if __name__ == "__main__":
    main()
