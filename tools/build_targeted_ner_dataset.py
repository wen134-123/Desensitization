#!/usr/bin/env python3
"""Generate targeted, privacy-safe NER samples for known error patterns."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOMAINS = [
    "bidding_finance", "legal", "finance_audit", "trade_cross_border",
    "medical_health", "hr_organization", "intellectual_property", "government_it",
]

SURNAMES = [
    "张", "李", "王", "刘", "陈", "杨", "赵", "黄", "周", "吴", "徐", "孙",
    "胡", "朱", "高", "林", "何", "郭", "马", "罗", "梁", "宋", "郑", "谢",
    "韩", "唐", "冯", "于", "董", "萧", "程", "曹", "袁", "邓", "许", "傅",
    "沈", "曾", "彭", "吕", "苏", "卢", "蒋", "蔡", "贾", "丁", "魏", "薛",
]
COMPOUND_SURNAMES = [
    "欧阳", "司马", "上官", "诸葛", "东方", "西门", "南宫", "司徒", "皇甫", "令狐",
]
GIVEN_NAMES = [
    "伟", "芳", "娜", "敏", "静", "磊", "军", "洋", "勇", "艳", "杰", "娟",
    "涛", "明", "超", "霞", "平", "刚", "秀兰", "桂英", "文轩", "思远", "振国",
    "佳怡", "雨桐", "宇轩", "浩然", "梓涵", "若曦", "浩宇", "立恒", "书华",
    "嘉树", "明哲", "清扬", "亦然", "泽楷", "思齐", "知行", "望舒", "云舟",
    "晓棠", "一鸣", "立钧", "嘉禾", "书言", "景行", "静姝", "鸿飞", "希言",
    "承宇", "安然", "书瑶", "朗宁", "云舒", "南乔", "君和", "慎行", "松岩",
    "清和", "言蹊", "若谷", "怀瑾", "舒窈", "伯衡", "仲谋", "叔平", "季同",
]

COMPANY_PREFIXES = [
    "华信", "宏远", "蓝海", "某某", "某某", "天工", "中兴", "恒泰", "景明", "瑞成",
    "正弘", "联创", "嘉禾", "博远", "启元", "弘毅", "同和", "兴华", "开元", "德胜",
    "南风", "北望", "东岳", "西岭", "中曜", "久安", "明诚", "致远", "常青", "智汇",
    "云杉", "川江", "青岚", "衡岳", "泰岳", "康平", "永昌", "协和", "晨光", "瀚海",
]
COMPANY_MIDDLES = [
    "建设", "科技", "工程", "咨询", "能源", "环保", "软件", "数据", "医疗", "网络",
    "教育", "传媒", "物流", "贸易", "文化", "信息", "智能", "生物", "法律", "税务",
    "电力", "检测", "设计", "投资", "管理", "服务",
]
COMPANY_SUFFIXES = [
    "有限公司", "有限责任公司", "股份有限公司", "集团有限公司", "事务所",
    "研究院", "研究所", "中心", "会计师事务所", "税务师事务所",
    "律师事务所", "设计院",
    "分公司", "支行", "银行", "事务所分所",
]

PROVINCES = [
    "北京市", "上海市", "天津市", "重庆市", "广州市", "深圳市", "杭州市", "南京市",
    "成都市", "武汉市", "西安市", "苏州市", "郑州市", "长沙市", "青岛市", "合肥市",
]
DISTRICTS = [
    "海淀区", "朝阳区", "浦东新区", "西湖区", "天河区", "武侯区", "雁塔区", "江宁区",
    "南山区", "静安区", "和平区", "江汉区", "金水区", "岳麓区", "市南区", "蜀山区",
]
STREETS = [
    "某某某某某某", "世纪大道", "文三路", "珠江新城华夏路", "小寨西路", "中山路",
    "人民路", "建设大道", "金融街", "科创大道", "云谷路", "望江路", "康宁路",
    "景明街", "开源路", "同和街", "常青街", "启元路", "幸福路", "致远路",
]
BUILDINGS = [
    "某某某某", "金融中心", "科技园研发楼", "创新广场", "商务大厦", "国际中心",
]
ROOM_SUFFIXES = [
    "B座12层", "A座8层", "东塔15层", "西楼601室", "南楼3层", "601室", "1208室",
]

NEGATIVE_TEXTS = [
    "周末", "印花税", "万元", "管理层", "管理费", "路径一", "路径二", "金额页",
    "解除", "计取", "封面", "顾问", "水务", "满足", "主持公司", "有限责任公司",
    "下属公司", "税务师事务所", "全资子公司", "关联公司", "纳入集团管理",
    "电力能源类集团", "中标通知书", "投标保证金", "项目经理部", "联系人", "负责人",
    "代理人", "委托人", "国家税务总局公告2016年第42号",
    "国家税务总局公告2012年第57号", "某某某某某某某某某", "主管税务机关",
    "先与主管区县税务机关就适用路", "负责神木至佳县路", "处理路", "应对思路",
    "国家税务总局", "财政部", "最高人民法院", "国家知识产权局",
    "国家市场监督管理总局", "某某某某某某某某某", "中国注册会计师协会",
    "中国律师协会", "主管税务机关", "招标代理机构", "评标委员会",
    "项目组", "技术负责人", "项目负责人", "质控复核人", "授权代表",
    "经办人", "审核人", "批准人",
]

CONTEXT_PREFIXES = [
    "经复核，", "根据材料，", "项目资料显示，", "会议纪要显示，",
    "评审过程中，", "尽职调查发现，", "合同附件载明，",
]
CONTEXT_SUFFIXES = [
    "，需进一步核实。", "，材料已归档。", "，本项目暂不涉及。",
    "，应按制度执行。", "，不作为评分依据。",
]


def sample_name(rng: random.Random) -> str:
    if rng.random() < 0.15:
        return rng.choice(COMPOUND_SURNAMES) + rng.choice(GIVEN_NAMES)
    return rng.choice(SURNAMES) + rng.choice(GIVEN_NAMES)


def sample_company(rng: random.Random) -> str:
    return rng.choice(COMPANY_PREFIXES) + rng.choice(COMPANY_MIDDLES) + rng.choice(COMPANY_SUFFIXES)


def sample_address(rng: random.Random) -> str:
    building = rng.choice(BUILDINGS)
    room = rng.choice(ROOM_SUFFIXES)
    return (
        rng.choice(PROVINCES) + rng.choice(DISTRICTS) + rng.choice(STREETS)
        + f"{rng.randint(1, 999)}号" + building + room
    )


def add_span(text: str, entity: str, label: str, spans: list[dict]) -> None:
    start = text.find(entity)
    if start < 0:
        raise ValueError(f"entity {entity!r} not found in text {text!r}")
    spans.append({"start": start, "end": start + len(entity), "label": label, "entity": entity})


def positive_sample(domain: str, rng: random.Random) -> dict:
    person = sample_name(rng)
    person2 = sample_name(rng)
    company = sample_company(rng)
    company2 = sample_company(rng)
    address = sample_address(rng)
    templates = [
        ("质控复核{person}", [("PERSON", "person")]),
        ("项目负责人{person}、项目经理{person2}全程参与。", [("PERSON", "person"), ("PERSON", "person2")]),
        ("联系人：{person}；电话：138{phone:08d}。", [("PERSON", "person")]),
        ("姓名：{person} 性别：男 年龄：{age}岁 职务：项目负责人。", [("PERSON", "person")]),
        ("本授权委托书声明：本人{person}，现授权委托{person2}办理本项目事项。", [("PERSON", "person"), ("PERSON", "person2")]),
        ("中标人：{company}。", [("COMPANY", "company")]),
        ("投标人：{company}（盖章）。", [("COMPANY", "company")]),
        ("招标人：{company}。", [("COMPANY", "company")]),
        ("{company}同意提供近三年业绩证明。", [("COMPANY", "company")]),
        ("{company}的{person}负责本项工作。", [("COMPANY", "company"), ("PERSON", "person")]),
        ("{company}与{company2}组成联合体参与本项目。", [("COMPANY", "company"), ("COMPANY", "company2")]),
        ("{company}位于{address}。", [("COMPANY", "company"), ("ADDRESS", "address")]),
        ("注册地址：{address}。", [("ADDRESS", "address")]),
        ("办公地址为{address}。", [("ADDRESS", "address")]),
        ("{person}的办公地址为{address}。", [("PERSON", "person"), ("ADDRESS", "address")]),
        ("{company}由{person}负责，注册地址为{address}。", [("COMPANY", "company"), ("PERSON", "person"), ("ADDRESS", "address")]),
        ("中标候选人：{company}。", [("COMPANY", "company")]),
        ("成交供应商：{company}。", [("COMPANY", "company")]),
        ("服务单位：{company}。", [("COMPANY", "company")]),
        ("代理机构：{company}。", [("COMPANY", "company")]),
        ("发包人：{company}；承包人：{company2}。", [("COMPANY", "company"), ("COMPANY", "company2")]),
        ("{company}、{company2}组成联合体参与本项目。", [("COMPANY", "company"), ("COMPANY", "company2")]),
        ("{company}北京分公司由{person}负责。", [("COMPANY", "company"), ("PERSON", "person")]),
        ("{company}上海分公司位于{address}。", [("COMPANY", "company"), ("ADDRESS", "address")]),
        ("{person}、{person2}均为本项目组成员。", [("PERSON", "person"), ("PERSON", "person2")]),
        ("联系人：{person}，电话：138{phone:08d}。", [("PERSON", "person")]),
        ("签字人：{person}。", [("PERSON", "person")]),
        ("{person}担任项目负责人。", [("PERSON", "person")]),
        ("质控复核人：{person}。", [("PERSON", "person")]),
        ("授权代表：{person}。", [("PERSON", "person")]),
        ("{company}的{person}与{person2}共同签署文件。", [("COMPANY", "company"), ("PERSON", "person"), ("PERSON", "person2")]),
    ]
    pattern, labels = rng.choice(templates)
    values = {
        "person": person,
        "person2": person2,
        "company": company,
        "company2": company2,
        "address": address,
        "phone": rng.randint(10000000, 99999999),
        "age": rng.randint(24, 60),
    }
    text = pattern.format(**values)
    if rng.random() < 0.55:
        text = rng.choice(CONTEXT_PREFIXES) + text
    if rng.random() < 0.75:
        text += rng.choice(CONTEXT_SUFFIXES)
    spans: list[dict] = []
    for label, entity_key in labels:
        entity = values[entity_key]
        add_span(text, entity, label, spans)
    spans.sort(key=lambda span: span["start"])
    return {
        "domain": domain,
        "text": text,
        "review_status": "confirmed",
        "source": "targeted_synthetic",
        "spans": spans,
    }


def negative_sample(domain: str, rng: random.Random) -> dict:
    suffix = rng.choice([
        "", "。", "，需进一步确认。", "，相关材料已归档。", "，本项目暂不涉及。",
        "，应按制度执行。", "，不作为评分依据。",
    ])
    text = rng.choice(NEGATIVE_TEXTS) + suffix
    return {
        "domain": domain,
        "text": text,
        "review_status": "confirmed",
        "source": "targeted_synthetic",
        "spans": [],
        "hard_negative_reason": "上下文确认不是需脱敏实体",
    }


def build(count_per_domain: int, positive_ratio: float, seed: int) -> list[dict]:
    rng = random.Random(seed)
    samples: list[dict] = []
    for domain in DOMAINS:
        positive_count = round(count_per_domain * positive_ratio)
        negative_count = count_per_domain - positive_count
        for _ in range(positive_count):
            samples.append(positive_sample(domain, rng))
        for _ in range(negative_count):
            samples.append(negative_sample(domain, rng))
    unique: dict[tuple[str, str], dict] = {}
    for sample in samples:
        unique.setdefault((sample["domain"], sample["text"]), sample)
    return list(unique.values())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count-per-domain", type=int, default=600)
    parser.add_argument("--positive-ratio", type=float, default=0.8)
    parser.add_argument("--seed", type=int, default=20261126)
    parser.add_argument("--output", type=Path, default=ROOT / "datasets" / "ner" / "targeted.jsonl")
    args = parser.parse_args()
    samples = build(args.count_per_domain, args.positive_ratio, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as stream:
        for sample in samples:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"写入 {len(samples)} 条样本到 {args.output}")


if __name__ == "__main__":
    main()
