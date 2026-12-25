# -*- coding: utf-8 -*-
"""规则语义门与表 13 空格形态的轻量回归。"""

import redactor
from docx import Document
from docx.shared import Length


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
    assert categories("报价占控制价比例94.22%") == ["RATIO_DERIVED"]
    assert categories("报价10｜94.22%") == ["AMOUNT"]


def test_v6_percent_and_technical_metric_gates():
    assert categories("增值税税率6%") == []
    assert categories("总表与分表误差＜2%") == []
    assert categories("人工成本上调超过5%按合同协商") == []
    assert categories("组件复用率约40%") == []
    # 合计行占比按口径归构成占比（RATIO_COST）并遮蔽，不再豁免
    assert categories("报价合计占比100%") == ["RATIO_COST"]
    assert categories("市级事项1,862项") == []
    assert categories("接口QPS峰值2,000") == []
    assert categories("下浮率6.0%") == ["RATIO_DERIVED"]
    assert categories("报价占控制价比例94.22%") == ["RATIO_DERIVED"]
    # v7 叙事门禁：资质门槛表述中的资产负债率不作为金额脱敏
    assert categories("资产负债率低于40%") == []
    # v8 金额细分：保证金归入 AMOUNT_DEPOSIT
    assert categories("合同保证金人民币玖拾伍万元整") == ["AMOUNT_DEPOSIT"]


def test_v7_narrative_and_domain_gates():
    assert categories("资产负债率低于45%") == []
    assert categories("占比:6.2%") == ["RATIO_COST"]
    assert categories("黄河路-酒厂路") == ["PUBLIC_PLACE"]
    assert categories("河阳市公安局交通警察支队") == ["GOV_UNIT"]
    assert categories("本片区共34个路口") == []
    assert categories("全市326个灯控路口") == []
    assert categories("TC-001") == []
    assert categories("LT-YW-2026-016") == ["CODE"]


def test_v8_material_workorder_and_tender_codes():
    for value in ("PE100", "HDPE100", "DN400", "Q235", "HRB400", "C30", "M10"):
        assert categories(value) == []
    assert categories("管径 DN400 与材料 PE100") == []
    assert categories("工单编号 LC-004") == []
    assert categories("用例编号 TC-012") == []
    assert categories("招标编号 LC-SW-2026-021") == ["CODE"]
    assert categories("招标编号 HY-JT-2026-036") == ["CODE"]


def test_v8_road_person_and_generic_company_gates():
    assert categories("凤鸣路") == []
    assert categories("吕梁西街") == []
    assert categories("城南—夏荷路大学路段") == []
    assert categories("原厂提供保修") == []
    assert categories("水厂出厂检测") == []


def test_v8_range_and_scale_gates():
    assert categories("莲塘—龙塘号街区") == []
    assert categories("全长1,860公里") == []
    assert categories("受益人口12万人") == []
    assert categories("新增消防设施350套") == []
    assert categories("城镇排水管道维护技术规范") == []


def test_v8_amount_category_priority(tmp_path):
    assert categories("合同保证金人民币玖拾伍万元整") == ["AMOUNT_DEPOSIT"]
    assert categories("保证金 50,000元") == ["AMOUNT_DEPOSIT"]

    document = Document()
    table = document.add_table(rows=2, cols=3)
    for column, text in enumerate(("项目", "投标报价（元）", "注册资本（万元）")):
        table.cell(0, column).text = text
    for column, text in enumerate(("供水管网", "41,832,000", "5,000")):
        table.cell(1, column).text = text
    path = tmp_path / "amount_priority.docx"
    document.save(str(path))
    analysis = redactor.analyze_document(path, use_smart=False)
    by_cat = {finding["category"]: finding["text"] for finding in analysis.findings}
    assert by_cat.get("AMOUNT") == "41,832,000"
    assert by_cat.get("REG_CAPITAL") == "5,000"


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


def test_v11_bank_label_and_branch_hits():
    assert categories("授信银行：中国工商银行苏州工业园区支行。") == ["BANK_BRANCH"]
    assert categories("开户银行：招商银行北京建国路支行。") == ["BANK_BRANCH"]
    assert redactor.star_mask("授信银行", "COMPANY") != "授信****"


def test_v11_bank_branch_vocab_category():
    assert redactor.parse_category("银行分支机构") == "BANK_BRANCH"
    assert redactor.parse_category("营业部") == "BANK_BRANCH"
    assert redactor.parse_category("不存在的类别") == "COMPANY"


def test_v11_company_star_preserves_administration():
    assert redactor.star_mask("某装备制造上市公司", "COMPANY") == "********"
    assert redactor.star_mask("泽川市供水有限公司", "COMPANY") == "泽川市****"
    assert redactor.star_mask("江苏省水利工程有限公司", "COMPANY") == "江苏省****"
    assert redactor.star_mask("北京某某科技有限公司", "COMPANY") == "北京****"


