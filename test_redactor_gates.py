# -*- coding: utf-8 -*-
"""规则语义门与表 13 空格形态的轻量回归。"""

import redactor
from docx import Document


def categories(text: str) -> list[str]:
    return [hit.category for hit in redactor.detect(text)]


def test_space_grouped_strong_numbers():
    assert categories("身份证号码 110106 1969 0225 3517") == ["IDCARD"]
    assert categories("010-6388 5522") == ["PHONE"]
    hits = redactor.detect("开户账号 1100 0106 2000 5300 8811")
    assert [hit.category for hit in hits] == ["BANK"]


def test_certificate_and_passport_boundary():
    assert categories("资质证书编号 D111006745") == ["CERT"]
    assert categories("（京）JZ安许证字〔2024〕001386") == ["CERT"]
    assert categories("证书号00125Q31204R2M") == ["CERT"]
    assert categories("护照E12345678") == ["IDENTITY"]
    assert categories("证书编号京111201806021357") == ["CERT"]
    assert categories("统一社会信用代码：91110106700258431K") == ["CREDITCODE"]


def test_amount_and_code_semantic_gates():
    assert categories("一、报价汇总 19") == []
    assert categories("240,000") == ["AMOUNT"]
    assert categories("沥青混凝土面层（AC-13）") == []
    assert categories("项目编号 BHXQ-SG-2026-018）招标文件") == ["CODE"]


def test_noncurrency_and_ratio_amount_gates():
    assert categories("6×2,000kW（N+1），双柴油储罐") == []
    assert categories("监控点约23,000个") == []
    assert categories("在院职工：约2,100人") == []
    assert categories("面积 3,200㎡") == []
    assert categories("光缆约6,400芯") == []
    assert categories("一次雷雨夜间2,000条告警") == []
    assert categories("年度服务费（含税）3,948,000") == ["AMOUNT"]
    assert categories("报价占控制价比例94.22%") == ["AMOUNT"]
    assert categories("报价10｜94.22%") == ["AMOUNT"]


def test_v6_percent_and_technical_metric_gates():
    assert categories("增值税税率6%") == []
    assert categories("总表与分表误差＜2%") == []
    assert categories("人工成本上调超过5%按合同协商") == []
    assert categories("组件复用率约40%") == []
    assert categories("报价合计占比100%") == []
    assert categories("市级事项1,862项") == []
    assert categories("接口QPS峰值2,000") == []
    assert categories("下浮率6.0%") == ["AMOUNT"]
    assert categories("报价占控制价比例94.22%") == ["AMOUNT"]
    assert categories("资产负债率低于40%") == ["AMOUNT"]
    assert categories("合同保证金人民币玖拾伍万元整") == ["AMOUNT"]


def test_contract_amount_column_is_separated(tmp_path):
    document = Document()
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目名称"
    table.cell(0, 1).text = "合同额（万元）"
    table.cell(1, 0).text = "临江政务服务平台"
    table.cell(1, 1).text = "3,980"
    path = tmp_path / "contract.docx"
    document.save(str(path))
    analysis = redactor.analyze_document(path, use_smart=False)
    by_cat = {finding["category"]: finding["text"] for finding in analysis.findings}
    assert by_cat.get("PROJECTNAME") == "临江政务服务平台"
    assert by_cat.get("CONTRACT") == "3,980"


def test_datacenter_boundary_gates():
    assert categories("维护周期：大修按厂家") == []
    assert categories("类别：UPS厂家") == []
    assert categories("双仓：贵司仓+我方包") == []
    assert categories("季保｜皮带张紧与润滑") == []
    assert categories("本方案章节：柴发章") == []
    assert categories("雷季｜SPD状态巡检") == []


def test_company_pronoun_boundary():
    hits = redactor.detect("我方中昇智控科技有限公司", use_smart=False)
    assert [hit.text for hit in hits if hit.category == "COMPANY"] == ["中昇智控科技有限公司"]


def test_person_domain_stopwords():
    stopwords = {"乔木", "杜鹃"}
    assert redactor.detect("乔木", domain_stopwords=stopwords) == []
    assert redactor.detect("杜鹃", domain_stopwords=stopwords) == []