def test_v11_invoice_labels_and_short_codes():
    hits = redactor.detect("发票号码 320225113088 / 08765432", use_smart=False)
    assert [(hit.text, hit.category) for hit in hits] == [
        ("320225113088", "FINANCE"),
        ("08765432", "FINANCE"),
    ]
    assert categories("票据号码 08765432", ) == ["FINANCE"]
    assert categories("数量 08765432 件") == []


def test_v11_context_person_rules():
    hits = redactor.detect("委托乙方指派林知夏律师、律师助理方晓桐担任代理人。", use_smart=False)
    assert [(hit.text, hit.category) for hit in hits] == [
        ("林知夏", "PERSON"),
        ("方晓桐", "PERSON"),
    ]
    hits = redactor.detect("签约代表林知夏（签字），见证人王大力。", use_smart=False)
    assert [(hit.text, hit.category) for hit in hits] == [
        ("林知夏", "PERSON"),
        ("王大力", "PERSON"),
    ]
    assert categories("招标代理机构联系人王强。") == ["PERSON"]
    assert redactor.detect("我们按照王大力提出的方案执行。", use_smart=False) == []


def test_person_domain_stopwords():
    stopwords = {"乔木", "杜鹃"}
    assert redactor.detect("乔木", domain_stopwords=stopwords) == []
    assert redactor.detect("杜鹃", domain_stopwords=stopwords) == []


def test_c2_corroborating_group_is_self_consistent(tmp_path):
    document = Document()
    table = document.add_table(rows=2, cols=5)
    headers = ("项目", "投标报价（元）", "控制价（元）", "下浮率", "占控制价")
    values = ("云枢运维", "47,600,000", "51,200,000", "7.0%", "93.0%")
    for column, text in enumerate(headers):
        table.cell(0, column).text = text
    for column, text in enumerate(values):
        table.cell(1, column).text = text
    path = tmp_path / "price_group.docx"
    document.save(str(path))

    document = Document(path)
    amount_modes, _, role_anchors = redactor._table_semantics(document)
    assert set(role_anchors[key]["role"] for key in role_anchors) >= {
        "bid_price", "control_price", "ratio_off", "ratio_of_control"
    }

    result = redactor.redact_document(path, tmp_path / "out", mode="realistic", use_smart=False)
    mapping_path = result["outputs"]["mapping"]
    consistency = redactor.check_mapping_consistency(mapping_path)
    assert consistency["passed"] is True
    assert consistency["checked_formulae"] >= 2


def test_c2_derived_group_is_self_consistent(tmp_path):
    document = Document()
    table = document.add_table(rows=3, cols=3)
    for column, text in enumerate(("成本项", "金额（元）", "占比")):
        table.cell(0, column).text = text
    rows = (("人工", "700,000", "70.0%"), ("材料", "300,000", "30.0%"))
    for row_index, values in enumerate(rows, 1):
        for column, text in enumerate(values):
            table.cell(row_index, column).text = text
    path = tmp_path / "cost_group.docx"
    document.save(str(path))

    result = redactor.redact_document(path, tmp_path / "out", mode="realistic", use_smart=False)
    items = {item["original"]: item for item in result["items"]
             if item["category"] in {"AMOUNT", "RATIO_COST"}}
    assert items["700,000"]["role"] == "cost_item"
    assert items["70.0%"]["role"] == "cost_ratio"
    consistency = redactor.check_mapping_consistency(result["outputs"]["mapping"])
    assert consistency["passed"] is True
    assert consistency["checked_formulae"] >= 2


def test_v7_table_role_categories(tmp_path):
    document = Document()
    table = document.add_table(rows=2, cols=4)
    headers = ("指标", "资产负债率", "占比", "注册资本（万元）")
    values = ("情况", "38.6%", "6.2%", "5,000")
    for column, text in enumerate(headers):
        table.cell(0, column).text = text
    for column, text in enumerate(values):
        table.cell(1, column).text = text
    path = tmp_path / "finance_metrics.docx"
    document.save(str(path))

    analysis = redactor.analyze_document(path, use_smart=False)
    by_cat = {finding["category"]: finding["text"] for finding in analysis.findings}
    assert by_cat.get("FINANCE_METRIC") == "38.6%"
    assert by_cat.get("RATIO_COST") == "6.2%"
    assert by_cat.get("REG_CAPITAL") == "5,000"


def test_code_prefix_route_table():
    def hit(text: str):
        return redactor.detect(text)[0]

    assert hit("JG-350102-0102").category == "ORGCODE"
    assert hit("MA2T1U3V-4").category == "ORGCODE"
    assert hit("文书/业务编号：SLSB-YZ-2026-0312").category == "DOCNO"
    assert hit("项目代号 ZK-HbA1c-2026-0073-B1").category == "CODE"
    # 字段标签明确时按标签路由，不因前缀未知降级
    assert hit("项目编号 BHXQ-SG-2026-018").category == "CODE"
    assert hit("项目编号 BHXQ-SG-2026-018").confidence == "high"


def test_code_prefix_unmatched_review():
    unmatched = redactor.detect("票据编号 ZZZ-2026-0001")[0]
    assert unmatched.category == "CODE"
    assert unmatched.confidence == "medium"
    assert unmatched.route == "unmatched"


def test_v9_code_routes_finance_cert_and_subpackage():
    assert redactor.detect("JCC-2026-1126")[0].category == "FINANCE"
    assert redactor.detect("FZ-QH-2024-0126")[0].category == "CERT"
    assert redactor.detect("CG-QH-2026-0237-P1")[0].category == "CODE"
    assert redactor.detect("证照编号 330106100024680")[0].category == "CERT"


def test_v9_medium_company_masked_for_review():
    hit = {"category": "COMPANY", "source": "智能", "confidence": "medium",
           "text": "清和县教学设备质量检测站"}
    factory = redactor.ReplacementFactory("placeholder", {}, "", "balanced", False)
    replacement = factory.get("COMPANY", hit["text"], "medium", hit)
    assert replacement == "█" * len(hit["text"])
    assert factory.items[0]["review_status"] == "pending"


def test_v9_amount_table_does_not_fall_into_finance_metric(tmp_path):
    document = Document()
    table = document.add_table(rows=3, cols=3)
    for column, text in enumerate(("序号", "费用/报价项目", "金额（模拟）")):
        table.cell(0, column).text = text
    for row, values in enumerate((("1", "设备购置费", "686.40"), ("2", "培训服务费", "24.60")), 1):
        for column, text in enumerate(values):
            table.cell(row, column).text = text
    path = tmp_path / "amounts.docx"
    document.save(str(path))

    analysis = redactor.analyze_document(path, use_smart=False)
    categories = {finding["text"]: finding["category"] for finding in analysis.findings}
    assert categories.get("686.40") == "AMOUNT"
    assert "FINANCE_METRIC" not in categories.values()


def test_v9_generic_purchase_list_not_projectname(tmp_path):
    document = Document()
    table = document.add_table(rows=2, cols=3)
    for column, text in enumerate(("子包编号", "采购内容", "预算（万元）")):
        table.cell(0, column).text = text
    for column, text in enumerate(("P1", "实训管理软件、数控装置、PLC 实训台、工位桌椅", "686.40")):
        table.cell(1, column).text = text
    path = tmp_path / "generic_list.docx"
    document.save(str(path))

    analysis = redactor.analyze_document(path, use_smart=False)
    assert not any(finding["category"] == "PROJECTNAME" for finding in analysis.findings)


def test_v9_vocational_center_is_gov_unit():
    hits = redactor.detect("采购人：临江市清和县职业教育中心")
    assert [(hit.category, hit.text) for hit in hits] == [
        ("GOV_UNIT", "临江市清和县职业教育中心")]


def test_v10_table_header_not_person():
    # 表格里「姓名」当锚点、单元格本身是表头字段时，不能把表头拼成人名
    for header in ("时间", "职称", "毕业学校", "学历", "主要经历", "现所在机构或部门"):
        assert redactor.detect_with_context(header, "表格｜姓名：") == [], header
    # 真实姓名不受影响
    hits = redactor.detect_with_context("朱虹", "表格｜姓名：")
    assert [(hit.category, hit.text) for hit in hits] == [("PERSON", "朱虹")]
    # 角色锚点后接「签字或盖章」这类人造词也不能当人名
    assert redactor.detect("授权代表：               签字或盖章") == []


def test_v10_person_terms_reclassified_and_dropped():
    # 客户名单里的品牌短名不是人名，按公司口径处理
    hits = [redactor.Hit(0, 2, "PERSON", "万科"),
            redactor.Hit(3, 7, "PERSON", "华龙证券")]
    assert [h.category for h in redactor._reclassify_company_terms(hits)] == ["COMPANY", "COMPANY"]
    # 泛称/评价语不能被判成人名
    for word in ("房地产业", "金融客户", "陈述较好", "陈述一般", "管好税", "后方"):
        assert not any(h.category == "PERSON"
                       for h in redactor.detect_with_context(word, "表格｜姓名：")), word


def test_v11_line_height_units():
    # 固定行距返回 Length(EMU)，必须换算成 pt；原样输出会变成 35 万倍行距撑出空白页
    assert redactor._css_line_height(Length(355600)) == "28.00pt"
    assert redactor._css_line_height(1.5) == "1.5"
    assert redactor._css_line_height(355600) == ""
    assert redactor._css_line_height(None) == ""


def test_v12_company_phrases_not_company():
    # 描述句/量词短语不是公司名（国开证券标书里成片出现）
    for phrase in ("特大型企业集团", "省市开设10家证券营业部", "省市开设24家分公司",
                   "四大会计师事务所", "海外上市公司", "国内知名大型企业集团",
                   "大型集团", "中税风控专家团队"):
        assert not any(h.category == "COMPANY" for h in redactor.detect(phrase)), phrase
    # 真实公司名不受影响
    assert redactor._company_ok("中国长城资产管理股份有限公司北京分公司")
    assert redactor._company_ok("山东重工集团山重融资租赁有限公司")

