# -*- coding: utf-8 -*-
"""
标书脱敏核心引擎 v3（纯本地，数据不出本机）

识别层：
  1. 用户词库 / 补充敏感词（最高优先级）
  2. 正则硬规则：邮箱、身份证、手机/座机、银行卡/账号、统一社会信用代码、
     报价金额（含大写金额）、项目编号/代号、地址、公司/单位、职务后的人名
  3. 本地智能识别：jieba 词性标注（可选，纯本地，无需联网）补人名/公司
  4. 白名单：明确不脱的词，优先级最高

替换层：
  - placeholder 占位符：【公司A】【人名A】…… 可读、可靠、可逆（推荐）
  - realistic   拟真伪装：生成格式一致的虚构值，同样可逆
  - star        星号遮盖（不可逆）
  - delete      严格删除（不可逆）

使用（Web 工作台）：

python webapp.py
命令行：
    python redactor.py redact 样本标书.docx --vocab vocab.txt
    python redactor.py redact 样本标书.docx --mode realistic --password 口令
    python redactor.py restore 样本标书_脱敏.docx --mapping 样本标书_映射.enc --password 口令 -o 还原.docx
"""

from __future__ import annotations

ENGINE_VERSION = "3.0"

import argparse
import base64
import copy
import json
import logging
import os
import random
import re
import hashlib
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional

from docx import Document
from docx.oxml.ns import qn
from docx.shared import RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from ner_filters import _keep_address, _keep_company, _keep_person, COMMON_BLACKLIST, PERSON_BLACKLIST

try:
    from cryptography.fernet import Fernet, InvalidToken
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    HAS_CRYPTO = True
except ImportError:  # pragma: no cover
    HAS_CRYPTO = False
    Fernet = None  # type: ignore
    InvalidToken = Exception  # type: ignore


# =====================================================================
# 一、类别定义
# =====================================================================
CATEGORIES = {
    "COMPANY": "公司/单位",
    "PERSON": "人名",
    "PHONE": "电话",
    "IDCARD": "身份证",
    "BANK": "银行卡/账号",
    "EMAIL": "邮箱",
    "ADDRESS": "地址",
    "AMOUNT": "报价/金额",
    "CONTRACT": "合同额",
    "RATIO_DERIVED": "报价派生比例",
    "RATIO_COST": "构成占比",
    "FINANCE_METRIC": "财务指标",
    "REG_CAPITAL": "注册资本",
    "AMOUNT_DEPOSIT": "保证金",
    "MATERIAL_SPEC": "材料规格",
    "GOV_UNIT": "机关单位",
    "PUBLIC_PLACE": "路口/公共地名",
    "CODE": "项目代号",
    "CREDITCODE": "信用代码",
    "IDENTITY": "护照/年龄",
    "CONTACT": "邮编/网址/社交",
    "ORGCODE": "机构编码",
    "DOCNO": "文书/业务编号",
    "PROJECTNAME": "项目名称",
    "FINANCE": "证券/票据",
    "CERT": "证照编号",
    "VEHICLE": "车辆标识",
    "DATE": "日期",
    "BRAND": "产品/品牌",
    "BANK_BRANCH": "银行分支机构",
}
CAT_CN = CATEGORIES

CATEGORY_POLICIES = {
    "DATE": "low_sensitivity",
    "BANK_BRANCH": "low_sensitivity",
    "PUBLIC_PLACE": "low_sensitivity",
}
CAT_ORDER = list(CATEGORIES)
ZH2EN = {
    "公司": "COMPANY", "单位": "COMPANY", "机构": "COMPANY", "公司名": "COMPANY",
    "人名": "PERSON", "姓名": "PERSON", "人员": "PERSON",
    "电话": "PHONE", "手机": "PHONE", "联系方式": "PHONE",
    "身份证": "IDCARD", "证件": "IDCARD", "证件号": "IDCARD",
    "银行": "BANK", "银行卡": "BANK", "账号": "BANK", "帐号": "BANK", "账户": "BANK",
    "邮箱": "EMAIL", "邮件": "EMAIL", "电子邮件": "EMAIL",
    "地址": "ADDRESS", "住址": "ADDRESS", "住所": "ADDRESS",
    "报价": "AMOUNT", "金额": "AMOUNT", "价格": "AMOUNT", "总价": "AMOUNT",
    "合同额": "CONTRACT", "合同金额": "CONTRACT",
    "报价派生": "RATIO_DERIVED", "下浮率": "RATIO_DERIVED", "占控制价": "RATIO_DERIVED",
    "构成占比": "RATIO_COST", "成本占比": "RATIO_COST",
    "财务指标": "FINANCE_METRIC", "资产负债率": "FINANCE_METRIC", "研发投入占比": "FINANCE_METRIC",
    "注册资本": "REG_CAPITAL",
    "保证金": "AMOUNT_DEPOSIT",
    "材料规格": "MATERIAL_SPEC", "材料牌号": "MATERIAL_SPEC", "管径": "MATERIAL_SPEC",
    "机关单位": "GOV_UNIT", "支队": "GOV_UNIT", "大队": "GOV_UNIT", "委员会": "GOV_UNIT",
    "路口": "PUBLIC_PLACE", "路段": "PUBLIC_PLACE", "公共地名": "PUBLIC_PLACE",
    "代号": "CODE", "编号": "CODE", "项目代号": "CODE", "项目编号": "CODE",
    "项目名称": "PROJECTNAME", "工程名称": "PROJECTNAME",
    "信用代码": "CREDITCODE", "统一社会信用代码": "CREDITCODE",
    "护照": "IDENTITY", "证件照": "IDENTITY", "年龄": "IDENTITY",
    "邮编": "CONTACT", "网址": "CONTACT", "社交": "CONTACT", "IP": "CONTACT", "MAC": "CONTACT",
    "机构代码": "ORGCODE", "邓白氏": "ORGCODE", "DUNS": "ORGCODE",
    "案号": "DOCNO", "发文字号": "DOCNO", "订单号": "DOCNO", "专利": "DOCNO", "业务编号": "DOCNO",
    "证券": "FINANCE", "发票": "FINANCE", "不动产": "FINANCE", "股票": "FINANCE",
    "证照": "CERT", "资质": "CERT", "许可": "CERT", "证书": "CERT",
    "车牌": "VEHICLE", "车架号": "VEHICLE", "VIN": "VEHICLE",
    "日期": "DATE", "品牌": "BRAND", "产品": "BRAND",
    "银行分支机构": "BANK_BRANCH", "支行": "BANK_BRANCH", "分行": "BANK_BRANCH",
    "营业部": "BANK_BRANCH", "网点": "BANK_BRANCH",
    "白名单": "WHITELIST", "WHITELIST": "WHITELIST",
}

STRATEGY_CN = {
    "none": "不需脱敏", "fake": "假名替换", "star": "星号遮盖",
    "mask": "涂色遮罩", "delete": "严格删除",
}
STRATEGY_ALIAS = {
    "none": "none", "keep": "none", "不脱敏": "none", "不需脱敏": "none",
    "fake": "fake", "假名": "fake", "占位符": "fake", "拟真": "fake",
    "placeholder": "fake", "realistic": "fake", "replace": "fake",
    "star": "star", "星号": "star", "遮盖": "star",
    "delete": "delete", "删除": "delete", "抹除": "delete", "严格删除": "delete",
    "mask": "mask", "遮罩": "mask", "涂色": "mask", "涂色遮罩": "mask",
}

MODE_CN = {"placeholder": "占位符", "realistic": "拟真伪装"}
LOGGER = logging.getLogger(__name__)


def parse_category(value: str, default: str = "COMPANY") -> str:
    value = (value or "").strip()
    if not value:
        return default
    key = value.upper()
    if key in CATEGORIES:
        return key
    hit = ZH2EN.get(value)
    if hit:
        return hit
    LOGGER.warning("parse_category: 未知类别名 %r，按 %s 处理", value, default)
    return default


# =====================================================================
# 二、基础校验工具
# =====================================================================
def luhn_ok(num: str) -> bool:
    digits = re.sub(r"\D", "", num)
    if not 13 <= len(digits) <= 19:
        return False
    total, dbl = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if dbl:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        dbl = not dbl
    return total % 10 == 0


def luhn_check_digit(prefix: str) -> str:
    """给前 N-1 位补 Luhn 校验位"""
    total, dbl = 0, True
    for ch in reversed(prefix):
        d = int(ch)
        if dbl:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        dbl = not dbl
    return str((10 - total % 10) % 10)


def idcard_ok(num: str) -> bool:
    if len(num) == 15 and num.isdigit():
        return True
    if len(num) != 18:
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check = "10X98765432"
    try:
        return check[sum(int(a) * b for a, b in zip(num[:17], weights)) % 11] == num[-1].upper()
    except ValueError:
        return False


def idcard_check_digit(body17: str) -> str:
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check = "10X98765432"
    return check[sum(int(a) * b for a, b in zip(body17, weights)) % 11]


USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_WEIGHTS = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]


def uscc_ok(code: str) -> bool:
    if len(code) != 18 or any(c not in USCC_CHARS for c in code):
        return False
    total = sum(USCC_CHARS.index(c) * w for c, w in zip(code[:17], USCC_WEIGHTS))
    expected = USCC_CHARS[(31 - total % 31) % 31]
    return code[-1] == expected


def uscc_check_digit(body17: str) -> str:
    total = sum(USCC_CHARS.index(c) * w for c, w in zip(body17, USCC_WEIGHTS))
    return USCC_CHARS[(31 - total % 31) % 31]


def tag_letter(i: int) -> str:
    """0→A, 25→Z, 26→AA"""
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    out = ""
    i += 1
    while i > 0:
        i, rem = divmod(i - 1, 26)
        out = letters[rem] + out
    return out


def _occurrence_key(category: str, text: str, record_index: int, start: int) -> str:
    raw = f"{category}\0{text}\0{record_index}\0{start}".encode("utf-8")
    return "occ:" + hashlib.sha256(raw).hexdigest()[:20]


def _paragraph_location_key(paragraph: Paragraph) -> str:
    try:
        root = paragraph._p.getroottree()
        return root.getpath(paragraph._p)
    except Exception:
        return f"node:{paragraph._p}"


def _docx_occurrence_indices(doc) -> dict[str, int]:
    indices: dict[str, int] = {}
    for index, paragraph in enumerate(iter_paragraphs(doc)):
        indices[_paragraph_location_key(paragraph)] = index
    return indices


def _table_person_candidates(doc) -> dict[str, list[tuple[int, int, str]]]:
    """从表头含「姓名/人员/成员/负责人」的表格列提取确定性人名候选。

    单元格里常有多人（如「司砚航、步泠辰」），按分隔符拆开逐人识别；
    否则整格长度超限会被整体丢弃，导致表格人名整列漏遮。
    """
    candidates: dict[str, list[tuple[int, int, str]]] = {}
    headers = ("姓名", "人员", "成员", "负责人", "代表人", "经办人", "审核人", "编制人")
    strip_chars = " \t\r\n，。；：、,.;:!?！？（）()《》【】[]{}"
    for tbl_element in doc.element.body.iter(qn("w:tbl")):
        table = Table(tbl_element, doc)
        rows = table.rows
        if not rows:
            continue
        header_index = -1
        person_column = -1
        for row_index, row in enumerate(rows[:3]):
            for column_index, cell in enumerate(row.cells):
                text = paragraph_text(cell.paragraphs[0]) if cell.paragraphs else cell.text
                if any(header in text for header in headers):
                    header_index = row_index
                    person_column = column_index
                    break
            if person_column >= 0:
                break
        if header_index < 0 or person_column < 0:
            continue
        for row in rows[header_index + 1:]:
            cells = row.cells
            if person_column >= len(cells):
                continue
            for para in cells[person_column].paragraphs:
                text = paragraph_text(para)
                if not text.strip() or text.strip().isdigit():
                    continue
                for name in re.split(r"[、,，/／;；\s（）()]+", text):
                    name = name.strip(strip_chars)
                    if not 2 <= len(name) <= 4 or not _person_ok(name, require_surname=True):
                        continue
                    start = text.find(name)
                    if start < 0:
                        continue
                    key = _paragraph_location_key(para)
                    span = (start, start + len(name), name)
                    spans = candidates.setdefault(key, [])
                    if span not in spans:
                        spans.append(span)
    return candidates


def _merge_person_table_hits(
    hits: list[Hit], text: str, table_spans: list[tuple[int, int, str]] | None
) -> list[Hit]:
    for start, end, value in table_spans or []:
        if start < 0 or end > len(text) or text[start:end] != value:
            continue
        overlapping = [hit for hit in hits if hit.start < end and hit.end > start]
        for hit in overlapping:
            if hit.category == "PERSON":
                hits.remove(hit)
        if not any(hit.start < end and hit.end > start for hit in hits):
            hits.append(Hit(start, end, "PERSON", value, "表格", "high"))
    return sorted(_reclassify_company_terms(hits), key=lambda hit: hit.start)


def _assign_occurrence_keys(hits: list[Hit], text: str, record_index: int) -> list[Hit]:
    for hit in hits:
        hit.occurrence_key = _occurrence_key(
            hit.category, hit.text, record_index, hit.start)
    return hits


# =====================================================================
# 三、词库 / 补充敏感词
# =====================================================================
def parse_word_spec(spec: str) -> tuple[list[tuple[str, str]], list[str]]:
    """解析 `类别|词` 多行文本，返回 (词库, 白名单)。类别可中英文。"""
    vocab: list[tuple[str, str]] = []
    whitelist: list[str] = []
    for raw in (spec or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            cat, word = line.split("|", 1)
        elif "｜" in line:
            cat, word = line.split("｜", 1)
        else:
            cat, word = "COMPANY", line
        cat = parse_category(cat.strip(), "COMPANY")
        word = word.strip()
        if not word:
            continue
        if cat == "WHITELIST":
            whitelist.append(word)
        else:
            vocab.append((word, cat))
    # 长词优先，避免「中国银行」先于「中国银行北京分行」命中
    vocab.sort(key=lambda x: len(x[0]), reverse=True)
    whitelist.sort(key=len, reverse=True)
    return vocab, whitelist


def load_vocab(path: Optional[Path]) -> tuple[list[tuple[str, str]], list[str]]:
    if not path:
        return [], []
    try:
        return parse_word_spec(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], []


# =====================================================================
# 四、识别层
# =====================================================================
@dataclass
class Hit:
    start: int
    end: int
    category: str
    text: str
    source: str = "规则"
    confidence: str = "high"
    occurrence_key: str = ""
    role: str | None = None
    anchor: dict | None = None
    policy: str | None = None
    route: str = ""

    @property
    def key(self) -> str:
        return f"{self.category}|{self.text}"


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
IDCARD_RE = re.compile(r"(?<!\d)(\d{17}[\dXx]|\d{15})(?!\d)")
MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
LANDLINE_RE = re.compile(
    r"(?<!\d)(?:0\d{2}\d{7,8}(?:[-－—]\d{1,6})?"
    r"|0\d{2,3}[-－—]\d{7,8}(?:[-－—]\d{1,6})?"
    r"|0\d{2,3}[-－—]\d{3,4}\s?\d{4}"
    r"|400[-－—]?\d{3}[-－—]?\d{4}|800[-－—]?\d{3}[-－—]?\d{4})(?!\d)")
BANK_CARD_RE = re.compile(r"(?<![\d])(?:\d[ -]?){13,19}(?![\d])")
BANK_LABEL_RE = re.compile(
    r"(?:银行账号|银行帐号|开户账号|开户帐号|银行账户|银行帐户|账号|帐号|卡号|账户|帐户)"
    r"[ \t]*[:：]?[ \t]*([0-9][0-9 \t\-－]{8,26})")
# 平台/登录类账号不是银行账号，单独判为 CONTACT，避免被「账号」锚点拉进银行卡桶
PLATFORM_ACCOUNT_RE = re.compile(
    r"(?:交易平台账号|交易平台帐号|平台账号|平台帐号|登录账号|登录帐号|系统账号|投标账号|会员账号)"
    r"[ \t]*[:：]?[ \t]*([A-Za-z0-9][A-Za-z0-9_\-]{5,23})")
# 统一社会信用代码字符集：0-9 + A-Z 去掉 I/O/S/V/Z，含 L
USCC_RE = re.compile(r"(?<![0-9A-Z])[0-9A-HJ-NP-RT-UW-Y]{18}(?![0-9A-Z])")
# 宽松兜底：业务系统里常见的合成/占位信用代码可能含 Z/S 等非国标字符，
# 此时国标字符集正则整体匹配不到，会被静默漏遮。只要紧邻「信用代码」字段锚点，
# 就按完整 18 位字母数字串判型（校验位不再作为唯一边界），保证检出即回填。
USCC_LOOSE_RE = re.compile(r"(?<![0-9A-Za-z])[0-9A-Z]{18}(?![0-9A-Za-z])")
CURRENCY_AMOUNT_RE = re.compile(
    r"(?:[￥¥]|(?:人民币|RMB))\s?(?:\d{1,3}(?:[,，]\d{3})+|\d+)"
    r"(?:\.\d{1,2})?[ \t]*(?:万元|万|元)?")
AMOUNT_LABEL_RE = re.compile(
    r"(?:投标报价|报价|总报价|合同价|合同总价|中标价|成交价|总价|金额|保证金|预算|控制价|限价|单价)"
    r"[^\d\n]{0,12}(\d{1,3}(?:[,，]\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
    r"[ \t]*(万元|万|元)?")
FORMATTED_AMOUNT_RE = re.compile(
    r"(?<![\d.,，])(?:\d{1,3}(?:[,，]\d{3}){2,})(?:\.\d{1,2})?(?![\d.,，])")
AMOUNT_UNIT_RE = re.compile(
    r"(?<![\d.,，])(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d{1,2})?\s*(?:亿元|万元|元)(?![/%])")
AMOUNT_COMMA_RE = re.compile(
    r"(?<![\d.,，])(?:\d{1,3}(?:[,，]\d{3})+)(?:\.\d{1,2})?(?![\d.,，/%])")
AMOUNT_NONCURRENCY_UNIT_RE = re.compile(
    r"\s*(?:[约至≥≤±]?[0-9.]*[×xX*]?\s*)?"
    r"(?:人次|公里|千米|平方米|㎡|m²|吨|万人|kW|MW|kWh|芯|机架|床位|张|人|名|个|条目|条|套|处|台|件|批|次|点|格|路|间|层|项|QPS)"
    r"(?![元万元亿])", re.I)
AMOUNT_FINANCE_PAT = re.compile(
    r"金额|费用|单价|总价|合计|成本|利润|税[费率额]|注册资本|营业收入|净利润|"
    r"经营现金流|现金流|服务费|含税|报价|控制价|下浮率|占比|比例|折扣")
AMOUNT_NONFINANCE_PAT = re.compile(
    r"面积|床位|规模|数量|容量|点数|人次|芯数|定员|机架|考核目标|SLA|"
    r"编制依据|评分|应急|质控|业绩|服务内容|履约状态")
# 表头显式带货币单位（（元）/（万元）/（亿元））的列 = 金额类，
# 单元格即使是无单位的裸数字也必须按 AMOUNT 回填（P2-7 口径）。
AMOUNT_HEADER_UNIT_PAT = re.compile(
    r"[（(]\s*(?:万元|亿元|元整|元|万|人民币)\s*[)）]|万元|亿元")
BARE_NUMBER_RE = re.compile(r"\d{1,3}(?:[,，]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
PERCENT_AMOUNT_RE = re.compile(
    r"(?<![0-9.%％])(?:[≥≤]?)(?:\d{1,3}(?:\.\d{1,2})?)(?:%|％)(?![0-9%])")
PERCENT_NARRATIVE_EXEMPT_RE = re.compile(
    r"(?:低于|不超过|超过|小于|大于|约)\s*[≥≤]?\s*$")
PERCENT_SENSITIVE_RE = re.compile(
    r"下浮率|占控制价|报价占|控制价|成本占比|研发投入占比|资产负债率|毛利率|利润率")
PERCENT_EXEMPT_RE = re.compile(
    r"增值税|税率|误差|精度|偏差|阈值|超过|上调|低于|不超过|＜|履约保证金")
PERCENT_TECHNICAL_RATE_RE = re.compile(r"[\u4e01-\u9fa5]{0,5}率\s*(?:约|为|不)?\s*[≥≤]?")
PERCENT_NARRATIVE_RE = re.compile(r"FAQ|第\s*\d+\s*章|^\s*问：|^\s*答：", re.I)
AMOUNT_TECH_METRIC_LEFT_RE = re.compile(
    r"(?:峰值|QPS|并发|上限|余量|响应)\s*[:：]?\s*$", re.I)
CN_NUM = "零壹贰叁肆伍陆柒捌玖拾佰仟万亿"
CN_AMOUNT_RE = re.compile(rf"(?:人民币)?[{CN_NUM}]{{2,}}(?:元|圆)[{CN_NUM}角分]*整?")
MATERIAL_SPEC_RE = re.compile(
    r"^(?:PE|HDPE|PPR|PVC|DN|Q|HRB|C|M|SBS|JS)\d{2,3}$", re.I)
TENDER_CODE_RE = re.compile(
    r"^(?:[A-Z]{2,4}(?:-[A-Z]{2,4})?)-\d{4}-\d{2,3}$", re.I)
WORK_ORDER_CODE_RE = re.compile(
    r"^(?:TC|LC)-\d{2,4}$", re.I)
ROAD_NAME_RE = re.compile(
    r"(?<![\u4e00-\u9fa5A-Za-z0-9])"
    r"[\u4e00-\u9fa5]{1,12}(?:路|街|大道|巷|弄|胡同|里)"
    r"(?!\s*\d)(?![\u4e00-\u9fa5A-Za-z0-9])")
STREET_RANGE_RE = re.compile(
    r"\d+\s*[—－—]\s*\d+\s*号街区", re.I)
COMPANY_PHRASE_STOP = ("原厂", "出厂", "关键设备提供")
# 描述性/量词短语不是公司名：「特大型企业集团」「省市开设10家证券营业部」
COMPANY_DESCRIPTOR_RE = re.compile(
    r"^(?:特大型?|大型|中型|小型|中小型|国有|民营|外资|中外合资|各类|各大|多家|数家"
    r"|四大|海外|跨国|非居民|国内|国内外)"
    r"(?:型)?(?:企业|公司|集团|机构|上市公司)?"
)
COMPANY_VERB_STOP = ("开设", "设立", "下设", "成立", "拥有", "覆盖", "共计", "合计",
                     "分布在", "包括", "任职", "加入", "依托", "知名", "先后", "以及")
# 以团队/小组等收尾的是内部组织，不是对外主体
COMPANY_BAD_TAIL = ("团队", "小组", "专家组", "专家", "事业部")
# 只有通称、没有具体字号的短语不能当公司名
COMPANY_GENERIC_ONLY = {
    "会计师事务所", "四大会计师事务所", "证券公司", "上市公司", "海外上市公司",
    "跨国集团", "企业集团", "集团公司", "分公司", "子公司", "营业部", "证券营业部",
    "资产管理公司", "非居民资产管理公司", "基金公司", "保险公司", "商业银行",
    "信托公司", "租赁公司", "融资租赁公司",
}
COMPANY_JOIN_RE = re.compile(
    r"(?:银行|公司|集团|事务所|中心|医院|学校|企业).*(?:和|与|及)"
    r".*(?:银行|公司|集团|事务所|企业)"
)
CODE_LABEL_RE = re.compile(
    r"(?:项目|招标|采购|合同|内部|工程|文件|标段)?(?:编号|代号|编码|标号|项目号)"
    r"\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9][\u4e00-\u9fa5A-Za-z0-9\-_/—－.（）()]{2,30})")
ALNUM_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Z]{2,12}[-_/]?\d{2,10}(?:[-_/]\d{1,10})?|[A-Z]{2,8}\d{2,10})(?![A-Za-z0-9])")
# 编号前缀白名单路由表：正则前缀优先，命中即定桶；顺序即优先级。
# 未命中前缀的编号走字符集/长度兜底：保守遮蔽为 CODE，同时标记待复核（route=unmatched），
# 由人工复核队列确认后再回流训练标签，避免把未知前缀自动写进语义桶。
PREFIX_ROUTE_TABLE = (
    (re.compile(r"^JG[-_]", re.I), "ORGCODE", "机构编码 JG-"),
    (re.compile(r"^MA[0-9A-Z]{6,8}[-_]?[0-9A-Z]$", re.I), "ORGCODE", "组织机构代码 MA"),
    # 资质/证书/软著/法人证书/信用档案编码：先进 CERT，不能被「机构编码」表头抢成 ORGCODE
    (re.compile(r"^(?:FZ|CGDL|RJ|JY|XYDA)[-_]", re.I), "CERT", "资质/证书编码"),
    # 票据/凭证号：进 FINANCE，不能落项目代号 CODE
    (re.compile(r"^(?:JCC|RJK|CLF|JSY|LSF)[-_]", re.I), "FINANCE", "票据/凭证编号"),
    (re.compile(r"^(?:SLSB|JSQ|LCFA|PGBG|CLHT|TZHG|DAGL)[-_]", re.I), "DOCNO", "文书/业务编号"),
    (re.compile(r"^(?:ZK|PW|BH|CG)[-_]", re.I), "CODE", "项目/子包代号"),
)
# 前缀白名单 token：整串一次截全，避免被通用编号规则截成碎片
PREFIX_CODE_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"JG[-_][0-9A-Z]{4,10}(?:[-_][0-9A-Z]{2,8})*"
    r"|MA[0-9A-Z]{6,8}[-_]?[0-9A-Z]"
    r"|(?:FZ|CGDL|RJ|JY|XYDA)[-_][A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*"
    r"|(?:JCC|RJK|CLF|JSY|LSF)[-_][0-9]{4}(?:[-_][0-9A-Z]{2,8})+"
    r"|(?:SLSB|JSQ|LCFA|PGBG|CLHT|TZHG|DAGL)[-_][A-Za-z]{2,6}(?:[-_][0-9A-Z]{2,8})+"
    r"|(?:ZK|PW|BH|CG)[-_][A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*"
    r")(?![A-Za-z0-9])", re.I)
# 字段标签路由：标签语义已经很明确的编号，不必依赖前缀
CODE_LABEL_ROUTES = (
    (re.compile(r"机构编码|组织机构代码|机构代码|单位编码"), "ORGCODE"),
    (re.compile(r"文书|业务编号|文号|案号|发文字号"), "DOCNO"),
    (re.compile(r"项目编号|项目代号|标段编号|招标编号|采购编号|合同编号"), "CODE"),
)


def _prefix_route(value: str):
    """按前缀白名单返回 (类别, 命中说明)；未命中返回 None。"""
    text = (value or "").strip()
    if not text:
        return None
    for pattern, category, note in PREFIX_ROUTE_TABLE:
        if pattern.match(text):
            return category, note
    return None


def _code_label_route(text: str, start: int):
    """按左侧字段标签返回 (类别, 命中说明)；标签不明确返回 None。"""
    left = text[max(0, start - 20):start]
    for pattern, category in CODE_LABEL_ROUTES:
        if pattern.search(left):
            return category, "字段标签"
    return None


def _code_like_shape(value: str) -> bool:
    """字符集/长度兜底：至少 2 个 ASCII 字母 + 3 个数字，且有编号分隔或足够长。"""
    text = (value or "").strip()
    if not 6 <= len(text) <= 48:
        return False
    letters = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    digits = sum(1 for ch in text if ch.isdigit())
    return letters >= 2 and digits >= 3 and (
        len(text) >= 8 or bool(re.search(r"[-_/]\d", text)))

NUMERIC_GROUP_RE = re.compile(
    r"(?<![0-9])[0-9](?:[0-9 \t\-－—]*[0-9])+(?![0-9])")
CERT_RE = re.compile(
    r"(?:[（(][^\s，。；、）)]{1,8}[）)])?[\u4e01-\u9fa5A-Za-z]{0,14}"
    r"(?:安许证字|安全生产许可证|资质证书|建造师证书|注册证书|证书编号|证书号|注册号"
    r"|执业证号|执业许可证号|许可证号|许可证核准号|贷款卡号|贷款卡|机构信用代码"
    r"|纳税信用等级|信用等级评定编号|审计执业证书|执业证书|核准号)"
    r"[ \t]*[:：]?\s*[0-9A-Za-z〔〕\[\]（）()]{4,28}|"
    r"(?<![0-9A-Za-z])[0-9]{4,6}[QES][0-9]{4,6}R[0-9][Mm](?![0-9A-Za-z])|"
    r"(?<![0-9A-Za-z])[\u4e01-\u9fa5]{1,3}[0-9]{10,15}(?![0-9A-Za-z])|"
    r"(?<![0-9A-Za-z])D[0-9]{8,12}(?![0-9A-Za-z])|"
    r"(?<![0-9A-Za-z])[\u4e01-\u9fa5]{2,8}(?:字|评)[0-9A-Za-z\-]{6,24}(?![0-9A-Za-z])|"
    r"(?<![0-9A-Za-z])[A-Z]{1,3}\d{10,15}(?![0-9A-Za-z])")
PROJECT_NAME_RE = re.compile(
    r"(?:项目名称|工程名称|标段名称|项目全称)\s*[:：]\s*([^\s，。；;：:]{2,40})")
ROAD_SEGMENT_RE = re.compile(
    r"(?<![\u4e00-\u9fa5A-Za-z0-9])"
    r"[\u4e00-\u9fa5]{1,12}[-－—][\u4e00-\u9fa5]{1,12}(?:路|大道|街)"
    r"(?:交叉口|路口|路段|区间)?"
    r"(?![\u4e00-\u9fa5A-Za-z0-9])")
# 道路交叉口：「A路与B路交叉口」，允许前面带方位动词，但只捕获道路本身
ROAD_INTERSECTION_RE = re.compile(
    r"(?:位于|地处|途经|起于|止于|在)?"
    r"([\u4e00-\u9fa5]{1,12}(?:路|街|大道)[与和及至]"
    r"[\u4e00-\u9fa5]{1,12}(?:路|街|大道)(?:交叉口|路口|交汇处))")
GOV_UNIT_RE = re.compile(
    r"(?<![\u4e00-\u9fa5A-Za-z0-9])(?:"
    r"[\u4e00-\u9fa5]{2,10}(?:省|市|县|区)?公安局(?:交通警察|交通管理)?(?:支队|大队)"
    r"|[\u4e00-\u9fa5]{2,10}(?:省|市|县|区)[\u4e00-\u9fa5]{0,14}(?:"
    r"服务中心|征信中心|公积金中心|职业教育中心|教育中心|实训中心|就业中心|人才中心|"
    r"教育局|财政局|公安局|民政局|司法局|税务局|审计局|统计局|水利局|林业局|"
    r"交通运输局|住房和城乡建设局|市场监督管理局|人力资源和社会保障局|自然资源局|"
    r"生态环境局|城市管理局|应急管理局|卫生健康委员会|发展和改革委员会|发展和改革局|管理委员会|"
    r"人民政府|人民法院|人民检察院)"
    r")(?![\u4e00-\u9fa5A-Za-z0-9])")
PROJECT_GENERIC = {
    "本项目", "该项目", "本工程", "该工程", "工程项目", "建设项目", "施工项目",
    "招标项目", "投标项目", "采购项目", "工程项目", "上述项目", "本标段", "该标段",
}
# 整段即项目/批次全称（文档标题场景）：无字段锚点，但整段边界完整、含业务限定词。
# 只在"整段=一条完整名称"时命中，不做中段截断，避免半截泛词被圈。
STANDALONE_PROJECT_RE = re.compile(
    r"^[\u4e00-\u9fa5A-Za-z0-9（）()·\-、 ]{8,40}(?:项目|批次|工程)$")
STANDALONE_PROJECT_WORDS = (
    "担保", "授信", "贷款", "保理", "融资", "采购", "招标", "投标",
    "建设", "改造", "施工", "工程", "服务",
)

_ADDR_CHAR = r"\u4e00-\u9fa5A-Za-z0-9"
_PROVINCES = (
    "北京|上海|天津|重庆|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|"
    "河南|湖北|湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|台湾|内蒙古|广西|西藏|"
    "宁夏|新疆|香港|澳门"
)
_TABLE_LABEL_HINTS = (
    "姓名", "名称", "编号", "代码", "地址", "电话", "手机", "邮箱", "品牌", "项目",
    "单位", "金额", "日期", "账号", "证号", "岗位", "职务", "注册资本", "联系人",
    "负责人", "邮编", "网址", "规格", "比例", "费率", "额度", "期限", "机构",
)
ADDRESS_RE = re.compile(
    rf"(?:(?:{_PROVINCES})(?:省|市|自治区|特别行政区)?)?"
    rf"(?:\s*[{_ADDR_CHAR}]{{2,8}}\s*(?:市|自治州|地区|盟))?"
    rf"(?:\s*[{_ADDR_CHAR}]{{2,8}}\s*(?:区|县|旗|市))?"
    rf"(?:\s*[{_ADDR_CHAR}]{{2,20}}?\s*(?:路|街|大道|道|巷|弄|胡同|里))"
    rf"(?:\s*[{_ADDR_CHAR}]{{0,10}}\s*\d{{1,5}}\s*(?:号|弄))?"
    rf"(?:\s*[{_ADDR_CHAR}]{{0,10}}\s*(?:\d{{1,3}}\s*)?(?:号楼|栋|幢|单元|层|楼|室))?"
    rf"(?:\s*\d{{1,5}}\s*(?:室|号房))?"
)
# 带分隔符的手机号：139-6721-3385 / 139 6721 3385
MOBILE_SEP_RE = re.compile(r"(?<!\d)1[3-9]\d(?:[-－—\s]?\d{4}){2}(?!\d)")
IDENTITY_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Z]{1,2}\d{7,8})(?![A-Za-z0-9])|"
    r"(\d{1,3}\s*周岁)|(?:年满\s*)?(\d{1,3}\s*岁)"
)
CONTACT_RE = re.compile(
    r"(?:邮编|邮政编码)\s*[:：]?\s*\d{6}|"
    r"https?://[^\s，。；；、）】]+|www\.[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"(?:微信|QQ|qq|钉钉|企业微信|WhatsApp|微博)(?:号|ID)?\s*[:：]?\s*[A-Za-z0-9_-]{5,30}|"
    r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)|(?i:(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})"
)
ORGCODE_RE = re.compile(
    r"(?:组织机构代码|专利代理机构代码)\s*[:：]?\s*[0-9A-Z]{8,10}(?:-[0-9Xx])?|"
    r"(?:邓白氏编码|DUNS)\s*[:：]?\s*\d{2}-\d{3}-\d{4}", re.I
)
DOCNO_RE = re.compile(
    r"[（(]\s*\d{4}\s*[）)][^\s，。；、]{1,24}第?\d{1,8}号|"
    r"[^\s，。；、]{1,20}[〔\[]\d{4}[〕\]][^\s，。；、]{1,15}号|"
    r"\b(?:HT|PO|KH|SO)[-A-Z]?\d{6,20}\b|"
    r"\bZL\d{8,12}\.\d\b|"
    r"(?:订单号|客户编号|工号|业务/档案编号|著作权登记号|商标注册号|住院号|门诊号)\s*[:：]?\s*[A-Za-z0-9\-_/]{4,30}",
    re.I,
)
# 字段名锚点：文书类编号必须先于通用字母数字编号判型，否则一律落进 CODE
DOCNO_LABEL_RE = re.compile(
    r"(?:中标|成交|招标|采购|询价)?(?:通知书|公告|公示|批复|意见书|需求书|确认函)"
    r"\s*编号\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{3,30})"
)
CERT_LABEL_RE = re.compile(
    r"(?:资质证书编号|证书编号|证照编号|许可证号|安考证号|执业证号|注册证书编号)"
    r"\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9（）()〔〕\[\]\-_/]{4,40})"
)
# 以下三类锚点必须在通用编号/证照之前跑，否则会被「编码」「编号」标签抢成 CODE/CERT
POSTAL_RE = re.compile(r"(?:邮政编码|邮编)\s*[:：]?\s*(\d{6})")
# 无锚点邮编兜底：仅在「邮编」字段锚点/表头附近识别 6 位数字，避免把数量、编号误判成邮编
BARE_POSTAL_RE = re.compile(r"(?<!\d)(2\d{5})(?!\d)")
FINANCE_LABEL_RE = re.compile(
    r"(?:证券账户号?|证券账号|资金账号|保证金账号)\s*[:：]?\s*([A-Za-z0-9]{6,20})")
ORGCODE_LABEL_RE = re.compile(r"(?:邓白氏编码|DUNS)\s*[:：]?\s*(\d{2}-\d{3}-\d{4})", re.I)
# 只认字段名锚点，不认「管径 DN400」这类通用写法（test_v8 口径：裸规格不作实体）
MATERIAL_LABEL_RE = re.compile(
    r"(?:规格型号|材料规格|材料牌号)\s*[:：]?\s*([^\s，。；、][^\n，。；]{2,40})")
# 称谓锚点后的人名：覆盖复姓（闻人/欧阳/司马…）以及表格「姓名 | 闻人朗」这类单元格
PERSON_LABEL_RE = re.compile(
    r"(?:姓名|法定代表人|负责人|联系人|项目经理|项目负责人|授权代表|经办人|复核人)"
    r"\s*[:：]\s*([\u4e00-\u9fa5]{2,5})")
# 项目/批次全称：必须有字段锚点且整段以「批次/项目/工程」收尾，避免中段截断
PROJECT_LABEL_RE = re.compile(
    r"(?:项目名称|项目/批次名称|批次名称|项目全称)\s*[:：]\s*"
    r"([\u4e00-\u9fa5A-Za-z0-9（）()·\-]{6,40}(?:批次|项目|工程))")
FINANCE_RE = re.compile(
    r"(?:证券账户号?|资金账号)\s*[:：]?\s*[A-Za-z0-9]{6,20}|"
    r"\b\d{6}\.(?:SH|SZ|HK|SS)\b|"
    r"(?<!\d)\d{16,}(?!\d)|"
    r"(?:股票代码|基金代码|证券代码|股票|基金)\s*[:：]?\s*(?<!\d)(?:600|601|002|300|510|518)\d{3}(?!\d)|"
    r"(?<![\dA-Za-z])(?:600|601|002|300|510|518)\d{3}(?![\dA-Za-z/%])|"
    r"(?:支票号(?:码)?|电汇|贴现凭证|付款回单|凭证号|借据|存单号|缴款书号|发票代码|发票号码)\s*[:：]?\s*([A-Za-z0-9\-]{6,30})|"
    r"(?:发票号码|不动产证书编号)\s*[:：]?\s*([0-9A-Za-z\-（）()]{6,35})", re.I
)
INVOICE_NO_RE = re.compile(
    r"(?:发票(?:代码|号码|号)|票据号码|支票号(?:码)?|票号)\s*[:：]?\s*"
    r"(\d{6,12})(?:\s*[/／、,，]\s*(\d{6,12}))?"
)
VEHICLE_RE = re.compile(
    r"(?:车牌号|车牌)?\s*[:：]?\s*([京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领]\s?[A-HJ-NP-Z]\s?[·•]?\s?[A-HJ-NP-Z0-9]{5}[A-HJ-NP-Z0-9挂学警港澳]?)|"
    r"(?:车架号|VIN|车辆识别代号)?\s*[:：]?\s*(?<![A-HJ-NPR-Z0-9])([A-HJ-NPR-Z0-9]{17})(?![A-HJ-NPR-Z0-9])", re.I
)
DATE_RE = re.compile(
    r"\d{4}\s*[年月.-]\s*\d{1,2}\s*[月日.-]\s*\d{1,2}\s*日?|\d{4}-\d{1,2}-\d{1,2}"
    r"|\d{4}\s*年\s*\d{1,2}\s*月"
)
CN_DATE_RE = re.compile(
    r"[〇一二三四五六七八九]{2,4}\s*年\s*[一二三四五六七八九十]{1,3}\s*月"
    r"(?:\s*初?[一二三四五六七八九十]{1,3}\s*日)?"
)
BANK_BRANCH_RE = re.compile(
    r"[\u4e00-\u9fa5]{2,8}银行[\u4e00-\u9fa5]{0,12}(?:支行|分行|营业部|分理处)"
)
# 网点名前常粘连引导词（"公司联合临江农商银行城东支行"），不裁掉会吞掉左侧真实公司名的尾部
BANK_BRANCH_LEAD_NOISE = (
    "以及", "并且", "同时", "分别", "联合", "会同", "委托", "通过",
    "并由", "本公司", "公司", "机构", "单位", "由", "与", "和", "及", "在", "为", "向",
)
# 账号/标识类 slug：形如 wx-lj0617-group、da-lj0617 的整串，
# 必须整段一次截全，避免模型把它切成碎片后只遮中段、残留前缀/尾缀。
ACCOUNT_SLUG_RE = re.compile(
    r"(?<![A-Za-z0-9_-])([A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+){1,4})(?![A-Za-z0-9_-])"
)
_DATE_RE_OLD = re.compile(
    r"\d{4}\s*[年月.-]\s*\d{1,2}\s*[月日.-]\s*\d{1,2}\s*日?|\d{4}-\d{1,2}-\d{1,2}"
)
# 品牌只认品牌字段：「产品名称/软件名称」是品名，整段替换会把品类词一起改掉
BRAND_RE = re.compile(r"(?:产品品牌|品牌名称|品牌)\s*[:：]\s*[^\s，。；、]{2,30}")
ADDRESS_LABEL_RE = re.compile(
    r"(?:注册地址|办公地址|联系地址|通讯地址|地址|住址|住所|办公地点|所在地)"
    r"\s*[:：]\s*([^\s，。；;：:]{6,60})")

_COMPANY_CHARS = r"\u4e00-\u9fa5A-Za-z0-9（）()·&"
COMPANY_SUFFIXES = [
    "股份有限公司", "有限责任公司", "集团有限公司", "有限公司", "集团公司",
    "分公司", "子公司", "集团", "公司", "工程局", "建设局", "管理局",
    "研究院", "设计院", "事务所", "银行", "分行", "支行", "营业部",
    "信用社", "合作社", "大学", "学院", "医院", "妇幼保健院", "卫生院",
    "急救中心", "血站", "养老院", "厂", "店",
    # 公共服务机构：招标人/交易平台常以「XX运营中心/XX交易中心」出现，
    # 缺这些后缀会导致整格机构名零命中（长度与泛称过滤由 _company_ok 保证）
    "运营中心", "交易中心", "管理中心", "服务中心", "招标代理", "造价咨询", "监理",
]
COMPANY_SUFFIX_RE = re.compile("|".join(
    sorted((re.escape(s) for s in COMPANY_SUFFIXES), key=len, reverse=True)))
BANK_LABEL_HEADS = {
    "授信", "开户", "贷款", "发卡", "往来", "按揭",
    "承办", "经办", "托管", "监管",
}
COMPANY_TRUNCATED_RIGHT_RE = re.compile(r"(?:厂家|厂商|厂区)$")
COMPANY_GENERIC = {
    "本公司", "我公司", "贵公司", "该公司", "公司", "分公司", "子公司",
    "有限公司", "有限责任公司", "股份有限公司", "集团有限公司", "集团公司",
    "集团", "项目部", "指挥部", "监理单位", "建设单位", "施工单位", "设计单位",
    "勘察单位", "咨询单位", "供应商", "投标人", "招标人", "采购人", "中标人",
    "甲方", "乙方", "单位", "工程", "项目", "中心", "银行", "分行", "支行", "营业部",
    "开户银行", "开户行", "银行名称", "账户名称", "收款单位", "付款单位",
    "招标代理机构", "代理机构", "采购单位", "招标单位",
    # 行业通名：新增后缀后不能把「造价咨询/工程监理」这类泛称当机构整条遮蔽
    "造价咨询", "工程监理", "招标代理",
    "授信银行", "贷款银行", "发卡银行", "往来银行", "按揭银行",
    "承办银行", "经办银行", "托管银行", "监管银行",
}
COMPANY_PREFIX_NOISE = [
    "担保方协调", "担保方", "合作方", "授信方",
    "投标人", "招标人", "采购人", "中标人", "供应商", "分包单位", "监理单位",
    "建设单位", "施工单位", "设计单位", "勘察单位", "咨询单位", "单位名称",
    "公司名称", "开户银行", "开户行", "收款单位", "付款单位", "开户单位",
    "本工程", "本项目", "项目", "工程", "单位", "公司",
]
COMPANY_BOUNDARY = set("，。；：、,.;:!?！？（）()《》【】[]{}<>“”\"'‘’ \t\n\r由为是在经与及向对将的了把被从到给让使以并且或等各本该我贵系按")
COMPANY_NAME_CHARS = set("（）()·&-_")

SURNAMES = (
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章"
    "云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常"
    "乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅"
    "庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡"
    "凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴"
    "陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰"
    "秋仲伊宫宁仇栾暴甘斜厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍"
    "赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍卻璩桑桂濮牛寿通边扈燕"
    "茆冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国"
    "文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢"
    "关蒯相查后荆红游竺权逯盖益桓公"
)
COMPOUND_SURNAMES = "欧阳|司马|上官|诸葛|东方|皇甫|尉迟|公孙|慕容|令狐|司徒|夏侯|长孙|宇文|轩辕|端木|独孤|南宫|西门|百里|呼延"
PERSON_ROLE_RE = re.compile(
    r"(?:法定代表人|法人代表|项目经理|项目负责人|技术负责人|安全负责人|质量负责人|"
    r"总工程师|项目总监|授权代表|委托代理人|投标人代表|联系人|负责人|安全员|质量员|"
    r"施工员|资料员|预算员|造价员|经办人|编制人|审核人|批准人|签字人|代理人|"
    r"姓名|法人)"
    r"\s*[:：]\s*([\u4e00-\u9fa5·]{2,4})")
PERSON_ROLE_LABELS = (
    "法定代表人", "法人代表", "项目经理", "项目负责人", "技术负责人",
    "安全负责人", "质量负责人", "总工程师", "项目总监", "授权代表",
    "委托代理人", "投标人代表", "联系人", "负责人", "安全员", "质量员",
    "施工员", "资料员", "预算员", "造价员", "经办人", "编制人", "审核人",
    "批准人", "签字人", "代理人", "姓名", "法人",
)
PERSON_CONTEXT_RE = re.compile(
    r"(?:指派|委托|由)\s*([\u4e00-\u9fa5]{2,4})(?=律师)"
    r"|律师助理\s*([\u4e00-\u9fa5]{2,4})(?=[，。；、（(]|担任|$)"
    r"|(?:法定代表人|负责人|经办人|联系人|授权代表|签约代表|见证人|复核员|操作员)"
    r"\s*[:：]?\s*([\u4e00-\u9fa5]{2,4})(?=[，。；、（(\s]|$)"
)
PERSON_ROLE_LABEL_PATTERN = re.compile(
    r"(?:法定代表人|法人代表|项目经理|项目负责人|技术负责人|安全负责人|质量负责人|"
    r"总工程师|项目总监|授权代表|委托代理人|投标人代表|联系人|负责人|安全员|质量员|"
    r"施工员|资料员|预算员|造价员|经办人|编制人|审核人|批准人|签字人|代理人|姓名|法人)"
    r"\s*[:：]?"
)
NAME_STANDALONE_RE = re.compile(
    rf"(?<![\u4e00-\u9fa5])((?:{COMPOUND_SURNAMES}|[{SURNAMES}])[\u4e00-\u9fa5]{{1,2}})"
    r"(?=\s*(?:[/／、,，;；|]|$))")
PERSON_STOP = {
    "项目部", "经理部", "工程部", "财务部", "技术部", "安全部", "质量部",
    "负责人", "联系人", "经办人", "招标人", "投标人", "中标人", "分包人",
    "监理人", "代理人", "委托人", "甲方", "乙方", "本单位", "公司", "单位",
    "本工程", "项目部经理", "项目经理", "技术负责人", "法定代表人", "法人代表",
    "总工程师", "工程师", "主任", "经理", "先生", "女士", "同志", "中标",
    "马歇尔", "成孔", "满足", "梁承台", "前方", "后方",
}
PERSON_BAD_SUFFIX = (
    "公司", "集团", "经理", "主任", "工程", "项目", "单位", "部门", "中心",
    "负责", "管理", "技术", "施工", "安全", "质量", "先生", "女士", "同志", "工", "总",
    # 行业/业务词收尾：模型会把「房地产业」「金融客户」等泛称判成人名
    "产业", "客户", "较好", "一般", "税", "证券", "银行", "保险", "基金", "信托",
)

STANDALONE_PERSON_STOP = {
    "满足", "全体", "养护", "安装", "应用", "成因", "扶手", "时机", "时限",
    "步距", "管根", "全数", "全过程", "全部", "单元数", "周次", "夏季",
    "季节", "封样", "成分", "成品", "成型", "方尺", "暴雨", "权重",
    "满意度", "秋季", "连接", "通病", "通行", "雷电", "项目级", "高温",
    "应急", "质控", "业绩", "配合", "用工",
}

STANDALONE_PERSON_BAD_SUFFIX = (
    "度", "件", "门", "仪", "机", "板", "网", "层", "管", "率", "期",
    "路", "道", "梁", "栋", "厚", "角", "灯", "图", "会", "物", "项",
    "员", "前", "后", "上", "下", "左", "右", "中", "内", "外", "里",
    "边", "面", "体", "材", "料", "油", "漆", "带", "绳", "帽", "鞋",
    "锁", "罩", "壳", "框", "线", "缆", "具", "械", "表", "计", "套",
    "片", "张", "条", "根", "支", "只", "台", "部", "处", "位", "组",
    "班", "队", "师", "法", "式", "型", "点", "轨", "槽", "坑", "池",
    "库", "房", "室", "场", "区", "站", "口", "孔", "装", "护", "用",
    "限", "距", "数", "次", "季", "尺", "段", "雨", "重", "接", "病",
    "行", "电", "级", "温",
)


def _smart_available() -> bool:
    try:
        import ner_backend
        return ner_backend.available()
    except Exception:
        import importlib.util
        return importlib.util.find_spec("jieba") is not None


def smart_available() -> bool:
    return _smart_available()


def _domain_stopwords(texts: list[str], threshold: int = 3) -> set[str]:
    """文档级高频普通词冷启动，过滤新领域词被误判为人名/公司。"""
    try:
        import jieba
    except Exception:
        return set()
    from collections import Counter
    joined = "\n".join(texts)
    counter: Counter[str] = Counter()
    for text in texts:
        counter.update(token for token in jieba.lcut(text) if 2 <= len(token) <= 5)
    role_pattern = "|".join(re.escape(label) for label in PERSON_ROLE_LABELS)
    stopwords: set[str] = set()
    for token, count in counter.items():
        if count < threshold or not re.fullmatch(r"[\u4e00-\u9fa5]{2,5}", token):
            continue
        role_backed = any(
            re.search(rf"(?:{role_pattern})\s*[:：]?\s*$", joined[max(0, match.start() - 18):match.start()])
            for match in re.finditer(re.escape(token), joined)
        )
        if not role_backed:
            stopwords.add(token)
    return stopwords


def ner_info() -> dict:
    """当前 NER 后端信息：onnx（内置模型）/ jieba（兜底）/ none"""
    try:
        import ner_backend
        return ner_backend.info()
    except Exception:
        return {"active": "none", "available": [], "model": ""}


def ner_hits(text: str, tok=None, ner=None, raw_hits: list[dict] | None = None) -> list[Hit]:
    """可插拔 NER 接口。

    tok / ner 参数仅为兼容旧版 HanLP 调用方式，当前由 ner_backend 自动选择后端：
    内置 ONNX 模型优先，缺失时自动降级 jieba 词性标注。
    """
    _ = (tok, ner)
    raw = raw_hits if raw_hits is not None else _raw_ner_hits(text)
    hits: list[Hit] = []
    for item in raw:
        category = str(item.get("category") or item.get("label") or "")
        start = int(item.get("start", -1))
        end = int(item.get("end", -1))
        if category not in CATEGORIES or not 0 <= start < end <= len(text):
            continue
        value = text[start:end]
        if category == "PERSON" and not _person_ok(value, require_surname=True):
            continue
        if category == "COMPANY" and not _company_ok(value):
            continue
        if category == "ADDRESS" and not _address_ok(value):
            continue
        hits.append(Hit(start, end, category, value, "智能"))
    return hits


def _raw_ner_hits(text: str) -> list[dict]:
    try:
        import ner_backend
        return ner_backend.detect(text)
    except Exception:
        return []


def _person_ok(name: str, require_surname: bool = False) -> bool:
    name = name.strip("·")
    if not 2 <= len(name) <= 4 or not re.fullmatch(r"[\u4e00-\u9fa5·]+", name):
        return False
    if name in PERSON_STOP:
        return False
    if any(name.endswith(x) for x in PERSON_BAD_SUFFIX):
        return False
    # 「毕业学校」「职称」「主要经历」这类表头标签会被表头锚点拼成「姓名：职称」，
    # 一律不当人名，避免整份标书里同一表头被反复脱敏。
    if _looks_like_field_label(name):
        return False
    if require_surname:
        if not (name.startswith(tuple(COMPOUND_SURNAMES.split("|"))) or name[0] in SURNAMES):
            return False
    return _keep_person(name)


def _standalone_person_ok(name: str) -> bool:
    name = name.strip()
    if name in STANDALONE_PERSON_STOP:
        return False
    if any(name.endswith(suffix) for suffix in STANDALONE_PERSON_BAD_SUFFIX):
        return False
    return _person_ok(name, require_surname=True)


def _company_ok(name: str) -> bool:
    if not 4 <= len(name) <= 40:
        return False
    if not _keep_company({"text": name}):
        return False
    if any(word in name for word in COMPANY_PHRASE_STOP):
        return False
    if name in COMPANY_GENERIC_ONLY:
        return False
    if COMPANY_DESCRIPTOR_RE.match(name):
        return False
    if any(word in name for word in COMPANY_VERB_STOP):
        return False
    if COMPANY_JOIN_RE.search(name):
        return False
    if name.endswith(COMPANY_BAD_TAIL):
        return False
    if name[0] in "于在由对从和与及":  # 左扩把介词带进来了
        return False
    if re.search(r"\d+\s*家", name):
        return False
    if name.endswith("大学") and not re.search(r"有限|集团|公司|股份|控股", name):
        return False
    return True


def _trim_noise(value: str, prefixes: Iterable[str]) -> str:
    value = value.strip(" \t\r\n，。；：、,.;:!?！？（）()《》【】[]{}<>“”\"'‘’")
    prefixes = sorted(prefixes, key=len, reverse=True)
    changed = True
    while changed and value:
        changed = False
        for p in prefixes:
            if value.startswith(p) and len(value) > len(p):
                value = value[len(p):].lstrip("：:，,。；; ")
                changed = True
                break
    return value


def _expand_company_left(text: str, suffix_start: int) -> int:
    i = suffix_start
    limit = max(0, suffix_start - 40)
    while i > limit:
        ch = text[i - 1]
        if ch in COMPANY_BOUNDARY:
            break
        if "\u4e00" <= ch <= "\u9fa5" or ch.isalnum() or ch in COMPANY_NAME_CHARS:
            i -= 1
            continue
        break
    return i


def find_companies(text: str) -> list[Hit]:
    candidates: dict[tuple[int, int], Hit] = {}
    for m in COMPANY_SUFFIX_RE.finditer(text):
        start = _expand_company_left(text, m.start())
        end = m.end()
        # 「弘信融资担保有限公司联合临江农商银行城东支行」这类
        # 公司名 + 连接词 + 网点的合并片段：网点已在前面单独判型，
        # 这里把右侧网点切掉，只保留左侧真实公司名，避免整条被重叠丢弃。
        branch = BANK_BRANCH_RE.search(text, start, end)
        if branch and branch.end() == end and branch.start() > start:
            end = branch.start()
        if text[start:end].endswith("厂") and COMPANY_TRUNCATED_RIGHT_RE.match(text[end:end + 2]):
            continue
        name = _trim_noise(text[start:end], COMPANY_PREFIX_NOISE)
        if name.endswith("银行") and name[:-2] in BANK_LABEL_HEADS:
            continue
        if name in COMPANY_GENERIC:
            continue
        if not _company_ok(name):
            continue
        fixed = _keep_company({"text": name})
        if not fixed:
            continue
        name = fixed["text"]
        # 修剪前缀后重新定位（用 rfind 从原片段左侧兜底）
        adjusted_start = end - len(name)
        if adjusted_start < 0:
            adjusted_start = start
        while adjusted_start > 0 and name and (
            text[adjusted_start - 1] + name[0] in {"我方", "我司", "我公司", "贵司", "贵公司", "本公司", "该公司"}
        ):
            name = name[1:]
            adjusted_start += 1
        candidates[(adjusted_start, end)] = Hit(adjusted_start, end, "COMPANY", name, "规则")
    # 长候选优先：避免「北京城建集团」把「北京城建集团有限责任公司」截断
    hits = sorted(candidates.values(), key=lambda h: h.end - h.start, reverse=True)
    chosen: list[Hit] = []
    for hit in hits:
        if any(hit.start < c.end and hit.end > c.start for c in chosen):
            continue
        if BANK_BRANCH_RE.fullmatch(hit.text):
            hit.category = "BANK_BRANCH"
            hit.policy = "low_sensitivity"
        chosen.append(hit)
    return sorted(chosen, key=lambda h: h.start)


def find_extended_entities(text: str) -> list[Hit]:
    """识别《敏感信息识别与脱敏指南》中的文本可提取实体。"""
    rules = [
        ("IDENTITY", IDENTITY_RE), ("CONTACT", CONTACT_RE), ("ORGCODE", ORGCODE_RE),
        ("DOCNO", DOCNO_RE), ("FINANCE", FINANCE_RE), ("VEHICLE", VEHICLE_RE),
        ("FINANCE", INVOICE_NO_RE), ("DATE", DATE_RE), ("DATE", CN_DATE_RE), ("BRAND", BRAND_RE),
    ]
    hits: list[Hit] = []
    for category, pattern in rules:
        for match in pattern.finditer(text):
            group_indices = range(1, match.re.groups + 1) if match.re.groups else (0,)
            captured_spans: list[tuple[int, int, str]] = []
            for group_index in group_indices:
                value = (match.group(group_index) or "").strip()
                if not value:
                    continue
                captured_spans.append((match.start(group_index), match.end(group_index), value))
            if not captured_spans:
                value = match.group().strip()
                captured_spans = [(match.start(), match.end(), value)]
            for value_start, value_end, value in captured_spans:
                if value and re.fullmatch(r"[^\u4e00-\u9fa5A-Za-z0-9（）()〔〕/·:.@-]", value) is None:
                    hits.append(Hit(value_start, value_end, category, value, "规则"))
    hits.sort(key=lambda h: (h.start, -(h.end - h.start)))
    chosen: list[Hit] = []
    for hit in hits:
        if any(hit.start < c.end and hit.end > c.start for c in chosen):
            continue
        m = _LABEL_STRIP_RE.match(hit.text)
        if m:
            new_start = hit.start + m.end()
            new_value = hit.text[m.end():]
            if new_value:
                hit = Hit(new_start, hit.end, hit.category, new_value, hit.source)
            else:
                continue
        # 品牌/项目名里的通用词（说明/报告/文件…）不成立为实体
        if hit.category in {"BRAND", "PROJECTNAME"} and hit.text in COMMON_BLACKLIST:
            continue
        chosen.append(hit)
    return sorted(chosen, key=lambda h: h.start)


_LABEL_STRIP_RE = re.compile(
    r"^(?:组织机构代码|机构信用代码|信用代码|执照注册号|统一社会信用代码"
    r"|开户银行|授信银行|开户行|银行账号|产品品牌|品牌名称|产品名称|软件名称"
    r"|微信号|企业微信|QQ号|微博|钉钉|组织|代码|品牌)"
    r"\s*[:：]\s*")


def _address_ok(value: str) -> bool:
    if not 6 <= len(value) <= 60:
        return False
    return _keep_address(value)


def find_addresses(text: str) -> list[Hit]:
    hits: list[Hit] = []
    for m in ADDRESS_RE.finditer(text):
        raw = m.group()
        value = _trim_noise(raw, [
            "注册地址为", "办公地址为", "联系地址为", "通讯地址为",
            "注册地址", "办公地址", "联系地址", "通讯地址",
            "办公地点位于", "办公地点", "所在地为", "所在地",
            "地址为", "地址", "住址为", "住址", "住所为", "住所",
            "本工程位于", "本项目位于", "位于", "在", "为", "是", "：", ":",
        ])
        if not _address_ok(value):
            continue
        if ROAD_SEGMENT_RE.search(value):
            continue
        if (re.search(r"(?:共|约|达到|不少于|不超过|超过)\s*\d+\s*(?:个|处|座|条)", value)
                or re.search(r"(?:全市|全区|全县|片区|区域)\s*\d+\s*(?:个|处|座|条)", value)
                and re.search(r"路口|灯控|道路|路", value)):
            continue
        if re.search(r"(?:管道|通道|渠道|轨道)$", value):
            continue
        if (not re.search(r"(?:省|市|区|县|街道|镇|乡|号|弄|单元|室|栋|层|号楼)", value)
                and re.search(r"(?:路|街|大道|巷|弄|胡同|里)$", value)):
            continue
        start = m.end() - len(value)
        if start < 0:
            start = m.start()
        hits.append(Hit(start, m.end(), "ADDRESS", value, "规则"))
    for m in ADDRESS_LABEL_RE.finditer(text):
        value = m.group(1)
        if not _address_ok(value):
            continue
        if ROAD_SEGMENT_RE.search(value):
            continue
        if not any(x in value for x in "省市区县街路巷弄号楼栋室层"):
            continue
        hits.append(Hit(m.start(1), m.end(1), "ADDRESS", value, "规则"))
    hits.sort(key=lambda h: (h.end - h.start), reverse=True)
    chosen: list[Hit] = []
    for hit in hits:
        if any(hit.start < c.end and hit.end > c.start for c in chosen):
            continue
        chosen.append(hit)
    return sorted(chosen, key=lambda h: h.start)


def _whitelist_spans(text: str, whitelist: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for word in whitelist:
        start = 0
        while word:
            idx = text.find(word, start)
            if idx < 0:
                break
            spans.append((idx, idx + len(word)))
            start = idx + len(word)
    return spans


def _near_label(text: str, pos: int, labels: tuple[str, ...], width: int = 10) -> bool:
    left = text[max(0, pos - width):pos]
    return any(lbl in left for lbl in labels)


def _grouped_number_hits(text: str) -> list[Hit]:
    """识别被排版空格/连字符拆开的强形态数字，并映射回原文区间。"""
    hits: list[Hit] = []
    for match in NUMERIC_GROUP_RE.finditer(text):
        chars: list[str] = []
        positions: list[int] = []
        for pos in range(match.start(), match.end()):
            char = text[pos]
            if char not in " \t":
                chars.append("0" if char in "-－—" else char)
                positions.append(pos)
        normalized = "".join(chars)
        digits = re.sub(r"[^0-9Xx]", "", normalized)
        if not 10 <= len(digits) <= 20 or " " not in text[match.start():match.end()]:
            continue
        category = ""
        confidence = "high"
        if len(digits) == 18 and re.fullmatch(r"\d{17}[\dXx]", digits) and (
            idcard_ok(digits) or _near_label(
                text, match.start(), ("身份证", "证件号", "证件号码"), width=18)
        ):
            category = "IDCARD"
        elif len(digits) == 15 and re.fullmatch(r"\d{15}", digits) and idcard_ok(digits):
            category = "IDCARD"
        elif len(digits) == 11 and digits.startswith("1") and MOBILE_RE.fullmatch(digits):
            category = "PHONE"
        elif 13 <= len(digits) <= 20:
            category = "BANK"
            confidence = "high" if luhn_ok(digits) else "medium"
        if category:
            hits.append(Hit(match.start(), match.end(), category, match.group(), "规则", confidence))
    return hits


def _amount_confidence(text: str, start: int, end: int, value: str, unit: str) -> str:
    if unit or ("," in value or "." in value) and len(re.sub(r"[^\d]", "", value)) >= 5:
        return "high"
    left = text[max(0, start - 16):start].strip()
    right = text[end:end + 8].strip()
    if re.search(r"[%％]", right):
        return ""
    if re.search(r"(?:公里|千米|米|天|日|月|年|人|个|项|页|章|条|次|份|台|套)$", right):
        return ""
    if re.search(r"(?:汇总|目录|第|章|节|页)$", left):
        return ""
    return ""


def _amount_followed_by_noncurrency_unit(text: str, end: int) -> bool:
    return bool(AMOUNT_NONCURRENCY_UNIT_RE.match(text, end))


def _amount_is_technical_metric(text: str, start: int) -> bool:
    return bool(AMOUNT_TECH_METRIC_LEFT_RE.search(text[max(0, start - 12):start]))


def _amount_category(text: str, start: int, end: int) -> str:
    left = text[max(0, start - 18):start]
    right = text[end:min(len(text), end + 12)]
    context = left + right
    if re.search(r"保证金", context):
        return "AMOUNT_DEPOSIT"
    if re.search(r"注册资本", context):
        return "REG_CAPITAL"
    if re.search(r"合同(?:额|金额|价)", context):
        return "CONTRACT"
    return "AMOUNT"


# 比率口径锚点表：按左侧科目名分桶，可增补。顺序即优先级（越具体的越靠前）。
RATIO_ANCHOR_TABLE = (
    (re.compile(r"资产负债率|研发投入占比|毛利率|利润率|节约率|节约资金|费率"), "FINANCE_METRIC"),
    (re.compile(r"下浮率|下浮比例|偏离上限|占控制价|占限价|中标价占|报价占|执行率|完成率"
                r"|测算值|缺口测算|净值|覆盖倍数"), "RATIO_DERIVED"),
    (re.compile(r"设备购置费|系统集成费|运维服务费|安装调试费|其他支出|成本占比|"
                r"支出占比|来源占比|构成占比|评审得分|得分占比|占比"), "RATIO_COST"),
)
# 无锚点时仍按业务比率脱敏的关键词（保召回）
RATIO_BUSINESS_PAT = re.compile(
    r"报价|控制价|限价|下浮|占比|比例|折扣|成本|执行率|完成率|节约率|费率|测算值|净值|覆盖倍数", re.I)
RATIO_TECHNICAL_ALLOW = ("下浮率", "资产负债率", "研发投入占比", "毛利率", "利润率",
                         "执行率", "完成率", "节约率", "费率")


def _ratio_anchor_category(left: str) -> str | None:
    for pattern, category in RATIO_ANCHOR_TABLE:
        if pattern.search(left):
            return category
    return None


def _ratio_category(text: str, start: int, end: int) -> str | None:
    """百分比按左侧科目名分桶；返回 None 表示不该脱敏。

    判型次序：叙事/免征门 → 科目名锚点 → 技术率排除 → 业务比率兜底。
    """
    left = text[max(0, start - 15):start]
    right = text[end:min(len(text), end + 15)]
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    line = text[max(0, text.rfind("\n", 0, start) + 1):line_end]
    if PERCENT_NARRATIVE_EXEMPT_RE.search(left):
        return None
    if PERCENT_EXEMPT_RE.search(left + right) and not _ratio_anchor_category(left):
        return None
    anchor = _ratio_anchor_category(left)
    if anchor:
        return anchor
    technical_match = PERCENT_TECHNICAL_RATE_RE.search(text[max(0, start - 8):start])
    if technical_match:
        technical_word = technical_match.group()
        if not any(word in technical_word for word in RATIO_TECHNICAL_ALLOW):
            return None
    if (re.search(r"FAQ|第\s*\d+\s*章|^\s*问：|^\s*答：", line, re.I)
            and not re.search(r"元|万元|亿元|￥|¥", line)):
        return None
    return "AMOUNT" if RATIO_BUSINESS_PAT.search(left + right) else None


def _business_ratio(text: str, start: int, end: int) -> bool:
    return _ratio_category(text, start, end) is not None


def _trim_code_value(value: str) -> str:
    match = re.match(r"[A-Za-z0-9][A-Za-z0-9\-_/—－.]{1,29}", value)
    return match.group().rstrip("-_/—－.") if match else ""


def _code_material_or_model(text: str, start: int, end: int) -> bool:
    context = text[max(0, start - 24):min(len(text), end + 24)]
    return bool(re.search(
        r"沥青混凝土|混凝土|水泥|砂浆|钢筋|钢材|给水|排水|管道|管材|"
        r"型号|规格|品牌|设备|机械|摊铺机|压路机|挖掘机|戴纳派克|徐工|三一|"
        r"双钢轮|平地机|装载机|铣刨机|推土机|自卸车|洒水车|雾炮机|发电机|"
        r"切割机|草坪机|割灌机|水泵|风机|BIM|LOD|HRB|DN\d{2,4}|AC-\d{2}",
        context, re.I,
    ))


def detect(
    text: str,
    vocab: list[tuple[str, str]] | None = None,
    whitelist: list[str] | None = None,
    use_smart: bool = True,
    domain_stopwords: set[str] | None = None,
) -> list[Hit]:
    vocab = vocab or []
    whitelist = whitelist or []
    hits: list[Hit] = []
    standalone_person: list[tuple[int, int, str]] = []
    used: list[tuple[int, int]] = []
    wl_spans = _whitelist_spans(text, whitelist)
    company_hits = find_companies(text)
    # 白名单命中公司全称的一部分时，整段公司名都保留
    # 例如白名单「中国银行」→「中国银行北京分行营业部」整体不脱
    for company in company_hits:
        if any(w and w in company.text for w in whitelist):
            wl_spans.append((company.start, company.end))

    def overlaps(spans: list[tuple[int, int]], s: int, e: int) -> bool:
        return any(s < ue and e > us for us, ue in spans)

    def add(
        s: int,
        e: int,
        cat: str,
        src: str,
        value: Optional[str] = None,
        confidence: str = "high",
        route: str = "",
    ) -> bool:
        if s < 0 or e > len(text) or s >= e:
            return False
        if overlaps(wl_spans, s, e) or overlaps(used, s, e):
            return False
        value = text[s:e] if value is None else value
        hits.append(Hit(s, e, cat, value, src, confidence, route=route))
        used.append((s, e))
        return True

    def domain_stop_ok(value: str, category: str, start: int) -> bool:
        if not domain_stopwords or value not in domain_stopwords:
            return True
        if category == "PERSON" and (
            _near_label(text, start, PERSON_ROLE_LABELS, width=14)
            or re.search(PERSON_ROLE_LABEL_PATTERN, text[start:start + 20])
        ):
            return True
        if category == "COMPANY" and value.endswith(("有限公司", "集团有限公司", "股份有限公司")):
            return True
        return False

    def followed_by_model(end: int) -> bool:
        return bool(re.match(r"\s*[A-Za-z]{1,6}[-/]?\d{2,8}(?:[-/]\d{1,5})?(?![A-Za-z0-9])", text[end:end + 16]))

    # 1) 词库 / 补充敏感词（最高优先级）
    for word, cat in vocab:
        if not word:
            continue
        start = 0
        while True:
            idx = text.find(word, start)
            if idx < 0:
                break
            if overlaps(wl_spans, idx, idx + len(word)) or overlaps(used, idx, idx + len(word)):
                start = idx + 1
                continue
            add(idx, idx + len(word), cat, "词库")
            start = idx + len(word)

    # 2) 正则硬规则
    for m in EMAIL_RE.finditer(text):
        add(m.start(), m.end(), "EMAIL", "规则")

    for m in IDCARD_RE.finditer(text):
        value = m.group(1)
        cert_label = _near_label(
            text, m.start(1),
            ("证书编号", "证书号", "注册号", "证照编号", "资格证", "资质证书", "许可证", "执业证"))
        if (idcard_ok(value) and not cert_label) or _near_label(
            text, m.start(1), ("身份证", "证件号", "证件号码")
        ):
            add(m.start(1), m.end(1), "IDCARD", "规则")
        elif cert_label:
            continue

    for m in MOBILE_RE.finditer(text):
        add(m.start(), m.end(), "PHONE", "规则")
    for m in MOBILE_SEP_RE.finditer(text):
        add(m.start(), m.end(), "PHONE", "规则")
    for m in LANDLINE_RE.finditer(text):
        add(m.start(), m.end(), "PHONE", "规则")
    for hit in _grouped_number_hits(text):
        add(hit.start, hit.end, hit.category, "规则", hit.text, hit.confidence)

    # 平台/登录账号先判型：否则下面的银行卡号/「账号」锚点会把它抢进 BANK 桶
    for m in PLATFORM_ACCOUNT_RE.finditer(text):
        add(m.start(1), m.end(1), "CONTACT", "规则", m.group(1), "high")

    for m in BANK_CARD_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        # 信用代码/平台账号列里的长数字不是银行卡号，交给对应规则判型
        if _near_label(text, m.start(), ("信用代码", "交易平台", "平台账号", "平台帐号"), width=18):
            continue
        if luhn_ok(digits):
            add(m.start(), m.end(), "BANK", "规则")
    for m in BANK_LABEL_RE.finditer(text):
        end = m.end(1)
        while end > m.start(1) and text[end - 1] in " \t-－":
            end -= 1
        digits = re.sub(r"\D", "", text[m.start(1):end])
        if 10 <= len(digits) <= 24 and not overlaps(used, m.start(1), end):
            add(m.start(1), end, "BANK", "规则")

    for m in USCC_RE.finditer(text):
        value = m.group()
        checksum_ok = uscc_ok(value)
        # 18 位形态本身不足以判型：校验位不过时必须由左侧科目名兜底，
        # 否则身份证号末位打错、编号被 OCR 拉长都会落进信用代码桶。
        if not checksum_ok and not _near_label(
            text, m.start(), ("统一社会信用代码", "社会信用代码", "信用代码"), width=16
        ):
            continue
        add(m.start(), m.end(), "CREDITCODE", "规则", value,
            "high" if checksum_ok else "medium")

    # 信用代码宽松兜底：合成码含 Z/S 等非国标字符时国标字符集正则整体匹配不到，
    # 只要「信用代码」字段锚点在侧，就按整串 18 位字母数字判型，杜绝检出后漏回填。
    for m in USCC_LOOSE_RE.finditer(text):
        if overlaps(used, m.start(), m.end()):
            continue
        if not _near_label(
            text, m.start(), ("统一社会信用代码", "社会信用代码", "信用代码"), width=16
        ):
            continue
        add(m.start(), m.end(), "CREDITCODE", "规则", m.group(), "high")

    # 字段名锚点优先：文书/证照/邮编/证券/机构编码先按左侧锚点判型，再让通用编号兜底
    for m in POSTAL_RE.finditer(text):
        add(m.start(1), m.end(1), "CONTACT", "规则", m.group(1), "high")
    # 邮编列/「邮政编码」表头下的裸 6 位数字：无锚点时也要判 CONTACT，避免明文残留
    for m in BARE_POSTAL_RE.finditer(text):
        if not _near_label(text, m.start(), ("邮编", "邮政编码"), width=16):
            continue
        add(m.start(), m.end(), "CONTACT", "规则", m.group(1), "high")
    # 账号/标识列：整串 slug 一次截全，避免碎片化只遮中段（wx-lj0617-group / da-lj0617）
    for m in ACCOUNT_SLUG_RE.finditer(text):
        if not _near_label(
            text, m.start(1), ("账号", "帐号", "账户", "标识", "用户名", "ID"), width=16
        ):
            continue
        add(m.start(1), m.end(1), "CONTACT", "规则", m.group(1), "high")
    for m in FINANCE_LABEL_RE.finditer(text):
        add(m.start(1), m.end(1), "FINANCE", "规则", m.group(1), "high")
    for m in ORGCODE_LABEL_RE.finditer(text):
        add(m.start(1), m.end(1), "ORGCODE", "规则", m.group(1), "high")
    for m in MATERIAL_LABEL_RE.finditer(text):
        add(m.start(1), m.end(1), "MATERIAL_SPEC", "规则", m.group(1).strip(), "high")
    for m in PERSON_LABEL_RE.finditer(text):
        # 锚点命中的值必须过人名校验：表格里「姓名：时间」这类表头拼出的
        # 「时间」曾在整份标书里被当成 10+ 次人名命中（表头单元格 + 左邻锚点）。
        name = m.group(1)
        if _person_ok(name, require_surname=True):
            add(m.start(1), m.end(1), "PERSON", "规则", name, "high")
    for m in PROJECT_LABEL_RE.finditer(text):
        add(m.start(1), m.end(1), "PROJECTNAME", "规则", m.group(1), "high")
    for m in DOCNO_LABEL_RE.finditer(text):
        add(m.start(1), m.end(1), "DOCNO", "规则", m.group(1), "high")
    for m in CERT_LABEL_RE.finditer(text):
        value = m.group(1)
        if re.search(r"\d{4,}", value):
            add(m.start(1), m.end(1), "CERT", "规则", value, "high")

    for m in CERT_RE.finditer(text):
        value = m.group().strip()
        if value and re.search(r"[0-9A-Za-z]{4,}", value):
            add(m.start(), m.end(), "CERT", "规则", value, "medium")

    for m in CN_AMOUNT_RE.finditer(text):
        add(m.start(), m.end(), _amount_category(text, m.start(), m.end()), "规则")

    for m in CURRENCY_AMOUNT_RE.finditer(text):
        add(m.start(), m.end(), _amount_category(text, m.start(), m.end()), "规则")

    for m in AMOUNT_LABEL_RE.finditer(text):
        end = m.end(2) if m.group(2) else m.end(1)
        # 带百分号的是比率，不是金额：「占限价比例：100.00%」不能被「限价」锚点抢成 AMOUNT
        if not m.group(2) and re.match(r"[ \t]*[%％]", text[end:end + 2]):
            continue
        confidence = _amount_confidence(
            text, m.start(1), end, m.group(1), m.group(2) or "")
        if confidence:
            value = m.group(1) + (m.group(2) or "")
            add(m.start(1), end, _amount_category(text, m.start(1), end), "规则", value, confidence)
    # 带货币单位的完整形态优先于纯数字形态：否则「5,000,000.00元」会先被
    # FORMATTED_AMOUNT 截成「5,000,000.00」，丢掉单位并把尾段留给后续规则
    for m in AMOUNT_UNIT_RE.finditer(text):
        add(m.start(), m.end(), _amount_category(text, m.start(), m.end()), "规则", m.group().strip(), "high")
    for m in FORMATTED_AMOUNT_RE.finditer(text):
        if not _amount_followed_by_noncurrency_unit(text, m.end()) and not _amount_is_technical_metric(text, m.start()):
            add(m.start(), m.end(), _amount_category(text, m.start(), m.end()), "规则", m.group(), "medium")
    for m in AMOUNT_COMMA_RE.finditer(text):
        if not _amount_followed_by_noncurrency_unit(text, m.end()) and not _amount_is_technical_metric(text, m.start()):
            add(m.start(), m.end(), _amount_category(text, m.start(), m.end()), "规则", m.group(), "medium")
    for m in PERCENT_AMOUNT_RE.finditer(text):
        category = _ratio_category(text, m.start(), m.end())
        if category:
            add(m.start(), m.end(), category, "规则", m.group(), "medium")

    # 前缀白名单路由：整串一次截全并按前缀定桶，优先于通用编号规则
    for m in PREFIX_CODE_TOKEN_RE.finditer(text):
        value = m.group(1)
        routed = _prefix_route(value)
        if not routed:
            continue
        category, note = routed
        add(m.start(1), m.end(1), category, "规则", value, "high", route=f"prefix:{note}")

    for m in CODE_LABEL_RE.finditer(text):
        value = _trim_code_value(m.group(1))
        if (not value or not re.search(r"\d", value)
                or re.fullmatch(r"TC-\d{3}", value, re.I)
                or MATERIAL_SPEC_RE.fullmatch(value) or WORK_ORDER_CODE_RE.fullmatch(value)):
            continue
        value_start = m.start(1) + m.group(1).find(value)
        routed = _prefix_route(value)
        if routed:
            category, note = routed
            add(value_start, value_start + len(value), category, "规则", value, "high",
                route=f"prefix:{note}")
            continue
        label_routed = _code_label_route(text, value_start)
        if label_routed:
            category, note = label_routed
            add(value_start, value_start + len(value), category, "规则", value, "high",
                route=f"label:{note}")
            continue
        # 未命中白名单前缀：保守遮蔽为 CODE，标记中置信待复核，不自动写入语义桶
        if _code_like_shape(value):
            add(value_start, value_start + len(value), "CODE", "规则", value, "medium",
                route="unmatched")
        else:
            add(value_start, value_start + len(value), "CODE", "规则", value, "high")
    for m in TENDER_CODE_RE.finditer(text):
        add(m.start(), m.end(), "CODE", "规则", m.group(), "high")
    for m in PROJECT_NAME_RE.finditer(text):
        value = m.group(1)
        if value not in PROJECT_GENERIC and len(value) >= 4:
            add(m.start(1), m.end(1), "PROJECTNAME", "规则", value, "high")
    for m in ALNUM_CODE_RE.finditer(text):
        value = m.group()
        if (re.fullmatch(r"ISO\d{4,8}", value, re.I) or re.fullmatch(r"YJ-\d{2}", value, re.I)
                or re.fullmatch(r"TC-\d{3}", value, re.I)
                or MATERIAL_SPEC_RE.fullmatch(value) or WORK_ORDER_CODE_RE.fullmatch(value)):
            continue
        letters = sum(char.isalpha() for char in value)
        numbers = sum(char.isdigit() for char in value)
        if _code_material_or_model(text, m.start(), m.end()):
            continue
        routed = _prefix_route(value)
        if routed:
            category, note = routed
            add(m.start(), m.end(), category, "规则", value, "high", route=f"prefix:{note}")
            continue
        label_routed = _code_label_route(text, m.start())
        if label_routed:
            category, note = label_routed
            add(m.start(), m.end(), category, "规则", value, "high", route=f"label:{note}")
            continue
        has_label = _near_label(text, m.start(), ("编号", "代号", "标号", "项目号"), width=14)
        structured_code = bool(re.search(r"[-_/]\d{4}(?:[-_/]|$)", value))
        if letters >= 2 and numbers >= 3 and (has_label or structured_code):
            if _code_like_shape(value):
                add(m.start(), m.end(), "CODE", "规则", value, "medium", route="unmatched")
            else:
                add(m.start(), m.end(), "CODE", "规则", value, "high")
        elif letters >= 2 and numbers >= 1:
            add(m.start(), m.end(), "CODE", "规则", value, "medium", route="unmatched")

    for hit in find_extended_entities(text):
        add(hit.start, hit.end, hit.category, "规则", hit.text)

    for m in ROAD_INTERSECTION_RE.finditer(text):
        value = _trim_noise(m.group(1), ("项目位于", "位于", "地处", "途经", "起于", "止于"))
        if not value:
            continue
        start = m.start(1) + m.group(1).find(value)
        add(start, start + len(value), "PUBLIC_PLACE", "规则", value, "high")
    for m in ROAD_SEGMENT_RE.finditer(text):
        add(m.start(), m.end(), "PUBLIC_PLACE", "规则", m.group(), "high")
    for m in GOV_UNIT_RE.finditer(text):
        # 正则前缀会吞掉「项目采购人为」这类引导语，先裁边再落 span，避免把动词一起遮掉
        value = _trim_noise(m.group(), ("项目采购人为", "采购人为", "采购人", "招标人为", "招标人", "本项目", "项目"))
        if not value:
            continue
        start = m.start() + m.group().find(value)
        add(start, start + len(value), "GOV_UNIT", "规则", value, "high")
    for m in ROAD_NAME_RE.finditer(text):
        used.append((m.start(), m.end()))
    for m in STREET_RANGE_RE.finditer(text):
        used.append((m.start(), m.end()))

    for hit in find_addresses(text):
        add(hit.start, hit.end, "ADDRESS", "规则", hit.text)

    # 银行分支机构先于公司名判型：「中国工商银行杭州分行」不能被截成「中国工商银行」。
    # 网点名前的引导词需先裁掉，否则「公司联合临江农商银行…」会吞掉左侧真实公司名尾部，
    # 让公司命中因 span 重叠被整条丢弃（表现为公司名漏遮）。
    for m in BANK_BRANCH_RE.finditer(text):
        value = _trim_noise(m.group(), BANK_BRANCH_LEAD_NOISE)
        if not value:
            continue
        add(m.end() - len(value), m.end(), "BANK_BRANCH", "规则", value, "high")

    for hit in find_companies(text):
        add(hit.start, hit.end, hit.category, "规则", hit.text)

    for m in PERSON_ROLE_RE.finditer(text):
        name = m.group(1)
        # 角色锚点后必须像真实人名（有姓氏）：「授权代表：签字或盖章」不能把人造词吃掉。
        if _person_ok(name, require_surname=True):
            add(m.start(1), m.end(1), "PERSON", "规则")
    for m in NAME_STANDALONE_RE.finditer(text):
        name = m.group(1)
        if _person_ok(name, require_surname=True):
            standalone_person.append((m.start(1), m.end(1), name))

    # 3) 本地智能：可插拔 NER（内置 ONNX 优先，jieba 兜底）
    if use_smart:
        raw_ner_hits = _raw_ner_hits(text)
        for hit in ner_hits(text, raw_hits=raw_ner_hits):
            if hit.category == "PERSON" and followed_by_model(hit.end) and not _near_label(
                text, hit.start, PERSON_ROLE_LABELS, width=14
            ):
                continue
            if domain_stop_ok(hit.text, hit.category, hit.start):
                add(hit.start, hit.end, hit.category, "智能", hit.text, "medium")
        for start, end, name in standalone_person:
            if domain_stop_ok(name, "PERSON", start) and any(
                item.get("category") == "PERSON"
                and int(item.get("start", -1)) < end
                and int(item.get("end", -1)) > start
                for item in raw_ner_hits
            ):
                add(start, end, "PERSON", "规则", name)

    for match in PERSON_CONTEXT_RE.finditer(text):
        for group_index in range(1, PERSON_CONTEXT_RE.groups + 1):
            name = (match.group(group_index) or "").strip()
            if name and _person_ok(name, require_surname=True) and name not in COMPANY_GENERIC:
                add(match.start(group_index), match.end(group_index), "PERSON", "规则", name, "medium")

    hits = _reclassify_company_terms(hits)
    # 模型也会把「XX专家团队」判成公司，统一按内部组织丢掉
    hits = [h for h in hits
            if not (h.category == "COMPANY"
                    and (h.text.endswith(COMPANY_BAD_TAIL)
                         or COMPANY_DESCRIPTOR_RE.match(h.text)))]
    hits = _expand_code_spans(text, hits)
    hits.sort(key=lambda h: h.start)
    return hits


# 客户名单/品牌短名常被模型判成人名：「万科、华润、龙湖、金地…」。
# 这些词本身是机构/品牌，按公司处理（占位符与策略都用公司口径），不要当人名。
PERSON_AS_COMPANY_WORDS = {
    "万科", "华润", "龙湖", "金地", "莱蒙", "华侨城", "国药", "小米", "耐克",
    "联想", "佳沃", "五矿", "保利", "碧桂园", "恒大", "绿地", "中海", "招商",
    "远洋", "华润置地", "中粮", "中冶", "中航", "首创", "金茂", "世茂", "融创",
}
PERSON_AS_COMPANY_ENDS = (
    "证券", "银行", "保险", "基金", "信托", "控股", "地产", "置业", "矿业",
    "实业", "医药", "药业", "科技", "电子", "能源", "传媒", "物流", "贸易",
    "环保", "通信", "网络", "软件", "智能", "教育", "广告", "装饰", "园林",
    "机械", "检测", "认证", "汽车", "化工", "钢铁", "事务所", "研究院",
)


def _reclassify_company_terms(hits: list[Hit]) -> list[Hit]:
    """把「像机构/品牌」的人名命中改判为公司，避免复核列表出现「人名：万科」。"""
    for hit in hits:
        if hit.category != "PERSON":
            continue
        if hit.text in PERSON_AS_COMPANY_WORDS or hit.text.endswith(PERSON_AS_COMPANY_ENDS):
            hit.category = "COMPANY"
    return hits


_CODE_TOKEN_CHARS = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_/"
)
_CODE_EXPAND_CATS = {"CODE", "DOCNO", "CERT", "CREDITCODE", "ORGCODE", "FINANCE", "MATERIAL_SPEC"}


def _expand_code_spans(text: str, hits: list[Hit]) -> list[Hit]:
    """把编号类命中扩展到完整 token，避免只截到后半段、前缀碎片漏遮。

    例：`ZSB-HC-2026-0142` 无字段锚点时通用编号正则只吃到 `HC-2026-0142`，
    `ZSB-` 就留在明文里。这里按纯 ASCII 字母/数字/连字符边界向外扩到整串，
    再丢掉被更长命中完全覆盖的碎片。
    """
    expanded: list[Hit] = []
    for hit in hits:
        if hit.category in _CODE_EXPAND_CATS:
            start, end = hit.start, hit.end
            while start > 0 and text[start - 1] in _CODE_TOKEN_CHARS:
                start -= 1
            while end < len(text) and text[end] in _CODE_TOKEN_CHARS:
                end += 1
            if (start, end) != (hit.start, hit.end):
                hit = Hit(start, end, hit.category, text[start:end], hit.source,
                          hit.confidence, hit.occurrence_key, hit.role, hit.anchor, hit.policy,
                          route=hit.route)
        expanded.append(hit)
    # 扩展后可能互相包含：保留长命中，去掉被完全覆盖的碎片
    result: list[Hit] = []
    for hit in sorted(expanded, key=lambda h: (-(h.end - h.start), h.start)):
        if any(hit.start >= kept.start and hit.end <= kept.end for kept in result):
            continue
        result.append(hit)
    return sorted(result, key=lambda h: h.start)


def detect_with_context(text: str, context: str = "", **kwargs) -> list[Hit]:
    """表格单元格用左邻单元格当锚点上下文。

    锚点（如「统一社会信用代码」「姓名」「产品品牌」）常与值分处相邻两格，
    单独检测会丢锚点。这里把上下文拼成前缀再检测，命中后把偏移裁回本格。
    """
    context = (context or "").strip().rstrip("：: ")
    if not context or len(text) > 80:
        return detect(text, **kwargs)
    prefix = context[-30:] + "："
    offset = len(prefix)
    hits: list[Hit] = []
    for hit in detect(prefix + text, **kwargs):
        if hit.start < offset:
            if hit.end <= offset:
                continue
            hit.start = offset
        hit.start -= offset
        hit.end -= offset
        hits.append(hit)
    return hits


# =====================================================================
# 五、文档遍历 / run 级替换
# =====================================================================
def iter_paragraphs(doc) -> Iterable[Paragraph]:
    """正文、表格（含嵌套）、文本框、页眉页脚、脚注/尾注/批注里的段落"""
    # 说明：不要用 id(p) 去重。lxml 的节点代理对象可能被回收并复用内存地址，
    # 用 id() 记已访问会导致部分段落被误跳过（表格、正文后半段最容易中招）。
    for p in doc.element.body.iter(qn("w:p")):
        yield Paragraph(p, doc)

    seen_content_parts: set[str] = set()
    content_parts = ("comments.xml", "footnotes.xml", "endnotes.xml")
    for part in doc.part.package.iter_parts():
        try:
            part_name = str(part.partname)
        except Exception:
            continue
        if part_name in seen_content_parts:
            continue
        if not any(part_name.endswith(name) for name in content_parts):
            continue
        seen_content_parts.add(part_name)
        element = getattr(part, "element", None)
        if element is None:
            continue
        for p in element.iter(qn("w:p")):
            yield Paragraph(p, doc)

    seen_parts: set[str] = set()
    for section in doc.sections:
        for hf in (
            section.header, section.footer,
            section.first_page_header, section.first_page_footer,
            section.even_page_header, section.even_page_footer,
        ):
            try:
                if hf.is_linked_to_previous:
                    continue
                part_name = str(hf.part.partname)
                if part_name in seen_parts:
                    continue
                seen_parts.add(part_name)
                for p in hf._element.iter(qn("w:p")):
                    yield Paragraph(p, doc)
            except Exception:
                continue


def iter_runs(para: Paragraph) -> list[Run]:
    """包含超链接、智能标记等嵌套结构里的 run"""
    return [Run(r, para) for r in para._p.iter(qn("w:r"))]


def paragraph_text(para: Paragraph) -> str:
    return "".join(r.text for r in iter_runs(para))


def _replace_spans(para: Paragraph, plan: list[tuple[list[tuple[int, int, int]], str]]):
    """按 run 级区间替换，从右往左执行，保留字体格式"""
    runs = iter_runs(para)
    if not runs:
        return
    runs_text = [r.text for r in runs]
    for spans, repl in reversed(plan):
        first_ri, fs, _ = spans[0]
        last_ri, _, le = spans[-1]
        if first_ri == last_ri:
            t = runs_text[first_ri]
            runs_text[first_ri] = t[:fs] + repl + t[le:]
        else:
            runs_text[first_ri] = runs_text[first_ri][:fs] + repl
            for ri, _fs, _fe in spans[1:-1]:
                runs_text[ri] = ""
            runs_text[last_ri] = runs_text[last_ri][le:]
    for i, r in enumerate(runs):
        if r.text != runs_text[i]:
            r.text = runs_text[i]


MASK_COLOR = "D9D9D9"


def _apply_mask_color(para: Paragraph, color: str = MASK_COLOR) -> None:
    """涂色遮罩：把含遮罩字符（█）的片段拆成独立 run 并着浅灰色。
    拆出来的 run 是从前一个 run 深拷贝的，会带上遮罩的浅灰字符格式，
    因此非遮罩片段必须还原原始 rPr，否则浅灰会泄漏到后续整段正文。"""
    marker = "█"
    for run in list(iter_runs(para)):
        text = run.text
        if marker not in text:
            continue
        original_rpr = copy.deepcopy(run._r.rPr)
        segments: list[tuple[str, bool]] = []
        for ch in text:
            is_mask = ch == marker
            if segments and segments[-1][1] == is_mask:
                segments[-1] = (segments[-1][0] + ch, is_mask)
            else:
                segments.append((ch, is_mask))
        current = run
        for index, (segment_text, is_mask) in enumerate(segments):
            if index:
                element = copy.deepcopy(current._r)
                current._r.addnext(element)
                current = Run(element, para)
            current.text = segment_text
            if is_mask:
                current.font.color.rgb = RGBColor.from_string(color)
            else:
                _restore_rpr(current._r, original_rpr)


def _restore_rpr(run_element, original_rpr) -> None:
    """用原始 rPr 覆盖 run 的字符格式，避免继承到别处的字体颜色。"""
    current = run_element.rPr
    if current is not None:
        run_element.remove(current)
    if original_rpr is not None:
        run_element.insert(0, copy.deepcopy(original_rpr))


def _recolor_masks(doc) -> None:
    """全文档统一遮罩色：任何路径写入的 █ 都必须着浅灰。

    首轮替换后会调用 _apply_mask_color，但「二轮回填」「残余补遮」等路径
    只写了 █ 没有着色，导致同一份文档里黑块与浅灰块并存。
    """
    for para in iter_paragraphs(doc):
        if "█" in paragraph_text(para):
            _apply_mask_color(para)


VML_NS = "urn:schemas-microsoft-com:vml"
EMU_PER_PIXEL = 9525
# 浏览器可直接渲染的图片格式；其余（emf/wmf 等）预览里给占位提示
PREVIEW_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg"}


def _docx_image_count(doc) -> int:
    """文档包内图片文件数（去重），用于提示「图片内容未参与脱敏」。"""
    seen: set[str] = set()
    for part in doc.part.package.iter_parts():
        for rel in getattr(part, "rels", {}).values():
            if getattr(rel, "is_external", False):
                continue
            if not str(getattr(rel, "reltype", "")).endswith("/image"):
                continue
            target = str(getattr(getattr(rel, "target_part", None), "partname", "") or "")
            if target:
                seen.add(target)
    return len(seen)


def _image_preview_block(doc, rid: str, element) -> Optional[dict]:
    """把一个图片引用转成预览块；只暴露 word/media 内的相对路径。"""
    rel = doc.part.rels.get(rid or "")
    if rel is None or getattr(rel, "is_external", False):
        return None
    if not str(getattr(rel, "reltype", "")).endswith("/image"):
        return None
    partname = str(getattr(rel.target_part, "partname", "")).lstrip("/")
    if not partname.startswith("word/media/"):
        return None
    suffix = Path(partname).suffix.lower()
    width = height = 0
    for extent in element.iter(qn("wp:extent")):
        try:
            width = round(int(extent.get("cx") or 0) / EMU_PER_PIXEL)
            height = round(int(extent.get("cy") or 0) / EMU_PER_PIXEL)
        except (TypeError, ValueError):
            width = height = 0
        break
    if not width:
        # VML（w:pict）用 pt 标注尺寸
        style = element.get("style") or ""
        m_w = re.search(r"width:\s*([\d.]+)pt", style)
        m_h = re.search(r"height:\s*([\d.]+)pt", style)
        if m_w and m_h:
            width = round(float(m_w.group(1)) * 96 / 72)
            height = round(float(m_h.group(1)) * 96 / 72)
    if suffix not in PREVIEW_IMAGE_SUFFIXES:
        # emf/wmf 等浏览器不支持，给出占位说明，避免预览里整段空白
        return {
            "type": "image", "level": 0, "label": "", "changed": False,
            "media": "", "width": width, "height": height,
            "note": f"图片格式（{suffix or '未知'}）不支持预览，导出文档中仍保留原图",
        }
    return {
        "type": "image", "level": 0, "label": "", "changed": False,
        "media": partname, "width": width, "height": height,
    }


def _paragraph_image_blocks(para, doc) -> list[dict]:
    """提取段落里的图片（DrawingML + VML），按文档顺序返回预览块。"""
    blocks: list[dict] = []
    for drawing in para._p.iter(qn("w:drawing")):
        blip = next(iter(drawing.iter(qn("a:blip"))), None)
        if blip is None:
            continue
        rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
        block = _image_preview_block(doc, rid, drawing)
        if block:
            blocks.append(block)
    for imagedata in para._p.iter(f"{{{VML_NS}}}imagedata"):
        rid = imagedata.get(qn("r:id"))
        block = _image_preview_block(doc, rid, imagedata)
        if block:
            blocks.append(block)
    return blocks


def _residual_value_ok(value: str, category: str = "") -> bool:
    """跨段落补遮只对"足够长、非泛词"的敏感值生效。

    短词/泛词（如「说明」「报告」）即便在某个表格里被误判，也不能据此全篇替换，
    否则会把正文里的普通词一起打码，造成预览与实际脱敏稿不一致。
    人名/机构/项目名等实体本身多为 2-3 字，按类别放宽长度门槛，避免真名漏遮。
    """
    if category in {"PERSON", "COMPANY", "GOV_UNIT", "BRAND", "PROJECTNAME"}:
        if len(value) < 2:
            return False
    elif len(value) < 4:
        return False
    if value in COMMON_BLACKLIST or value in PERSON_BLACKLIST or value in PROJECT_GENERIC:
        return False
    return True


def _apply_known_values_docx(doc, factory: "ReplacementFactory") -> None:
    """用首轮已确认的原文→掩码映射，在全文档补遮重复出现的同一敏感值。"""
    known: dict[str, str] = {}
    for item in factory.items:
        original = item.get("original") or ""
        repl = item.get("replacement") or ""
        if original and repl and original != repl and _residual_value_ok(
                original, str(item.get("category") or "")):
            known.setdefault(original, repl)
    if not known:
        return
    keys = sorted(known, key=len, reverse=True)
    for para in iter_paragraphs(doc):
        text = paragraph_text(para)
        if not text:
            continue
        used: list[tuple[int, int]] = []
        found: list[tuple[int, int, str]] = []
        for key in keys:
            start = 0
            while True:
                idx = text.find(key, start)
                if idx < 0:
                    break
                end = idx + len(key)
                if not any(idx < e and end > s for s, e in used):
                    used.append((idx, end))
                    found.append((idx, end, known[key]))
                start = end
        if not found:
            continue
        runs_text = [r.text for r in iter_runs(para)]
        plan = []
        for start, end, repl in sorted(found):
            spans_plan = _spans_for([Hit(start, end, "COMPANY", "", "规则", "high")], runs_text)
            if spans_plan:
                plan.append((spans_plan[0][0], repl))
        if plan:
            _replace_spans(para, plan)


def _spans_for(hits: list[Hit], runs_text: list[str]) -> list[tuple[list[tuple[int, int, int]], str]]:
    plan: list[tuple[list[tuple[int, int, int]], str]] = []
    total = sum(len(t) for t in runs_text)
    for hit in hits:
        s, e = hit.start, hit.end
        if s < 0 or e > total:
            continue
        pos, spans = 0, []
        for ri, t in enumerate(runs_text):
            rl = len(t)
            if pos + rl > s and pos < e:
                spans.append((ri, max(s - pos, 0), min(e - pos, rl)))
            pos += rl
        if spans:
            plan.append((spans, hit))
    return plan


# =====================================================================
# 六、替换工厂（占位符 / 拟真 / 星号 / 删除）
# =====================================================================
COMPANY_FAKE = [
    "启元建设工程有限公司", "恒泰工程集团有限公司", "华筑建设发展有限公司",
    "中远市政工程有限公司", "博远建筑工程有限公司", "嘉禾建设集团有限公司",
    "瑞成工程有限责任公司", "天工建设有限公司", "新程交通建设有限公司",
    "正弘工程有限公司", "联创建设工程有限公司", "安泰建设集团有限公司",
    "弘毅建筑工程有限公司", "远景市政建设有限公司", "同和建设发展有限公司",
    "恒信工程有限公司", "兴华建设集团有限公司", "中元建设工程有限公司",
    "德胜建筑工程有限公司", "开元建设有限公司",
]
PERSON_FAKE = [
    "王明", "李华", "张强", "刘洋", "陈静", "杨帆", "赵磊", "黄敏",
    "周涛", "吴婷", "徐亮", "孙悦", "马超", "朱琳", "胡军", "郭静",
    "何平", "高翔", "林峰", "罗丹", "郑凯", "梁雪", "谢峰", "宋佳",
    "韩磊", "唐宁", "许静", "邓超", "曹阳", "彭飞",
]
ADDRESS_FAKE = [
    "北京市朝阳区新元路{a}号", "上海市浦东新区云台路{a}号",
    "广州市天河区明德路{a}号", "深圳市南山区科苑路{a}号",
    "杭州市西湖区文新路{a}号", "成都市武侯区锦江路{a}号",
    "南京市建邺区江东中路{a}号", "武汉市洪山区珞喻路{a}号",
]
CN_DIGIT_MAP = {
    "壹": "叁", "贰": "柒", "叁": "伍", "肆": "玖", "伍": "贰",
    "陆": "捌", "柒": "壹", "捌": "肆", "玖": "陆", "零": "零",
}
AMOUNT_NUM_CHARS = set("0123456789" + "零壹贰叁肆伍陆柒捌玖")
# 金额类遮蔽只替换数字，保留货币符号与计量单位（万元、元、%等不构成敏感片段）
MONEY_ONLY_CATS = {
    "AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST",
    "FINANCE_METRIC", "REG_CAPITAL", "AMOUNT_DEPOSIT",
}
ADMIN_HEAD_RE = re.compile(
    r"^(?:[\u4e00-\u9fa5]{1,3}(?:省|市|自治区)"
    r"|北京|天津|上海|重庆"
    r"|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南"
    r"|广东|海南|四川|贵州|云南|陕西|甘肃|青海"
    r"|内蒙古|广西|西藏|宁夏|新疆)"
)


def star_mask(text: str, cat: str, strength: str = "balanced") -> str:
    if strength == "strict":
        # 严格合规档：整段遮蔽，不保留任何原文片段（仅金额类保留货币符号与计量单位）
        if cat in MONEY_ONLY_CATS:
            return "".join("*" if c in AMOUNT_NUM_CHARS else c for c in text)
        return "*" * max(1, len(text))
    # 账号/网址/车牌/信用代码：整串等长遮蔽，不保留任何英文或数字残段
    # （旧实现保留前 2 位，会留下 wx-…-group、da-…-17 这类可复原片段）
    if cat in {"CREDITCODE", "VEHICLE", "CONTACT"}:
        return "*" * max(1, len(text))
    if cat == "PERSON":
        if len(text) <= 1:
            return "**"
        return text[0] + "**"
    if cat == "PHONE":
        if strength == "readable":
            return text[:3] + "*" * max(0, len(text) - 5) + text[-2:]
        return text[:3] + "****" + text[-4:]
    if cat == "IDCARD":
        if strength == "readable":
            return text[:6] + "*" * max(0, len(text) - 10) + text[-4:]
        return text[:6] + "********" + text[-4:]
    if cat == "BANK":
        if strength == "readable":
            return text[:6] + "*" * max(0, len(text) - 10) + text[-4:]
        return text[:4] + "*" * max(0, len(text) - 8) + text[-4:]
    if cat == "EMAIL":
        return text.partition("@")[0][:2] + "****"
    if cat in MONEY_ONLY_CATS:
        return "".join("*" if c in AMOUNT_NUM_CHARS else c for c in text)
    if cat == "CREDITCODE":
        if strength == "readable":
            return text[:4] + "*" * max(0, len(text) - 4)
        return text[:2] + "*" * max(0, len(text) - 2)
    if cat == "COMPANY":
        admin_head = ADMIN_HEAD_RE.match(text)
        if admin_head:
            return admin_head.group(0) + "****"
        return "********"
    if cat == "VEHICLE":
        if len(text) >= 3 and text[0] in "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领":
            return text[:2] + "****"
        return "****"
    if cat == "FINANCE":
        if len(text) >= 6:
            return text[:3] + "*" * max(0, len(text) - 6) + text[-3:]
        return "*" * max(1, len(text))
    return text[:2] + "****"


def _permute_digits(text: str, seed: str) -> str:
    rng = random.Random(seed)
    out = []
    for i, ch in enumerate(text):
        if ch.isdigit():
            prev_digit = i > 0 and text[i - 1].isdigit()
            out.append(str(rng.randrange(10)) if prev_digit else ch)
        else:
            out.append(ch)
    return "".join(out)


def _permute_code(text: str, seed: str, keep_years: bool = False) -> str:
    """保持原格式替换字母与数字；keep_years=True 时保留 19xx/20xx 年份"""
    rng = random.Random(seed)
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if keep_years and ch.isdigit() and (i == 0 or not text[i - 1].isdigit()):
            m = re.match(r"(?:19|20)\d{2}(?!\d)", text[i:])
            if m:
                out.append(m.group(0))
                i += 4
                continue
        if ch.isascii() and ch.isalpha():
            c = rng.choice(letters)
            out.append(c.lower() if ch.islower() else c)
        elif ch.isdigit():
            out.append(str(rng.randrange(10)))
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _fake_idcard(seq: int) -> str:
    body = "11010119900101" + f"{seq % 1000:03d}"
    return body + idcard_check_digit(body)


def _fake_bank(seq: int) -> str:
    prefix = "622202" + f"{seq % 10_000_000_000:010d}"
    return prefix + luhn_check_digit(prefix)


def _fake_uscc(seq: int) -> str:
    body = "91110000" + f"{seq % 100_000_000:08d}" + "X"
    return body + uscc_check_digit(body)


# ---------------------------------------------------------------------
# 拟真伪装生成器：输出与原值格式一致、互不重复的虚构值
# ---------------------------------------------------------------------
CN_DIGITS_TEXT = "〇一二三四五六七八九"

COMPANY_PREFIX_FAKE = [
    "启元", "恒泰", "华筑", "中远", "博远", "嘉禾", "瑞成", "天工", "新程", "正弘",
    "联创", "安泰", "弘毅", "远景", "同和", "恒信", "兴华", "中元", "德胜", "开元",
    "澄江", "云岭", "东海", "临川", "新衡", "星澜", "远川", "嘉盛", "汇通", "恒昌",
    "锐恒", "铭远", "普华", "卓越", "辰光", "立信", "天衡", "百川", "明远", "润泽",
]
COMPANY_INDUSTRY_FAKE = [
    "建设工程", "工程集团", "建设发展", "市政工程", "建筑工程", "建设集团",
    "交通建设", "科技发展", "实业", "控股集团", "环保科技", "智能装备",
    "新材料", "新能源", "机电安装", "装饰工程", "水利工程", "电力工程",
    "通信技术", "工程咨询",
]
COMPANY_KIND_FAKE = ["有限公司", "有限责任公司", "股份有限公司"]

SURNAME_FAKE = [
    "王", "李", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴", "徐", "孙", "马", "朱",
    "胡", "郭", "何", "高", "林", "罗", "郑", "梁", "谢", "宋", "唐", "许", "邓", "曹",
    "彭", "曾", "田", "董", "袁", "潘", "于", "蒋", "蔡", "余", "杜", "叶", "程", "苏",
    "魏", "吕", "丁", "任", "沈", "姚", "卢", "姜", "崔", "钟", "谭", "陆", "汪", "范",
    "金", "石", "廖", "贾", "夏", "韦", "方", "白", "邹", "孟", "熊", "秦", "邱", "江",
    "尹", "薛", "段", "雷", "侯", "龙", "史", "陶", "黎", "贺", "顾", "毛", "郝", "龚",
    "邵", "万", "钱", "严", "武", "戴", "莫", "孔", "向", "汤",
]
GIVEN_FAKE = [
    "伟", "芳", "娜", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳", "杰", "娟",
    "涛", "明", "超", "秀", "霞", "平", "刚", "桂", "英", "华", "建", "国", "文", "辉",
    "红", "春", "云", "鹏", "浩", "宇", "鑫", "琳", "帆", "宁", "悦", "雪", "峰", "丹",
    "凯", "佳", "婷", "亮", "晨", "博", "昊", "然", "远", "航", "璇", "玥", "韬", "嘉",
    "筠", "越", "群", "恒",
]

PLATE_PROVINCE_FAKE = "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼"
PLATE_LETTER_FAKE = "ABCDEFGHJKLMNPQRSTUVWXYZ"

BANK_FAKE = [
    "中国工商银行", "中国建设银行", "中国农业银行", "中国银行", "交通银行",
    "招商银行", "中信银行", "兴业银行", "浦发银行", "民生银行",
]
CITY_FAKE = ["江州市", "东海市", "云岭市", "澄江市", "新安市", "临川市", "南屏市", "河东市"]
BRANCH_FAKE = ["分行营业部", "城东支行", "高新区支行", "新北支行", "滨江支行", "开发区支行", "中心支行", "城南支行"]
ROAD_FAKE = ["云台路", "文新路", "明德路", "科苑路", "锦江路", "江东中路", "新元路", "望江路", "清川路", "云龙路"]
PROJECT_FAKE = [
    "澄江科创园二期工程", "云岭智能制造基地项目", "东海新材料产业园一期",
    "临川数字产业园建设项目", "南屏智慧物流中心项目", "青川生态修复综合治理工程",
    "滨江人才公寓建设项目", "江东新区综合管廊工程",
]
BRAND_FAKE = ["星澜", "云启", "澄光", "远川", "新衡", "博岚", "天恪", "恒映", "启帆", "锐科"]
DOMAIN_FAKE = ["donghai", "jiangzhou", "yunling", "chengjiang", "xinan", "linchuan", "nanping", "yunlan"]


def _fake_company(seq: int) -> str:
    p = len(COMPANY_PREFIX_FAKE)
    i = len(COMPANY_INDUSTRY_FAKE)
    prefix = COMPANY_PREFIX_FAKE[seq % p]
    industry = COMPANY_INDUSTRY_FAKE[(seq // p) % i]
    kind = COMPANY_KIND_FAKE[(seq // (p * i)) % len(COMPANY_KIND_FAKE)]
    return prefix + industry + kind


def _fake_person(text: str, seq: int) -> str:
    s = len(SURNAME_FAKE)
    g = len(GIVEN_FAKE)
    surname = SURNAME_FAKE[seq % s]
    first = GIVEN_FAKE[(seq // s) % g]
    if len(text) <= 2:
        return surname + first
    second = GIVEN_FAKE[(seq // (s * g)) % g]
    if second == first:
        second = GIVEN_FAKE[(GIVEN_FAKE.index(first) + 1) % g]
    return surname + first + second


def _cn_number(token: str) -> Optional[int]:
    token = token.strip()
    if not token:
        return None
    if "十" in token:
        head, _, tail = token.partition("十")
        try:
            tens = CN_DIGITS_TEXT.index(head) if head else 1
            ones = CN_DIGITS_TEXT.index(tail) if tail else 0
        except ValueError:
            return None
        return tens * 10 + ones
    try:
        return int("".join(str(CN_DIGITS_TEXT.index(ch)) for ch in token))
    except ValueError:
        return None


def _cn_year(year: int) -> str:
    return "".join(CN_DIGITS_TEXT[int(d)] for d in str(year))


def _cn_month(month: int) -> str:
    if month < 10:
        return CN_DIGITS_TEXT[month]
    if month == 10:
        return "十"
    return "十" + CN_DIGITS_TEXT[month - 10]


def _cn_day(day: int) -> str:
    if day < 10:
        return CN_DIGITS_TEXT[day]
    if day == 10:
        return "十"
    if day < 20:
        return "十" + CN_DIGITS_TEXT[day - 10]
    return CN_DIGITS_TEXT[day // 10] + "十" + (CN_DIGITS_TEXT[day % 10] if day % 10 else "")


def _shift_date(year: int, month: int, day: int, days: int):
    try:
        return datetime(year, month, day) + timedelta(days=days)
    except ValueError:
        return None


_DATE_PATTERNS = [
    (re.compile(r"^(\d{4})(\s*年\s*)(\d{1,2})(\s*月\s*)(\d{1,2})(\s*日)$"), "ar_ymd"),
    (re.compile(r"^(\d{4})(\s*年\s*)(\d{1,2})(\s*月)$"), "ar_ym"),
    (re.compile(r"^(\d{4})(\s*年)$"), "ar_y"),
    (re.compile(r"^(\d{4})([-/.])(\d{1,2})\2(\d{1,2})$"), "ar_sep"),
    (re.compile(r"^(\d{4})([-/.])(\d{1,2})$"), "ar_sep_ym"),
    (re.compile(r"^(\d{1,2})(\s*月\s*)(\d{1,2})(\s*日)$"), "ar_md"),
    (re.compile(r"^([〇一二三四五六七八九]{2,4})(\s*年\s*)([一二三四五六七八九十]{1,3})(\s*月\s*)"
                r"([一二三四五六七八九十]{1,3})(\s*日)$"), "cn_ymd"),
    (re.compile(r"^([〇一二三四五六七八九]{2,4})(\s*年\s*)([一二三四五六七八九十]{1,3})(\s*月)$"), "cn_ym"),
    (re.compile(r"^([〇一二三四五六七八九]{2,4})(\s*年)$"), "cn_y"),
    (re.compile(r"^([一二三四五六七八九十]{1,3})(\s*月\s*)([一二三四五六七八九十]{1,3})(\s*日)$"), "cn_md"),
]


def _fake_date(text: str, seed: str) -> str:
    """保持原日期写法（阿拉伯数字/中文数字、有无空格、分隔符）替换为虚构日期"""
    source = text.strip()
    rng = random.Random(seed)
    days = -rng.randint(10, 240)

    def pad_like(value: int, token: str) -> str:
        return f"{value:0{len(token)}d}" if token.startswith("0") else str(value)

    for pattern, kind in _DATE_PATTERNS:
        match = pattern.fullmatch(source)
        if not match:
            continue
        groups = match.groups()
        if kind == "ar_ymd":
            year, month, day = int(groups[0]), int(groups[2]), int(groups[4])
            shifted = _shift_date(year, month, day, days)
            if not shifted:
                return ""
            return (f"{shifted.year}{groups[1]}{pad_like(shifted.month, groups[2])}"
                    f"{groups[3]}{pad_like(shifted.day, groups[4])}{groups[5]}")
        if kind == "ar_ym":
            year, month, day = int(groups[0]), int(groups[2]), 1
            shifted = _shift_date(year, month, day, days)
            if not shifted:
                return ""
            return f"{shifted.year}{groups[1]}{pad_like(shifted.month, groups[2])}{groups[3]}"
        if kind == "ar_y":
            return f"{int(groups[0]) - rng.randint(1, 3)}{groups[1]}"
        if kind == "ar_sep":
            year, month, day = int(groups[0]), int(groups[2]), int(groups[3])
            shifted = _shift_date(year, month, day, days)
            if not shifted:
                return ""
            sep = groups[1]
            return (f"{shifted.year}{sep}{pad_like(shifted.month, groups[2])}"
                    f"{sep}{pad_like(shifted.day, groups[3])}")
        if kind == "ar_sep_ym":
            year, month, day = int(groups[0]), int(groups[2]), 1
            shifted = _shift_date(year, month, day, days)
            if not shifted:
                return ""
            return f"{shifted.year}{groups[1]}{pad_like(shifted.month, groups[2])}"
        if kind == "ar_md":
            month, day = int(groups[0]), int(groups[2])
            shifted = _shift_date(2026, month, day, days)
            if not shifted:
                return ""
            return (f"{pad_like(shifted.month, groups[0])}{groups[1]}"
                    f"{pad_like(shifted.day, groups[2])}{groups[3]}")
        if kind == "cn_ymd":
            year = _cn_number(groups[0])
            month = _cn_number(groups[2])
            day = _cn_number(groups[4])
            if not year or not month or not day:
                return ""
            shifted = _shift_date(year, month, day, days)
            if not shifted:
                return ""
            return (f"{_cn_year(shifted.year)}{groups[1]}{_cn_month(shifted.month)}"
                    f"{groups[3]}{_cn_day(shifted.day)}{groups[5]}")
        if kind == "cn_ym":
            year = _cn_number(groups[0])
            month = _cn_number(groups[2])
            if not year or not month:
                return ""
            shifted = _shift_date(year, month, 1, days)
            if not shifted:
                return ""
            return f"{_cn_year(shifted.year)}{groups[1]}{_cn_month(shifted.month)}{groups[3]}"
        if kind == "cn_y":
            year = _cn_number(groups[0])
            if not year:
                return ""
            return f"{_cn_year(year - rng.randint(1, 3))}{groups[1]}"
        if kind == "cn_md":
            month = _cn_number(groups[0])
            day = _cn_number(groups[2])
            if not month or not day:
                return ""
            shifted = _shift_date(2026, month, day, days)
            if not shifted:
                return ""
            return f"{_cn_month(shifted.month)}{groups[1]}{_cn_day(shifted.day)}{groups[3]}"
    return ""


def _fake_number(text: str, seed: str) -> str:
    """只替换数字本身，保留货币符号、单位、千分位与小数位"""
    match = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    if not match:
        return ""
    core = match.group(0)
    try:
        value = float(core.replace(",", "").replace("，", ""))
    except ValueError:
        return ""
    rng = random.Random(seed)
    decimals = len(core.split(".", 1)[1]) if "." in core else 0
    thousands = "," in core or "，" in core
    new_value = value * (1 + rng.uniform(-0.35, 0.35))
    if thousands:
        body = f"{new_value:,.{decimals}f}" if decimals else f"{new_value:,.0f}"
    else:
        body = f"{new_value:.{decimals}f}" if decimals else f"{new_value:.0f}"
    if body == core:
        return ""
    return text[:match.start()] + body + text[match.end():]


def _fake_plate(seq: int) -> str:
    province = PLATE_PROVINCE_FAKE[seq % len(PLATE_PROVINCE_FAKE)]
    letter = PLATE_LETTER_FAKE[(seq // len(PLATE_PROVINCE_FAKE)) % len(PLATE_LETTER_FAKE)]
    return province + letter + f"{(seq * 2654435761) % 100000:05d}"


def _fake_bank_branch(seq: int) -> str:
    bank = BANK_FAKE[seq % len(BANK_FAKE)]
    city = CITY_FAKE[(seq // len(BANK_FAKE)) % len(CITY_FAKE)]
    branch = BRANCH_FAKE[(seq // (len(BANK_FAKE) * len(CITY_FAKE))) % len(BRANCH_FAKE)]
    return bank + city + branch


def _fake_gov_unit(text: str, seq: int) -> str:
    city = CITY_FAKE[seq % len(CITY_FAKE)]
    match = re.match(r"^(?:.{2,8}?(?:省|自治区|特别行政区))?.*?(?:市|区|县|旗)(.+)$", text)
    tail = match.group(1) if match else text
    return city + tail


def _fake_public_place(text: str, seq: int) -> str:
    roads = ROAD_FAKE
    counter = [seq]

    def repl(match):
        name = roads[counter[0] % len(roads)]
        counter[0] += 1
        return name

    result = re.sub(r"[^\s与和、，,]{1,8}(?:路|街|大道|巷)", repl, text)
    if result == text:
        return ""
    return result


def _fake_project(seq: int) -> str:
    base = PROJECT_FAKE[seq % len(PROJECT_FAKE)]
    round_no = seq // len(PROJECT_FAKE)
    return base if not round_no else f"{base}（{round_no + 1}期）"


def _fake_brand(text: str, seq: int, seed: str) -> str:
    if re.search(r"[A-Za-z0-9]", text):
        result = _permute_code(text, seed)
        if result != text:
            return result
    return BRAND_FAKE[seq % len(BRAND_FAKE)] + f"{seq:02d}"


def _fake_identity(text: str, seq: int, seed: str) -> str:
    if re.fullmatch(r"\d{1,3}", text):
        return str(18 + (seq * 13) % 43)
    result = _permute_code(text, seed)
    return result if result != text else ""


def _fake_contact(text: str, seq: int, seed: str) -> str:
    if re.fullmatch(r"\d{6}", text):
        return str(200000 + (seq * 7919) % 700000)
    if re.search(r"https?://|www\.|\.(?:com|cn|net|org)\b", text, re.I):
        scheme = ""
        if text.lower().startswith("https://"):
            scheme = "https://"
        elif text.lower().startswith("http://"):
            scheme = "http://"
        host = f"www.{DOMAIN_FAKE[seq % len(DOMAIN_FAKE)]}{seq % 100}.com"
        path = re.sub(r"^(?:https?://)?[^/\s]*", "", text)
        return scheme + host + path
    if text.startswith("@") or text.startswith("＠"):
        return f"@user{seq:04d}"
    result = _permute_code(text, seed)
    return result if result != text else ""



class GroupBuilder:
    """按金额语义分组，生成自洽的新值集，而不是反推原值。"""

    G1_ROLES = ("bid_price", "control_price", "ratio_off", "ratio_of_control")
    G2_ROLES = ("cost_item", "cost_ratio")
    INDEPENDENT_ROLES = ("contract_amount", "finance_fact")

    @staticmethod
    def anchor_key(anchor: dict | None) -> str:
        if not anchor:
            return ""
        return f"{anchor.get('table')}:{anchor.get('row')}:{anchor.get('col')}"

    @staticmethod
    def parse_number(text: str) -> float | None:
        if not text:
            return None
        normalized = (str(text).replace("，", ",").replace("￥", "")
                      .replace("¥", "").replace(" ", ""))
        match = re.search(r"-?\d[\d,]*(?:\.\d+)?", normalized)
        if not match:
            return None
        try:
            return float(match.group().replace(",", ""))
        except ValueError:
            return None

    @staticmethod
    def format_like(text: str, value: float) -> str:
        source = str(text).strip()
        percent = "%" in source or "％" in source
        decimals = len(source.split(".", 1)[1].split("%")[0].split("％")[0]) \
            if "." in source else 0
        thousands = "," in source or "，" in source
        unit = ""
        for suffix in ("亿元", "万元", "元"):
            if suffix in source:
                unit = suffix
                break
        if percent:
            body = f"{value:.{decimals}f}%"
        elif thousands:
            body = f"{value:,.{decimals}f}" if decimals else f"{value:,.0f}"
        else:
            body = f"{value:.{decimals}f}" if decimals else f"{value:.0f}"
        return body + unit

    @staticmethod
    def build(items: list[dict]) -> list[dict]:
        groups: list[dict] = []
        used: dict[str, str] = {}
        for item in items:
            role = item.get("role")
            anchor = item.get("anchor")
            if not role or not anchor:
                item["group_id"] = None
                item["policy"] = None
                continue
            table = anchor.get("table")
            row = anchor.get("row")
            col = anchor.get("col")
            if role in GroupBuilder.G1_ROLES:
                kind = "corroborating"
                group_id = f"grp_price_{table:02d}"
                policy = "recompute"
            elif role in GroupBuilder.G2_ROLES:
                kind = "derived"
                group_id = f"grp_cost_{table:02d}"
                policy = "recompute"
            elif role in GroupBuilder.INDEPENDENT_ROLES:
                kind = "independent"
                group_id = f"grp_fact_{table:02d}_{row:02d}_{col:02d}"
                policy = "keep_independent"
            else:
                item["group_id"] = None
                item["policy"] = None
                continue
            if group_id in used and used[group_id] != kind:
                item["group_id"] = None
                item["policy"] = "keep_independent"
                continue
            used[group_id] = kind
            item["group_id"] = group_id
            item["policy"] = policy
        for group_id, kind in used.items():
            members = [item for item in items if item.get("group_id") == group_id]
            if not members:
                continue
            groups.append({
                "group_id": group_id,
                "kind": kind,
                "members": [GroupBuilder.anchor_key(m.get("anchor")) for m in members],
                "formulae": [
                    "ratio_of_control = bid_price / control_price",
                    "ratio_off = 1 - ratio_of_control",
                ] if kind == "corroborating" else [
                    "cost_ratio = cost_item / sum(cost_items)",
                ],
                "anchor_value": None,
                "policy": members[0].get("policy"),
            })
        return groups

    @classmethod
    def compute_replacements(cls, items: list[dict], groups: list[dict]) -> dict:
        replacements: dict[str, str] = {}
        for group in groups:
            members = [item for item in items if item.get("group_id") == group["group_id"]]
            if group["kind"] == "corroborating":
                cls._recompute_corroborating(members, replacements)
                seed = next((value for value in replacements.values()
                             if value["role"] == "ratio_off"), None)
                if seed:
                    group["anchor_value"] = f"ratio_off={seed['replacement']}"
            elif group["kind"] == "derived":
                cls._recompute_derived(members, replacements)
        return replacements

    @classmethod
    def _recompute_corroborating(cls, members: list[dict], replacements: dict) -> None:
        by_role = {}
        for member in members:
            by_role.setdefault(member["role"], []).append(member)

        def first(role: str) -> dict | None:
            return by_role.get(role, [None])[0]

        control = first("control_price")
        bid = first("bid_price")
        ratio_off = first("ratio_off")
        ratio_control = first("ratio_of_control")
        control_value = cls.parse_number(control["original"]) if control else None
        bid_value = cls.parse_number(bid["original"]) if bid else None
        old_ratio = cls.parse_number(ratio_off["original"]) if ratio_off else None
        if old_ratio is None and ratio_control:
            roc = cls.parse_number(ratio_control["original"])
            old_ratio = 100 - roc if roc is not None else None
        if old_ratio is None:
            old_ratio = 7.0
        new_ratio = old_ratio + (1.5 if old_ratio <= 20 else 0.5)
        new_ratio = min(max(new_ratio, 0.5), 45.0)

        new_control_value = None
        if control:
            control["replacement"] = _permute_digits(
                control["original"], f"price-control:{control['role']}:{control['anchor']}")
            new_control_value = cls.parse_number(control["replacement"])
            replacements[cls.anchor_key(control["anchor"])] = {
                **control, "replacement": control["replacement"]}

        if control and bid and control_value and new_control_value:
            new_bid_value = new_control_value * (100 - new_ratio) / 100
            bid["replacement"] = cls.format_like(bid["original"], new_bid_value)
            replacements[cls.anchor_key(bid["anchor"])] = {**bid, "replacement": bid["replacement"]}
            if ratio_control:
                ratio_control["replacement"] = cls.format_like(
                    ratio_control["original"], new_bid_value / new_control_value * 100)
                replacements[cls.anchor_key(ratio_control["anchor"])] = {
                    **ratio_control, "replacement": ratio_control["replacement"]}
        elif bid:
            bid["replacement"] = _permute_digits(
                bid["original"], f"price-bid:{bid['role']}:{bid['anchor']}")
            new_bid_value = cls.parse_number(bid["replacement"])
            replacements[cls.anchor_key(bid["anchor"])] = {**bid, "replacement": bid["replacement"]}
            if control and ratio_control and new_bid_value and control_value:
                ratio_control["replacement"] = cls.format_like(
                    ratio_control["original"], new_bid_value / control_value * 100)
                replacements[cls.anchor_key(ratio_control["anchor"])] = {
                    **ratio_control, "replacement": ratio_control["replacement"]}

        if ratio_off:
            ratio_off["replacement"] = cls.format_like(ratio_off["original"], new_ratio)
            replacements[cls.anchor_key(ratio_off["anchor"])] = {
                **ratio_off, "replacement": ratio_off["replacement"]}
        for role in ("control_price", "bid_price", "ratio_off", "ratio_of_control"):
            for member in by_role.get(role, []):
                replacements[cls.anchor_key(member["anchor"])] = {
                    **member, "replacement": member.get("replacement")}
        group_anchor = next((r for r in replacements.values() if r["role"] == "ratio_off"), None)
        if group_anchor:
            group_anchor["anchor_value"] = f"ratio_off={group_anchor['replacement']}"

    @classmethod
    def _recompute_derived(cls, members: list[dict], replacements: dict) -> None:
        amounts = [item for item in members if item["role"] == "cost_item"]
        ratios = [item for item in members if item["role"] == "cost_ratio"]
        ratio_by_row = {}
        for ratio in ratios:
            value = cls.parse_number(ratio["original"])
            if value is not None:
                ratio_by_row[ratio["anchor"].get("row")] = value
        active_amounts = [
            item for item in amounts
            if (not ratio_by_row
                or (ratio_by_row.get(item["anchor"].get("row")) or 0) < 99.5)
            and not re.search(
                r"合计|小计|总计|1\+2\+3\+4",
                str(item["anchor"].get("row_label", "")),
            )
        ]
        if not active_amounts:
            return
        # 各行使用不同系数：若统一按同一比例缩放，重算后的构成占比与原值完全相同，
        # 替换值等于明文，比例列会静默漏遮。
        factors = (1.02, 1.03, 1.04)
        new_values = []
        for index, amount in enumerate(active_amounts):
            old_value = cls.parse_number(amount["original"]) or 0
            new_value = old_value * factors[index % len(factors)]
            new_values.append((amount, new_value))
        total = sum(value for _item, value in new_values)
        for amount, new_value in new_values:
            amount["replacement"] = cls.format_like(amount["original"], new_value)
            replacements[cls.anchor_key(amount["anchor"])] = {
                **amount, "replacement": amount["replacement"]}
            ratio = ratio_by_row.get(amount["anchor"].get("row"))
            ratio_item = next((item for item in ratios
                               if item["anchor"].get("row") == amount["anchor"].get("row")), None)
            if ratio_item:
                percent = new_value / total * 100 if total else 0
                formatted = cls.format_like(ratio_item["original"], percent)
                if formatted == ratio_item["original"]:
                    # 替换值等于明文等于漏遮，微调后再格式化
                    formatted = cls.format_like(ratio_item["original"], percent + 0.1)
                ratio_item["replacement"] = formatted
                replacements[cls.anchor_key(ratio_item["anchor"])] = {
                    **ratio_item, "replacement": ratio_item["replacement"]}
        for ratio in ratios:
            replacements.setdefault(cls.anchor_key(ratio["anchor"]), {
                **ratio, "replacement": ratio.get("replacement")})


class ReplacementFactory:
    def __init__(self, mode: str, strategies: dict[str, str], source_text: str,
                 strength: str = "balanced", external_release: bool = False):
        self.mode = mode if mode in MODE_CN else "placeholder"
        self.strategies = strategies or {}
        self.source_text = source_text
        self.strength = strength if strength in {"strict", "balanced", "readable"} else "balanced"
        self.external_release = bool(external_release)
        self.mapping: dict[tuple[str, str], str] = {}
        self.items: list[dict] = []
        self._item_index: dict[tuple[str, str, str], dict] = {}
        self.counters: dict[str, int] = defaultdict(int)
        self.used: set[str] = set()
        self.group_plan: dict | None = None

    def apply_group_plan(self, plan: dict) -> None:
        self.group_plan = plan or None
        for (category, original), replacement in (plan or {}).get("sync_values", {}).items():
            self.mapping[(category, original)] = replacement
            if category in {"RATIO_DERIVED", "RATIO_COST", "FINANCE_METRIC", "REG_CAPITAL", "AMOUNT_DEPOSIT"}:
                self.mapping.setdefault(("AMOUNT", original), replacement)
            self.used.add(replacement)

    def _strategy(self, cat: str) -> str:
        strat = self.strategies.get(cat)
        strict_mode = self.external_release or self.strength == "strict"
        # 邮编/网址/社交属锁定口径：无论档位如何一律遮盖
        if cat == "CONTACT":
            return "star"
        # 低敏类别按口径走档位，不再靠用户手动配置
        if CATEGORY_POLICIES.get(cat) == "low_sensitivity":
            if cat == "DATE":
                return "none"
            if cat == "PUBLIC_PLACE":
                # 只有落到门牌号/幢/室的才归 ADDRESS；路口、路段等保留明文
                return "none"
            if cat == "BANK_BRANCH":
                if strat in {"star", "fake", "mask", "delete"}:
                    return strat
                return "star" if strict_mode else "none"
        if strat is None:
            # 未显式配置的类别：严格档/外发模式一律按星号兜底，
            # 避免低敏类别（开户行/网点等）落回可还原的占位符
            return "star" if strict_mode else "fake"
        if strat == "none" and strict_mode:
            # 外发模式兜底：用户显式选择"不需脱敏"的类别改按星号整段遮蔽，避免外发漏脱
            return "star"
        return strat

    @staticmethod
    def candidate_only(hit) -> bool:
        """中/低置信模型候选只进人工复核清单，不自动落掩码。

        仅约束"模型泛词易误报"的实体类；身份证/手机/信用代码等结构化标识
        仍按规则置信度照常回填，避免把真正的敏感信息降级成候选。
        """
        if hit is None:
            return False
        cat = hit.get("category") if isinstance(hit, dict) else getattr(hit, "category", "")
        if cat not in {"COMPANY", "GOV_UNIT", "BRAND", "PROJECTNAME"}:
            return False
        source = hit.get("source", "") if isinstance(hit, dict) else getattr(hit, "source", "")
        confidence = hit.get("confidence", "") if isinstance(hit, dict) else getattr(hit, "confidence", "")
        if not (source == "智能" and confidence != "high"):
            return False
        text = hit.get("text", "") if isinstance(hit, dict) else getattr(hit, "text", "")
        # 带法定主体/机关事业单位后缀的是可核验的真实单位，不能因"模型置信度中等"降级成候选。
        # 约束：后缀前至少 4 字；"中心"类必须带行政区划前缀，避免"服务中心"这类泛称被误遮。
        if cat in {"COMPANY", "GOV_UNIT"}:
            suffix = next((item for item in (
                "有限公司", "有限责任公司", "股份有限公司", "集团有限公司",
                "事务所", "研究院", "研究所", "设计院",
                "局", "委员会", "管委会", "厅", "署", "办公室", "中心",
                "学校", "学院", "大学", "医院", "协会", "学会", "基金会",
            ) if text.endswith(item)), "")
            if suffix:
                prefix = text[:-len(suffix)]
                if len(prefix) >= 4 and (
                    suffix != "中心" or re.search(r"(省|市|区|县|镇|街道)", prefix)
                ):
                    return False
        return True

    @staticmethod
    def review_mask(hit) -> bool:
        """中置信机构「先遮后核」：返回 True 时按等长遮罩并挂待复核标记。"""
        if not ReplacementFactory.candidate_only(hit):
            return False
        cat = hit.get("category") if isinstance(hit, dict) else getattr(hit, "category", "")
        return cat in {"COMPANY", "GOV_UNIT"}

    def _placeholder(self, cat: str) -> str:
        return f"【{CAT_CN[cat]}{tag_letter(self.counters[cat])}】"

    def _realistic(self, cat: str, text: str, attempt: int) -> str:
        n = self.counters[cat] + 1 + attempt
        seed = f"{cat}:{text}:{n}"
        if cat == "COMPANY":
            return _fake_company(n)
        if cat == "PERSON":
            return _fake_person(text, n)
        if cat == "PHONE":
            if text.startswith(("400", "800")):
                return text[:3] + "-000-" + f"{n % 10000:04d}"
            if text.startswith("0") or "-" in text or "－" in text:
                return "010-0000" + f"{n % 10000:04d}"
            return "1990000" + f"{n % 10000:04d}"
        if cat == "IDCARD":
            return _fake_idcard(n)
        if cat == "BANK":
            return _fake_bank(n)
        if cat == "EMAIL":
            return f"user{n % 10000:04d}@example.com"
        if cat == "ADDRESS":
            return ADDRESS_FAKE[(n - 1) % len(ADDRESS_FAKE)].format(a=n)
        if cat == "CREDITCODE":
            return _fake_uscc(n)
        if cat == "DATE":
            fake = _fake_date(text, seed)
            return fake or _permute_code(text, seed)
        if cat in {"AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST",
                   "FINANCE_METRIC", "REG_CAPITAL", "AMOUNT_DEPOSIT"}:
            fake = _fake_number(text, seed)
            if fake:
                return fake
            if any(c in text for c in "零壹贰叁肆伍陆柒捌玖"):
                return "".join(CN_DIGIT_MAP.get(c, c) for c in text)
            return _permute_digits(text, seed)
        if cat == "VEHICLE":
            return _fake_plate(n)
        if cat == "BANK_BRANCH":
            return _fake_bank_branch(n)
        if cat == "GOV_UNIT":
            return _fake_gov_unit(text, n)
        if cat == "PUBLIC_PLACE":
            return _fake_public_place(text, n)
        if cat == "PROJECTNAME":
            return _fake_project(n)
        if cat == "BRAND":
            return _fake_brand(text, n, seed)
        if cat == "IDENTITY":
            return _fake_identity(text, n, seed)
        if cat == "CONTACT":
            return _fake_contact(text, n, seed)
        if cat in {"CODE", "DOCNO", "CERT", "ORGCODE"}:
            # 项目代号、案号、证照编号等：保留年份，替换其余字母与数字
            return _permute_code(text, seed, keep_years=True)
        # 材料规格、证券票据等：保持原格式替换字母与数字
        return _permute_code(text, seed)

    def get(self, cat: str, text: str, confidence: str = "high",
            hit: Hit | dict | None = None) -> str:
        strat = self._strategy(cat)
        review_mask = False
        if self.candidate_only(hit):
            # 中置信主体先遮后核：机构类做等长遮罩并挂待复核标记，
            # 人工复核确认后再回滚；不再直接放行明文。
            if cat in {"COMPANY", "GOV_UNIT"}:
                strat = "mask"
                review_mask = True
            else:
                strat = "none"
        role = getattr(hit, "role", None) if hit is not None else None
        anchor = getattr(hit, "anchor", None) if hit is not None else None
        policy = getattr(hit, "policy", None) if hit is not None else None
        if isinstance(hit, dict):
            role = hit.get("role")
            anchor = hit.get("anchor")
            policy = hit.get("policy")
        anchor_key = GroupBuilder.anchor_key(anchor) if anchor else ""
        # 品牌/项目名无字段锚点时只作候选入清单、不硬圈；
        # 但规则/词库层以字段名（项目名称/批次名称/项目全称）硬检出的高置信命中，
        # 以及表格「项目名称/业绩」列抽出的整串项目名，锚点已在检测阶段落地，
        # 必须照常回填掩码，否则会静默漏遮。
        if cat in {"BRAND", "PROJECTNAME"} and not anchor:
            source = (hit.get("source") if isinstance(hit, dict)
                      else getattr(hit, "source", "")) or ""
            anchored = (source in {"规则", "词库"} and confidence == "high") or source == "表格"
            if not anchored:
                strat = "none"
        planned = None
        if self.group_plan and anchor_key:
            planned = self.group_plan.get("anchors", {}).get(anchor_key)
        group_id = planned.get("group_id") if planned else None
        item_policy = planned.get("policy") if planned else policy
        key = (cat, text, strat)
        item = self._item_index.get(key)
        if item is None:
            if strat == "star":
                repl = star_mask(text, cat, self.strength)
                self.counters[cat] = self.counters.get(cat, 0) + 1
            elif strat == "none":
                repl = text
                self.counters[cat] = self.counters.get(cat, 0) + 1
            elif strat == "mask":
                # 遮罩块与原文等长，便于脱敏前后逐行对账（不再截断到 24 字）
                repl = "█" * max(1, len(text))
                self.counters[cat] = self.counters.get(cat, 0) + 1
            elif strat == "delete":
                # 严格删除：不保留占位文本，也不进入还原映射
                self.counters[cat] = self.counters.get(cat, 0) + 1
                repl = ""
            else:
                repl = self._make_fake(cat, text)
            item = {
                "category": cat,
                "category_cn": CAT_CN.get(cat, cat),
                "original": text,
                "replacement": repl,
                "strategy": strat,
                "strategy_cn": STRATEGY_CN.get(strat, strat),
                "reversible": strat == "fake",
                "confidence": confidence,
                "role": role,
                "group_id": group_id,
                "anchor": dict(anchor) if anchor else None,
                "policy": item_policy,
                "review": review_mask,
                "review_status": "pending" if review_mask else "",
                "count": 0,
            }
            if not item["group_id"]:
                digest = hashlib.md5(f"{cat}:{text}".encode()).hexdigest()[:8]
                item["group_id"] = f"{cat}-{digest}"
            self.items.append(item)
            self._item_index[key] = item
        item["count"] += 1
        if planned and item["reversible"] and planned.get("replacement"):
            item["replacement"] = planned["replacement"]
            self.mapping[(cat, text)] = planned["replacement"]
            self.used.add(planned["replacement"])
        if strat in {"fake", "mask", "star"} and item["replacement"] == text:
            # 兜底：替换值不得与明文相同，否则等同于漏遮
            item["replacement"] = (self._placeholder(cat) if self.mode == "placeholder"
                                   else star_mask(text, cat, self.strength))
        return item["replacement"]

    def _make_fake(self, cat: str, text: str) -> str:
        key = (cat, text)
        if key in self.mapping:
            return self.mapping[key]
        for attempt in range(0, 200):
            repl = self._placeholder(cat) if self.mode == "placeholder" else self._realistic(cat, text, attempt)
            if not repl:
                continue
            if repl in self.source_text or repl in self.used:
                continue
            self.mapping[key] = repl
            self.used.add(repl)
            self.counters[cat] += 1
            return repl
        # 极端兜底：加序号
        repl = f"【{CAT_CN.get(cat, '敏感')}{len(self.used)}】"
        self.mapping[key] = repl
        self.used.add(repl)
        self.counters[cat] += 1
        return repl


# =====================================================================
# 七、分析（供 Web 预览/复核）
# =====================================================================
@dataclass
class Analysis:
    findings: list[dict] = field(default_factory=list)
    occurrences: int = 0
    stats: dict = field(default_factory=dict)


def _context(text: str, start: int, end: int, width: int = 28) -> str:
    left = max(0, start - width)
    right = min(len(text), end + width)
    snippet = text[left:start] + "⟦" + text[start:end] + "⟧" + text[end:right]
    return re.sub(r"\s+", " ", snippet).strip()


FULL_CONTEXT_LIMIT = 800


def _full_context(text: str, start: int, end: int, limit: int = FULL_CONTEXT_LIMIT) -> str:
    """返回命中处的完整原文（段落级）；超长时保留命中附近的窗口并加省略号。"""
    text = text or ""
    if len(text) <= limit:
        return re.sub(r"\s+", " ", text).strip()
    half = max(0, (limit - max(0, end - start)) // 2)
    begin = max(0, start - half)
    finish = min(len(text), end + half)
    prefix = "……" if begin > 0 else ""
    suffix = "……" if finish < len(text) else ""
    return prefix + re.sub(r"\s+", " ", text[begin:finish]).strip() + suffix


_TABLE_LABEL_ENDS = (
    "名称", "编号", "代码", "账号", "帐号", "账户", "标识", "类型", "方式",
    "地址", "电话", "手机", "邮箱", "日期", "金额", "额度", "期限", "单位",
    "职务", "岗位", "比例", "费率", "规格", "学校", "院校", "学历", "学位",
    "职称", "年限", "经历", "机构", "情况", "简介", "要点", "专业", "性别",
    "年龄", "民族", "籍贯", "住址", "面貌", "备注", "说明", "内容", "序号", "部门",
)
# 简历/人员表里高频出现的字段名：它们只是表头标签，不是值。
_TABLE_LABEL_WORDS = {
    "姓名", "性别", "年龄", "职称", "学历", "学位", "专业", "职务", "岗位",
    "工作年限", "主要经历", "毕业学校", "毕业院校", "现所在机构", "政治面貌",
    "婚姻状况", "联系电话", "电子邮箱", "身份证号", "单位简介", "机构情况",
    "评价要点", "序号", "备注", "合计", "小计",
}


def _looks_like_field_label(text: str) -> bool:
    """判断单元格文字是不是字段名/表头，而不是值。"""
    text = (text or "").strip()
    if not 2 <= len(text) <= 12:
        return False
    return text in _TABLE_LABEL_WORDS or text.endswith(_TABLE_LABEL_ENDS)


def _table_contexts(doc) -> dict[str, str]:
    """为表格段落生成行/列标题上下文，避免独立单元格金额无法判断含义。"""
    contexts: dict[str, str] = {}
    for tbl_element in doc.element.body.iter(qn("w:tbl")):
        table = Table(tbl_element, doc)
        rows = table.rows
        if not rows:
            continue
        headers = [paragraph_text(cell.paragraphs[0]).strip() if cell.paragraphs else cell.text.strip()
                   for cell in rows[0].cells]
        for row_index, row in enumerate(rows):
            if row_index == 0:
                continue
            cell_texts = [paragraph_text(cell.paragraphs[0]).strip() if cell.paragraphs else cell.text.strip()
                          for cell in row.cells]
            row_label = next((text for text in cell_texts if text), "")
            for column_index, cell in enumerate(row.cells):
                # 单元格本身就是字段名（「职称」「毕业学校」「工作年限」）时不能再拼锚点：
                # 拼出来是「姓名：职称」，会把人造词当人名/公司识别出来。
                if _looks_like_field_label(cell_texts[column_index]):
                    continue
                parts: list[str] = []
                if row_label and row_label not in {cell_texts[column_index], "合计", "小计"}:
                    parts.append(row_label)
                if column_index < len(headers) and headers[column_index] and headers[column_index] != cell_texts[column_index]:
                    parts.append(headers[column_index])
                # 「字段名 | 值」两列式表格（如 1|项目名称|临江…）里，字段名在同行的左邻单元格，
                # 既不是表头也不是首列 row_label。这里把左邻的字段名标签补进上下文，
                # 否则项目名称/信用代码等只有「内容」表头、拿不到判型锚点。
                prev_label = _row_field_label(cell_texts, column_index)
                if prev_label and prev_label not in parts:
                    parts.append(prev_label)
                if not parts:
                    continue
                prefix = "表格｜" + "｜".join(parts) + "："
                for para in cell.paragraphs:
                    contexts[_paragraph_location_key(para)] = prefix
    return contexts


def _row_field_label(cell_texts: list[str], column_index: int) -> str:
    """取同行左邻单元格里的字段名（项目名称/统一社会信用代码…），非标签返回空串。"""
    if column_index <= 0 or column_index - 1 >= len(cell_texts):
        return ""
    text = (cell_texts[column_index - 1] or "").strip()
    return text if _looks_like_field_label(text) else ""


def _table_semantics(doc) -> tuple[dict[str, str], dict[str, list[tuple[int, int, str]]], dict[str, dict]]:
    """按表格列语义分类金额，并从业绩列提取项目名称。"""
    amount_modes: dict[str, str] = {}
    project_spans: dict[str, list[tuple[int, int, str]]] = {}
    role_anchors: dict[str, dict] = {}
    for table_index, tbl_element in enumerate(doc.element.body.iter(qn("w:tbl"))):
        table = Table(tbl_element, doc)
        rows = table.rows
        if not rows:
            continue
        headers = [paragraph_text(cell.paragraphs[0]).strip() if cell.paragraphs else cell.text.strip()
                   for cell in rows[0].cells]
        ratio_columns = {
            index for index, header in enumerate(headers)
            if re.search(r"占比|比例", header)
            and not re.search(r"资产负债率|研发投入占比", header)
        }
        project_columns = [
            index for index, header in enumerate(headers)
            if any(keyword in header for keyword in (
                "业绩", "项目名称", "服务项目", "同类项目",
                "预算分项", "采购内容", "标的名称", "服务内容"))
        ]
        for row_index, row in enumerate(rows):
            if row_index == 0:
                continue
            cell_texts = [paragraph_text(cell.paragraphs[0]).strip() if cell.paragraphs else cell.text.strip()
                          for cell in row.cells]
            row_label = next((text for text in cell_texts if text), "")
            table_text = "｜".join(headers + [row_label])
            row_text = "｜".join(cell_texts)
            # 比率行（下浮率/偏离/偏差率/占比…）即使本行标签不含"报价"等金额词，
            # 只要整表处于价格语境，也按金额表处理；否则「价格评审基准偏离上限」这类
            # 行的百分比拿不到判型入口（mode=default 时百分比循环不执行）。
            ratio_row = bool(re.search(
                r"下浮率|占控制价|报价占|占比|比例|偏离|偏差率|浮动率", row_label))
            price_context = bool(re.search(r"报价|限价|控制价|价格|评审|测算", table_text))
            if (AMOUNT_FINANCE_PAT.search(table_text) and not AMOUNT_NONFINANCE_PAT.search(table_text)) or (
                    ratio_row and price_context and not AMOUNT_NONFINANCE_PAT.search(table_text)):
                mode = "include"
            elif AMOUNT_NONFINANCE_PAT.search(table_text):
                mode = "exclude"
            else:
                mode = "default"
            for column_index, cell in enumerate(row.cells):
                if 0 <= column_index < len(headers):
                    header = headers[column_index]
                    if re.search(r"合同(?:额|金额)", header):
                        mode = "contract"
                    elif AMOUNT_NONFINANCE_PAT.search(header):
                        mode = "exclude"
                    elif AMOUNT_FINANCE_PAT.search(header):
                        mode = "include"
                for para in cell.paragraphs:
                    amount_modes[_paragraph_location_key(para)] = mode
                    role = None
                    if mode == "contract":
                        role = "contract_amount"
                    elif mode == "include":
                        row_semantics = column_index > 0 and (
                            re.search(r"下浮率|占控制价|报价占|资产负债率|研发投入占比|占比|比例|偏离|偏差率|浮动率",
                                      row_label)
                        )
                        if row_semantics and re.search(r"下浮率|偏离|偏差率|浮动率", row_label):
                            role = "ratio_off"
                        elif row_semantics and re.search(r"占控制价|报价占", row_label):
                            role = "ratio_of_control"
                        elif row_semantics and re.search(r"资产负债率|研发投入占比", row_label):
                            role = "finance_fact"
                        elif row_semantics and re.search(r"占比|比例", row_label) and not re.search(
                                r"合计|小计|总计|总报价", row_label):
                            role = "cost_ratio"
                        subtotal_row = bool(re.search(
                            r"合计|小计|总计|总报价|税前造价小计|1\+2\+3\+4|5\+6",
                            row_text))
                        if re.search(r"保证金", header) or re.search(r"保证金", row_label):
                            role = "deposit_amount"
                        elif re.search(r"占比|比例", header) and not re.search(
                                r"资产负债率|研发投入占比", header):
                            # 合计行的占比列同样是构成占比，不能被金额语义抢走
                            role = "cost_ratio"
                        elif subtotal_row and re.search(r"报价|金额|费用|合计", row_text):
                            role = "bid_price"
                        if subtotal_row and role not in {"deposit_amount", "bid_price", "cost_ratio"}:
                            role = "finance_fact"
                        elif not role and re.search(r"下浮率", header):
                            role = "ratio_off"
                        elif not role and re.search(r"占控制价|报价占", header):
                            role = "ratio_of_control"
                        elif not role and re.search(r"资产负债率|研发投入占比", header):
                            role = "finance_fact"
                        elif not role and re.search(r"占比|比例", header):
                            role = "cost_ratio"
                        elif not role and re.search(r"控制价|限价", header):
                            role = "control_price"
                        elif not role and re.search(r"投标报价|报价|中标价|成交价", header):
                            role = "bid_price"
                        elif not role and re.search(r"注册资本", header):
                            role = "reg_capital"
                        elif not role and ratio_columns and re.search(
                                r"金额|费用|合计|单价|总价|成本|注册资本|营业收入|净利润|服务费|含税",
                                header):
                            role = "cost_item"
                        elif not role:
                            # 表头已明确是金额列（金额/费用/合同额…）时，科目名/表头优先，
                            # 不再把普通金额默认塞进财务指标桶，避免金额在 AMOUNT/FINANCE_METRIC 间摇摆。
                            # 仅对本格含数字的单元格生效，纯文字标签不挂金额角色。
                            if re.search(r"\d", paragraph_text(para)):
                                role = "bid_price"
                    if role:
                        role_anchors[_paragraph_location_key(para)] = {
                            "role": role,
                            "anchor": {
                                "table": table_index,
                                "row": row_index,
                                "col": column_index,
                                "header": header,
                                "row_label": row_text,
                            },
                            "original": paragraph_text(para),
                            "policy": "keep_independent" if role in {
                                "contract_amount", "finance_fact"} else "recompute",
                        }
                for column_index in project_columns:
                    if column_index >= len(row.cells):
                        continue
                    value = cell_texts[column_index] if column_index < len(cell_texts) else ""
                    if not 4 <= len(value) <= 60 or value in PROJECT_GENERIC:
                        continue
                    # 采购内容/标的口径常是通用品类罗列（顿号分隔），不是项目全称，不整格圈名
                    if any(sep in value for sep in ("、", "，", "；", ";", "|")):
                        continue
                    if any(keyword in value for keyword in ("【材料粘贴处】", "复印件", "示例")):
                        continue
                    for para in row.cells[column_index].paragraphs:
                        text = paragraph_text(para)
                        start = text.find(value)
                        if start < 0:
                            continue
                        key = _paragraph_location_key(para)
                        span = (start, start + len(value), value)
                        spans = project_spans.setdefault(key, [])
                        if span not in spans:
                            spans.append(span)
    return amount_modes, project_spans, role_anchors


ROLE_CATEGORY = {
    "ratio_off": "RATIO_DERIVED",
    "ratio_of_control": "RATIO_DERIVED",
    "cost_ratio": "RATIO_COST",
    "finance_fact": "FINANCE_METRIC",
    "reg_capital": "REG_CAPITAL",
    "deposit_amount": "AMOUNT_DEPOSIT",
    "contract_amount": "CONTRACT",
    "bid_price": "AMOUNT",
    "control_price": "AMOUNT",
    "cost_item": "AMOUNT",
}


def _role_category(role: str | None) -> str:
    return ROLE_CATEGORY.get(role or "", "AMOUNT")


def _table_group_plan(role_anchors: dict[str, dict]) -> dict:
    """把表格语义命中汇总成替换计划；识别结果只按锚点消费该计划。"""
    items = [
        {"role": spec["role"], "anchor": dict(spec["anchor"]),
         "original": spec["original"], "category": _role_category(spec["role"])}
        for spec in role_anchors.values()
    ]
    groups = GroupBuilder.build(items)
    replacement_map = GroupBuilder.compute_replacements(items, groups)
    anchors = {key: value for key, value in replacement_map.items()}
    sync_values = {
        (value["category"], value["original"]): value["replacement"]
        for value in replacement_map.values()
        if value.get("replacement") and value["replacement"] != value["original"]
    }
    return {"groups": groups, "anchors": anchors, "sync_values": sync_values}


def _apply_table_semantics(
    hits: list[Hit],
    text: str,
    amount_mode: str | None = None,
    project_spans: list[tuple[int, int, str]] | None = None,
    role_anchor: dict | None = None,
) -> list[Hit]:
    hits = list(hits)
    if amount_mode == "exclude":
        hits = [hit for hit in hits if hit.category not in {"AMOUNT", "CONTRACT"}]
    elif amount_mode == "contract":
        hits = [
            Hit(hit.start, hit.end, "CONTRACT", hit.text, hit.source, hit.confidence)
            if hit.category == "AMOUNT" else hit
            for hit in hits
        ]
    if role_anchor:
        hits = [
            Hit(hit.start, hit.end, hit.category, hit.text, hit.source, hit.confidence,
                hit.occurrence_key, role_anchor["role"],
                dict(role_anchor["anchor"]), role_anchor["policy"])
            if hit.category in {"AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST",
                                "FINANCE_METRIC", "REG_CAPITAL"} else hit
            for hit in hits
        ]
    hits = [
        Hit(hit.start, hit.end, _role_category(hit.role), hit.text, hit.source,
            hit.confidence, hit.occurrence_key, hit.role, hit.anchor, hit.policy)
        if hit.role else hit
        for hit in hits
    ]

    for start, end, value in project_spans or []:
        if start < 0 or end > len(text) or text[start:end] != value:
            continue
        hits = [hit for hit in hits if not (hit.start < end and hit.end > start)]
        hits.append(Hit(start, end, "PROJECTNAME", value, "表格", "medium"))

    if amount_mode == "include":
        covered = [(hit.start, hit.end) for hit in hits]
        role = role_anchor.get("role") if role_anchor else None
        anchor = dict(role_anchor.get("anchor")) if role_anchor else None
        policy = role_anchor.get("policy") if role_anchor else None
        for match in PERCENT_AMOUNT_RE.finditer(text):
            if any(match.start() < e and match.end() > s for s, e in covered):
                continue
            if not (_business_ratio(text, match.start(), match.end())
                    or role in {"ratio_off", "ratio_of_control", "cost_ratio", "finance_fact"}):
                continue
            if role and role not in {"ratio_off", "ratio_of_control", "cost_ratio", "finance_fact"}:
                header = anchor.get("header", "") if anchor else ""
                if re.search(r"占比|比例", header):
                    role = "cost_ratio"
            hits.append(Hit(match.start(), match.end(), _role_category(role),
                            match.group(), "表格", "medium",
                            "", role, anchor, policy))
    return sorted(hits, key=lambda hit: hit.start)


def _context_with_prefix(text: str, start: int, end: int, prefix: str = "", width: int = 28) -> str:
    base = _context(text, start, end, width)
    return (prefix + base).strip() if prefix else base


def _aggregate(records: list[tuple[str, list[Hit], str]]) -> Analysis:
    bucket: dict[str, dict] = {}
    total = 0
    for text, hits, context_prefix in records:
        for hit in hits:
            total += 1
            key = hit.key
            item = bucket.get(key)
            if item is None:
                item = {
                    "key": key,
                    "category": hit.category,
                    "category_cn": CAT_CN.get(hit.category, hit.category),
                    "text": hit.text,
                    "count": 0,
                    "contexts": [],
                    "occurrences": [],
                    "sources": [],
                    "confidences": [],
                    "routes": [],
                }
                bucket[key] = item
            item["count"] += 1
            if hit.source not in item["sources"]:
                item["sources"].append(hit.source)
            if hit.confidence not in item["confidences"]:
                item["confidences"].append(hit.confidence)
            if getattr(hit, "route", "") and hit.route not in item["routes"]:
                item["routes"].append(hit.route)
            occurrence_id = getattr(hit, "occurrence_key", "")
            if occurrence_id:
                occurrence = {
                    "id": occurrence_id,
                    "context": _context_with_prefix(text, hit.start, hit.end, context_prefix),
                    "context_left_truncated": hit.start > 28,
                    "context_right_truncated": hit.end + 28 < len(text),
                    # 完整原文：供复核列表悬停查看，避免只显示 28 字窗口
                    "full_context": ((context_prefix + _full_context(text, hit.start, hit.end)).strip()
                                     if context_prefix else _full_context(text, hit.start, hit.end)),
                }
                item["occurrences"].append(occurrence)
            if len(item["contexts"]) < 3:
                ctx = _context_with_prefix(text, hit.start, hit.end, context_prefix)
                if ctx and ctx not in item["contexts"]:
                    item["contexts"].append(ctx)
    findings = list(bucket.values())
    findings.sort(key=lambda f: (CAT_ORDER.index(f["category"]) if f["category"] in CAT_ORDER else 99,
                                 -f["count"], f["text"]))
    for f in findings:
        f["source"] = "+".join(f.pop("sources")) or "规则"
        f["confidence"] = "high" if "high" in f.pop("confidences") else "medium"
        f["route"] = "+".join(f.pop("routes"))
    return Analysis(findings=findings, occurrences=total)


def _standalone_project_hit(text: str) -> Optional[Hit]:
    """整段即项目/批次全称时按规则高置信命中（文档标题等无字段锚点场景）。"""
    value = text.strip()
    if len(value) < 8 or value in PROJECT_GENERIC:
        return None
    if not STANDALONE_PROJECT_RE.fullmatch(value):
        return None
    if not any(word in value for word in STANDALONE_PROJECT_WORDS):
        return None
    start = text.find(value)
    return Hit(start, start + len(value), "PROJECTNAME", value, "规则", "high")


def _apply_bare_amount_rule(hits: list[Hit], text: str, context: str) -> list[Hit]:
    """表头带货币单位（（元）/（万元）…）的列，裸数字单元格按 AMOUNT 回填。"""
    if not context or not AMOUNT_HEADER_UNIT_PAT.search(context):
        return hits
    value = text.strip()
    if not value or not BARE_NUMBER_RE.fullmatch(value):
        return hits
    start = text.find(value)
    end = start + len(value)
    if any(hit.start < end and hit.end > start for hit in hits):
        return hits
    return hits + [Hit(start, end, "AMOUNT", value, "表格", "high")]


def _collect_docx(doc, vocab, whitelist, use_smart) -> tuple[list[tuple[Paragraph, str, list[Hit]]], Analysis]:
    records: list[tuple[Paragraph, str, list[Hit]]] = []
    agg: list[tuple[str, list[Hit], str]] = []
    stopword_texts = [paragraph_text(para) for para in iter_paragraphs(doc)]
    domain_stopwords = _domain_stopwords(stopword_texts)
    person_table_spans = _table_person_candidates(doc)
    table_contexts = _table_contexts(doc)
    amount_modes, table_project_spans, role_anchors = _table_semantics(doc)
    for record_index, para in enumerate(iter_paragraphs(doc)):
        text = paragraph_text(para)
        if not text.strip():
            records.append((para, text, []))
            continue
        hits = _merge_person_table_hits(
            detect_with_context(
                text, table_contexts.get(_paragraph_location_key(para), ""),
                vocab=vocab, whitelist=whitelist, use_smart=use_smart,
                domain_stopwords=domain_stopwords),
            text,
            person_table_spans.get(_paragraph_location_key(para)),
        )
        standalone_project = _standalone_project_hit(text)
        if standalone_project and not any(
            hit.category == "PROJECTNAME"
            and hit.start <= standalone_project.start and hit.end >= standalone_project.end
            for hit in hits
        ):
            hits = [hit for hit in hits
                    if not (hit.start < standalone_project.end and hit.end > standalone_project.start)]
            hits.append(standalone_project)
        paragraph_key = _paragraph_location_key(para)
        hits = _apply_table_semantics(
            hits,
            text,
            amount_modes.get(paragraph_key),
            table_project_spans.get(paragraph_key),
            role_anchors.get(paragraph_key),
        )
        hits = _apply_bare_amount_rule(hits, text, table_contexts.get(paragraph_key, ""))
        hits = _assign_occurrence_keys(
            hits,
            text,
            record_index,
        )
        records.append((para, text, hits))
        agg.append((text, hits, paragraph_key))
    return records, _aggregate([(text, hits, table_contexts.get(key, ""))
                                for text, hits, key in agg])


def _collect_text(text: str, vocab, whitelist, use_smart):
    lines = text.splitlines(keepends=True)
    domain_stopwords = _domain_stopwords([line.rstrip("\r\n") for line in lines])
    records = []
    agg = []
    for record_index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        hits = _assign_occurrence_keys(
            detect(body, vocab, whitelist, use_smart=use_smart,
                   domain_stopwords=domain_stopwords) if body.strip() else [],
            body,
            record_index,
        )
        records.append((body, hits))
        agg.append((body, hits, ""))
    return records, _aggregate(agg)


def analyze_document(
    src: Path,
    *,
    vocab: list[tuple[str, str]] | None = None,
    whitelist: list[str] | None = None,
    custom_words: str = "",
    use_smart: bool = True,
) -> Analysis:
    extra_vocab, extra_wl = parse_word_spec(custom_words)
    vocab_all = list(extra_vocab) + list(vocab or [])
    whitelist_all = list(whitelist or []) + extra_wl
    suffix = src.suffix.lower()
    if suffix == ".docx":
        doc = Document(str(src))
        _, analysis = _collect_docx(doc, vocab_all, whitelist_all, use_smart and smart_available())
        analysis.stats = {
            "文件类型": "Word (.docx)",
            "段落数": sum(1 for _ in iter_paragraphs(doc)),
            "表格数": len(doc.tables),
            "节数": len(doc.sections),
        }
        return analysis
    if suffix in {".txt", ".md", ".markdown"}:
        text = src.read_text(encoding="utf-8", errors="replace")
        _, analysis = _collect_text(text, vocab_all, whitelist_all, use_smart and smart_available())
        analysis.stats = {"文件类型": "文本", "行数": len(text.splitlines())}
        return analysis
    raise ValueError("暂不支持该文件格式，请上传 .docx / .txt / .md")


# =====================================================================
# 七点五、脱敏前后对比预览（不落盘）
# =====================================================================
def _preview_segments(
    text: str,
    hits: list[Hit],
    replacements: list[str],
    style_segments: Optional[list[dict]] = None,
    strategy_of: Optional[Callable[[str], str]] = None,
):
    """把一段文字拆成左右两栏片段，changed=True 的片段为命中项"""
    orig_parts: list[dict] = []
    red_parts: list[dict] = []
    cursor = 0
    if not style_segments:
        style_segments = [{"text": text, "style": {}}]
    spans: list[tuple[int, int, dict]] = []
    position = 0
    for segment in style_segments:
        segment_text = str(segment.get("text", ""))
        spans.append((position, position + len(segment_text), segment.get("style") or {}))
        position += len(segment_text)
    if position < len(text):
        spans.append((position, len(text), {}))

    def style_at(offset: int) -> dict:
        for start, end, style in spans:
            if start <= offset < end:
                return dict(style)
        return {}

    def parts_in_range(start: int, end: int) -> list[dict]:
        parts: list[dict] = []
        for seg_start, seg_end, style in spans:
            overlap_start = max(start, seg_start)
            overlap_end = min(end, seg_end)
            if overlap_start >= overlap_end:
                continue
            parts.append({
                "text": text[overlap_start:overlap_end],
                "changed": False,
                "style": dict(style),
            })
        return parts

    for hit, repl in zip(hits, replacements):
        if hit.start > cursor:
            for part in parts_in_range(cursor, hit.start):
                orig_parts.append(part)
                red_parts.append(dict(part))
        style = style_at(min(hit.start, max(len(text) - 1, 0)))
        meta = {
            "changed": True,
            "category": hit.category,
            "category_cn": CAT_CN.get(hit.category, hit.category),
        }
        if strategy_of is not None:
            meta["strategy"] = strategy_of(hit.category)
        orig_parts.append({"text": text[hit.start:hit.end], "style": style, **meta})
        red_parts.append({"text": repl, "style": style, **meta})
        cursor = hit.end
    if cursor < len(text):
        for part in parts_in_range(cursor, len(text)):
            orig_parts.append(part)
            red_parts.append(dict(part))
    return orig_parts, red_parts


def _heading_level(para: Paragraph) -> int:
    try:
        name = (para.style.name or "").strip().lower()
    except Exception:
        name = ""
    m = re.search(r"(?:heading|标题)\s*([1-6])", name)
    if m:
        return int(m.group(1))
    if name in {"title", "标题"}:
        return 1
    try:
        p_pr = para._p.pPr
        if p_pr is not None:
            lvl = p_pr.find(qn("w:outlineLvl"))
            if lvl is not None:
                return min(max(int(lvl.get(qn("w:val"))) + 1, 1), 6)
    except Exception:
        pass
    return 0


def _css_pt(value) -> Optional[str]:
    try:
        if value is None:
            return None
        return f"{value.pt:.2f}pt".rstrip("0").rstrip(".")
    except Exception:
        return None


def _quote_font(name: str) -> str:
    name = str(name or "").strip()
    return f'"{name}"' if name and " " in name else name


def _style_chain_css(style) -> dict:
    css: dict = {}
    seen: set[str] = set()
    while style is not None:
        key = str(getattr(style, "style_id", "") or getattr(style, "name", ""))
        if not key or key in seen:
            break
        seen.add(key)
        font = getattr(style, "font", None)
        pf = getattr(style, "paragraph_format", None)
        if font is not None:
            name = _quote_font(font.name)
            size = _css_pt(font.size)
            if name:
                css.setdefault("font-family", name)
            if size:
                css.setdefault("font-size", size)
            if font.bold:
                css.setdefault("font-weight", "700")
            if font.italic:
                css.setdefault("font-style", "italic")
            if font.underline:
                css.setdefault("text-decoration", "underline")
            if font.strike:
                css.setdefault("text-decoration-line", "line-through")
            try:
                if font.color is not None and font.color.rgb is not None:
                    css.setdefault("color", str(font.color.rgb))
            except Exception:
                pass
        if pf is not None:
            alignment = getattr(pf.alignment, "name", None)
            alignment_map = {
                "CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify",
                "DISTRIBUTE": "justify", "JUSTIFY_LOW": "justify",
            }
            if alignment in alignment_map:
                css.setdefault("text-align", alignment_map[alignment])
            for attr, prop in (
                ("left_indent", "margin-left"),
                ("right_indent", "margin-right"),
                ("first_line_indent", "text-indent"),
                ("space_before", "margin-top"),
                ("space_after", "margin-bottom"),
            ):
                value = _css_pt(getattr(pf, attr, None))
                if value:
                    css.setdefault(prop, value)
            line_height = _css_line_height(pf.line_spacing)
            if line_height:
                css.setdefault("line-height", line_height)
        style = getattr(style, "base_style", None)
    return css


def _css_line_height(value) -> str:
    """行距转 CSS：倍数照抄，固定值（Length/EMU）要换算成 pt。

    原来直接 str(line_spacing)，固定值 28 磅会输出 "355600"（EMU），
    在 CSS 里被当成 35 万倍行距，单个段落就把预览撑成几十万像素高的空白页。
    """
    if value is None:
        return ""
    pt = getattr(value, "pt", None)
    if pt is not None:
        if not 1 <= pt <= 200:
            return ""
        return f"{pt:.2f}pt"
    try:
        multiple = float(value)
    except (TypeError, ValueError):
        return ""
    if not 0.5 <= multiple <= 5:
        return ""
    return str(round(multiple, 2))


def _paragraph_style(para: Paragraph) -> dict:
    css = _style_chain_css(getattr(para, "style", None))
    pf = para.paragraph_format
    alignment = getattr(pf.alignment, "name", None)
    alignment_map = {
        "CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify",
        "DISTRIBUTE": "justify", "JUSTIFY_LOW": "justify",
    }
    if alignment in alignment_map:
        css["text-align"] = alignment_map[alignment]
    for attr, prop in (
        ("left_indent", "margin-left"),
        ("right_indent", "margin-right"),
        ("first_line_indent", "text-indent"),
        ("space_before", "margin-top"),
        ("space_after", "margin-bottom"),
    ):
        value = _css_pt(getattr(pf, attr, None))
        if value:
            css[prop] = value
    line_height = _css_line_height(pf.line_spacing)
    if line_height:
        css["line-height"] = line_height
    return css


def _run_style(run: Run, para: Paragraph) -> dict:
    css = _style_chain_css(getattr(para, "style", None))
    font = run.font
    name = _quote_font(font.name)
    size = _css_pt(font.size)
    if name:
        css["font-family"] = name
    if size:
        css["font-size"] = size
    if font.bold is True:
        css["font-weight"] = "700"
    elif font.bold is False:
        css["font-weight"] = "400"
    if font.italic is True:
        css["font-style"] = "italic"
    elif font.italic is False:
        css.pop("font-style", None)
    decorations = []
    if font.underline:
        decorations.append("underline")
    if font.strike:
        decorations.append("line-through")
    if decorations:
        css["text-decoration"] = " ".join(decorations)
    try:
        if font.color is not None and font.color.rgb is not None:
            css["color"] = str(font.color.rgb)
    except Exception:
        pass
    if font.highlight_color is not None:
        css["background-color"] = str(font.highlight_color).split(".")[-1].lower()
    if font.subscript:
        css["vertical-align"] = "sub"
    elif font.superscript:
        css["vertical-align"] = "super"
    return css


def _run_segments(para: Paragraph) -> list[dict]:
    segments: list[dict] = []
    for run in iter_runs(para):
        if run.text:
            segments.append({"text": run.text, "style": _run_style(run, para)})
    return segments


def _cell_style(cell) -> dict:
    first_para = None
    for p_el in cell._tc.iter(qn("w:p")):
        first_para = Paragraph(p_el, cell)
        break
    css = _paragraph_style(first_para) if first_para is not None else {}
    try:
        vertical = getattr(cell.vertical_alignment, "name", None)
        if vertical:
            css["vertical-align"] = vertical.lower()
    except Exception:
        pass
    try:
        tc_pr = cell._tc.tcPr
        shading = tc_pr.find(qn("w:shd")) if tc_pr is not None else None
        fill = shading.get(qn("w:fill")) if shading is not None else None
        if fill and fill.lower() not in {"auto", "ffffff"}:
            css["background-color"] = f"#{fill}"
    except Exception:
        pass
    return css


def _cell_preview_text(cell) -> str:
    lines = []
    for p_el in cell._tc.iter(qn("w:p")):
        text = paragraph_text(Paragraph(p_el, cell))
        if text.strip():
            lines.append(text)
    return "\n".join(lines)


def _cell_paragraph_offsets(
    cell, occurrence_indices: dict[str, int]
) -> tuple[list[tuple[int, str, int, str]], str, list[dict]]:
    """返回单元格内每个有效段落的偏移、文本、规范记录序号和段落定位键。"""
    lines: list[str] = []
    entries: list[tuple[int, str, int, str]] = []
    segments: list[dict] = []
    offset = 0
    for p_el in cell._tc.iter(qn("w:p")):
        paragraph = Paragraph(p_el, cell)
        text = paragraph_text(paragraph)
        if not text.strip():
            continue
        if lines:
            offset += 1
            segments.append({"text": "\n", "style": {}})
        key = _paragraph_location_key(paragraph)
        record_index = occurrence_indices.get(key, -1)
        entries.append((offset, text, record_index, key))
        lines.append(text)
        segments.extend(_run_segments(paragraph))
        offset += len(text)
    return entries, "\n".join(lines), segments


def _iter_hf_paragraphs(doc):
    """页眉页脚段落，附带位置标签"""
    seen_parts: set[str] = set()
    for section in doc.sections:
        for hf, label in (
            (section.header, "页眉"), (section.footer, "页脚"),
            (section.first_page_header, "首页页眉"),
            (section.first_page_footer, "首页页脚"),
            (section.even_page_header, "偶数页页眉"),
            (section.even_page_footer, "偶数页页脚"),
        ):
            try:
                if hf.is_linked_to_previous:
                    continue
                part_name = str(hf.part.partname)
                if part_name in seen_parts:
                    continue
                seen_parts.add(part_name)
                for p in hf._element.iter(qn("w:p")):
                    yield Paragraph(p, doc), label
            except Exception:
                continue


def _iter_content_paragraphs(doc):
    """脚注、尾注与批注段落，附带位置标签。"""
    seen_parts: set[str] = set()
    for part in doc.part.package.iter_parts():
        try:
            part_name = str(part.partname)
        except Exception:
            continue
        if part_name in seen_parts:
            continue
        if not any(part_name.endswith(name) for name in ("comments.xml", "footnotes.xml", "endnotes.xml")):
            continue
        seen_parts.add(part_name)
        element = getattr(part, "element", None)
        if element is None:
            continue
        label = "批注" if part_name.endswith("comments.xml") else (
            "尾注" if part_name.endswith("endnotes.xml") else "脚注")
        for p in element.iter(qn("w:p")):
            yield Paragraph(p, doc), label


def build_preview_document(
    src: Path,
    *,
    mode: str = "placeholder",
    strategies: dict[str, str] | None = None,
    excluded: Iterable[str] | None = None,
    vocab: list[tuple[str, str]] | None = None,
    whitelist: list[str] | None = None,
    custom_words: str = "",
    use_smart: bool = True,
    strength: str = "balanced",
    external_release: bool = False,
) -> dict:
    """按当前策略生成原文/脱敏文对照，不写任何文件。"""
    src = Path(src)
    mode = mode if mode in MODE_CN else "placeholder"
    strategies = {parse_category(k): STRATEGY_ALIAS.get(v, v)
                  for k, v in (strategies or {}).items()}
    strategies = {k: v for k, v in strategies.items() if v in STRATEGY_CN}
    excluded = set(excluded or [])

    extra_vocab, extra_wl = parse_word_spec(custom_words)
    vocab_all = list(extra_vocab) + list(vocab or [])
    whitelist_all = list(whitelist or []) + extra_wl
    use_smart = bool(use_smart and smart_available())
    suffix = src.suffix.lower()

    domain_stopwords: set[str] = set()
    if suffix == ".docx":
        domain_stopwords = _domain_stopwords(
            [paragraph_text(para) for para in iter_paragraphs(Document(str(src)))])
    elif suffix in {".txt", ".md", ".markdown"}:
        domain_stopwords = _domain_stopwords(src.read_text(encoding="utf-8", errors="replace").splitlines())

    occurrences = 0
    record_hits: dict[str, list[Hit]] = {}

    def make_block(factory: ReplacementFactory, text: str,
                   block_type: str = "paragraph", level: int = 0,
                   label: str = "", record_index: Optional[int] = None,
                   table_spans: Optional[list[tuple[int, int, str]]] = None,
                   paragraph_entries: Optional[list[tuple[int, str, int, str]]] = None,
                   style_segments: Optional[list[dict]] = None,
                   block_style: Optional[dict] = None,
                   amount_mode: Optional[str] = None,
                   project_spans: Optional[list[tuple[int, int, str]]] = None,
                   role_anchor: Optional[dict] = None,
                   context: str = "",
                   preset_hits: Optional[list[Hit]] = None) -> dict:
        nonlocal occurrences
        # 预览必须复用与「复核识别 / 实际脱敏」完全相同的命中集，
        # 否则同一单元格在预览里会多出复核列表没有的碎片实体（数据与/制培…）。
        if preset_hits is not None:
            hits = [Hit(h.start, h.end, h.category, h.text, h.source, h.confidence,
                        h.occurrence_key, h.role, h.anchor, h.policy) for h in preset_hits]
        else:
            hits = _merge_person_table_hits(
                detect_with_context(
                    text, context,
                    vocab=vocab_all, whitelist=whitelist_all, use_smart=use_smart,
                    domain_stopwords=domain_stopwords),
                text,
                table_spans,
            )
            hits = _apply_table_semantics(hits, text, amount_mode, project_spans, role_anchor)
            if record_index is not None:
                _assign_occurrence_keys(hits, text, record_index)
            elif paragraph_entries:
                for hit in hits:
                    entry = next((item for item in paragraph_entries
                                  if hit.start >= item[0] and hit.start < item[0] + len(item[1])),
                                 paragraph_entries[0])
                    relative_start = hit.start - entry[0]
                    hit.occurrence_key = _occurrence_key(
                        hit.category, hit.text, entry[2], relative_start)
        hits = [h for h in hits
                if h.key not in excluded and h.occurrence_key not in excluded]
        hits = [h for h in hits if factory._strategy(h.category) != "none"]
        meta = {"type": block_type, "level": level, "label": label}
        if block_style:
            meta["style"] = block_style
        if not hits:
            plain, _ = _preview_segments(text, [], [], style_segments)
            # 两侧必须是独立副本：后续残余补遮会改写 redacted_parts，
            # 共用同一批 dict 会把「脱敏前」也一起改掉
            return {**meta, "original": text, "redacted": text, "changed": False,
                    "original_parts": plain, "redacted_parts": copy.deepcopy(plain)}
        replacements = [factory.get(h.category, h.text, hit=h) for h in hits]
        orig_parts, red_parts = _preview_segments(
            text, hits, replacements, style_segments, factory._strategy)
        occurrences += len(hits)
        return {
            **meta,
            "original": text,
            "redacted": "".join(p["text"] for p in red_parts),
            "changed": True,
            "original_parts": orig_parts,
            "redacted_parts": red_parts,
        }

    def make_table_block(factory: ReplacementFactory, table) -> dict:
        rows = []
        changed = False
        col_widths: list[float] = []
        first_row_cells = table.rows[0].cells
        header_texts = [(_cell_paragraph_offsets(c, occurrence_indices)[1] or "").strip()
                        for c in first_row_cells]
        for index, cell in enumerate(first_row_cells):
            width = None
            if index < len(table.columns):
                width = _css_pt(table.columns[index].width)
            if not width:
                width = _css_pt(cell.width)
            if width:
                col_widths.append(float(width[:-2]))
        if len(col_widths) != len(first_row_cells):
            col_widths = []
        col_width_css: list[str] = []
        if col_widths:
            total = sum(col_widths)
            if total > 0:
                col_width_css = [f"{value / total * 100:.2f}%" for value in col_widths]
        for row in table.rows:
            cells = []
            for cell_index, cell in enumerate(row.cells):
                paragraph_entries, cell_text, cell_segments = _cell_paragraph_offsets(
                    cell, occurrence_indices)
                # 单元格命中直接取「复核识别」同一份逐段落命中，再按段落偏移平移到单元格坐标，
                # 彻底消除预览与复核列表不一致（预览多出「数据与/制培/医疗器械法」等碎片）。
                preset: list[Hit] = []
                for entry in paragraph_entries:
                    offset, _ptext, _ridx, para_key = entry
                    for hit in record_hits.get(para_key, []):
                        preset.append(Hit(
                            offset + hit.start, offset + hit.end, hit.category, hit.text,
                            hit.source, hit.confidence, hit.occurrence_key,
                            hit.role, hit.anchor, hit.policy))
                cell_block = make_block(
                    factory, cell_text, "cell", paragraph_entries=paragraph_entries,
                    style_segments=cell_segments, block_style=_cell_style(cell),
                    preset_hits=preset)
                if cell_block["changed"]:
                    changed = True
                cells.append({
                    "original": cell_block["original"],
                    "redacted": cell_block["redacted"],
                    "changed": cell_block["changed"],
                    "original_parts": cell_block["original_parts"],
                    "redacted_parts": cell_block["redacted_parts"],
                    "style": cell_block.get("style", {}),
                })
            rows.append(cells)
        return {"type": "table", "level": 0, "label": "", "changed": changed,
                "rows": rows, "col_widths": col_width_css}

    blocks: list[dict] = []
    image_total = 0
    if suffix == ".docx":
        doc = Document(str(src))
        occurrence_indices = _docx_occurrence_indices(doc)
        person_table_spans = _table_person_candidates(doc)
        amount_modes, table_project_spans, role_anchors = _table_semantics(doc)
        source_text = "\n".join(paragraph_text(p) for p in iter_paragraphs(doc))
        factory = ReplacementFactory(mode, strategies, source_text, strength, external_release)
        factory.apply_group_plan(_table_group_plan(role_anchors))
        # 复用「复核识别」的逐段落命中：预览、复核、实际脱敏三处同源，
        # 从根上保证识别列表与预览效果一致。
        records, _preview_analysis = _collect_docx(doc, vocab_all, whitelist_all, use_smart)
        record_hits.clear()
        for para, _text, hits in records:
            record_hits[_paragraph_location_key(para)] = hits
        for child in doc.element.body.iterchildren():
            if child.tag == qn("w:p"):
                para = Paragraph(child, doc)
                text = paragraph_text(para)
                if text.strip():
                    level = _heading_level(para)
                    try:
                        blocks.append(make_block(
                            factory, text, "heading" if level else "paragraph", level,
                            preset_hits=record_hits.get(_paragraph_location_key(para)),
                            style_segments=_run_segments(para),
                            block_style=_paragraph_style(para)))
                    except Exception:  # 单个异常段落不能拖垮整份预览
                        LOGGER.exception("预览段落生成失败")
                        blocks.append({"type": "paragraph", "level": 0, "label": "",
                                       "changed": False, "original": text, "redacted": text,
                                       "original_parts": [{"text": text, "changed": False, "style": {}}],
                                       "redacted_parts": [{"text": text, "changed": False, "style": {}}]})
                # 图片（扫描件/证书截图）以前被整段跳过，导致图片多的文档预览大片空白
                try:
                    blocks.extend(_paragraph_image_blocks(para, doc))
                except Exception:
                    LOGGER.exception("预览图片提取失败")
            elif child.tag == qn("w:tbl"):
                try:
                    blocks.append(make_table_block(factory, Table(child, doc)))
                except Exception:
                    LOGGER.exception("预览表格生成失败")
        image_total = _docx_image_count(doc)
        for para, label in _iter_content_paragraphs(doc):
            text = paragraph_text(para)
            if text.strip():
                blocks.append(make_block(
                    factory, text, "paragraph", 0, label,
                    preset_hits=record_hits.get(_paragraph_location_key(para)),
                    style_segments=_run_segments(para),
                    block_style=_paragraph_style(para)))
        for para, label in _iter_hf_paragraphs(doc):
            text = paragraph_text(para)
            if text.strip():
                blocks.append(make_block(
                    factory, text, "paragraph", 0, label,
                    preset_hits=record_hits.get(_paragraph_location_key(para)),
                    style_segments=_run_segments(para),
                    block_style=_paragraph_style(para)))
    elif suffix in {".txt", ".md", ".markdown"}:
        text = src.read_text(encoding="utf-8", errors="replace")
        factory = ReplacementFactory(mode, strategies, text, strength, external_release)
        for record_index, line in enumerate(text.splitlines()):
            if line.strip():
                blocks.append(make_block(factory, line, record_index=record_index))
    else:
        raise ValueError("暂不支持该文件格式，请上传 .docx / .txt / .md")

    _residual_scan(blocks, factory)

    return {
        "blocks": blocks,
        "changed_blocks": sum(1 for b in blocks if b["changed"]),
        "entities": len(factory.items),
        "occurrences": occurrences,
        "images": image_total,
        "image_blocks": sum(1 for b in blocks if b.get("type") == "image"),
    }


def _residual_hits(text: str, known: dict[str, tuple[str, str]]) -> list[tuple[int, int, str, str]]:
    """在原文里定位残余敏感值，返回 [(start, end, category, replacement)]，长值优先且互不重叠。"""
    hits: list[tuple[int, int, str, str]] = []
    taken: list[tuple[int, int]] = []
    for value in sorted(known, key=len, reverse=True):
        if len(value) < 2:
            # 单字命中不可靠（如「目」被判成证照编号），不参与补遮
            continue
        cat, repl = known[value]
        start = text.find(value)
        while start >= 0:
            end = start + len(value)
            if not any(start < t_end and end > t_start for t_start, t_end in taken):
                hits.append((start, end, cat, repl))
                taken.append((start, end))
            start = text.find(value, end)
    return sorted(hits)


def _split_parts_by_hits(original_parts: list[dict], redacted_parts: list[dict],
                         hits: list[tuple[int, int, str, str]],
                         factory: "ReplacementFactory"):
    """按命中位置同步切分左右两侧片段：原文段标红、脱敏段标绿，保证一一对应。"""
    out_original: list[dict] = []
    out_redacted: list[dict] = []
    offset = 0
    changed = False
    for original, redacted in zip(original_parts, redacted_parts):
        original_text = original.get("text") or ""
        if original.get("changed"):
            out_original.append(original)
            out_redacted.append(redacted)
            offset += len(original_text)
            continue
        segment_start, segment_end = offset, offset + len(original_text)
        local = [hit for hit in hits if hit[0] < segment_end and hit[1] > segment_start]
        if not local:
            out_original.append(original)
            out_redacted.append(redacted)
            offset = segment_end
            continue
        redacted_text = redacted.get("text") or original_text
        cursor = 0
        for start, end, cat, repl in local:
            local_start = max(start - segment_start, 0)
            local_end = min(end - segment_start, len(original_text))
            if local_start > cursor:
                out_original.append({**original, "text": original_text[cursor:local_start]})
                out_redacted.append({**redacted, "text": redacted_text[cursor:local_start]})
            strategy = "mask" if "█" in repl else factory._strategy(cat)
            meta = {
                "changed": True,
                "strategy": strategy,
                "category": cat,
                "category_cn": CAT_CN.get(cat, cat),
                "style": original.get("style") or redacted.get("style") or {},
            }
            out_original.append({**meta, "text": original_text[local_start:local_end]})
            out_redacted.append({**meta, "text": repl})
            cursor = local_end
            changed = True
        if cursor < len(original_text):
            out_original.append({**original, "text": original_text[cursor:]})
            out_redacted.append({**redacted, "text": redacted_text[cursor:]})
        offset = segment_end
    return out_original, out_redacted, changed


def _apply_residual(block: dict, known: dict[str, tuple[str, str]],
                    factory: "ReplacementFactory") -> bool:
    """对 block/cell 同步补遮两侧；返回是否发生补遮。"""
    original_text = block.get("original") or ""
    original_parts = block.get("original_parts")
    redacted_parts = block.get("redacted_parts")
    if not original_text or not isinstance(original_parts, list) or not isinstance(redacted_parts, list):
        return False
    if len(original_parts) != len(redacted_parts):
        return False
    hits = _residual_hits(original_text, known)
    if not hits:
        return False
    out_original, out_redacted, changed = _split_parts_by_hits(
        original_parts, redacted_parts, hits, factory)
    if not changed:
        return False
    block["original_parts"] = out_original
    block["redacted_parts"] = out_redacted
    block["redacted"] = "".join(part.get("text") or "" for part in out_redacted)
    block["changed"] = True
    return True


def _residual_scan(blocks: list[dict], factory: ReplacementFactory) -> None:
    """A1 残余扫描：已知敏感值在 block 原文出现但未被替换 → 两侧同步补遮。"""
    known: dict[str, tuple[str, str]] = {}
    for item in factory.items:
        original = item.get("original", "")
        repl = item.get("replacement", "")
        if original and repl and original != repl and _residual_value_ok(
                original, str(item["category"])):
            known[original] = (item["category"], repl)
    if not known:
        return
    for block in blocks:
        if block.get("type") == "table":
            for row in block.get("rows", []):
                for cell in row:
                    if _apply_residual(cell, known, factory):
                        block["changed"] = True
            continue
        _apply_residual(block, known, factory)


# =====================================================================
# 八、防漏扫描 + 加密映射
# =====================================================================
def _mask_for_report(value: str, cat: str) -> str:
    return star_mask(value, cat) if value else value


def _residual_leaks(records, redacted_lines: list[str], factory: "ReplacementFactory",
                    whitelist: list[str], excluded_values: list[str]) -> list[dict]:
    """后置校验：识别层已判型、策略要求遮蔽的实体，脱敏稿对应行里不得再整串明文。

    按"命中所在段落"逐条比对（而不是全文字符串搜索），回填链路一旦丢行/丢 span，
    这里必须把实体抓出来报错，而不是静默通过。
    低敏类别（日期/公共地名/银行网点）与人工复核候选按口径保留明文，不计入。
    """
    removable = set(whitelist) | set(excluded_values)
    leaks: list[dict] = []
    seen: set[tuple[int, str]] = set()
    for index, record in enumerate(records):
        hits = record[2] if len(record) >= 3 else record[1]
        body = redacted_lines[index] if index < len(redacted_lines) else ""
        for hit in hits or []:
            text = (hit.text or "").strip()
            if not text or text in removable:
                continue
            if hit.category in {"DATE", "PUBLIC_PLACE", "BANK_BRANCH"}:
                continue
            if factory._strategy(hit.category) == "none" or (
                    factory.candidate_only(hit) and not factory.review_mask(hit)):
                continue
            key = (index, text)
            if key in seen:
                continue
            if text in body:
                seen.add(key)
                leaks.append({
                    "category": hit.category,
                    "category_cn": CAT_CN.get(hit.category, hit.category),
                    "text": _mask_for_report(text, hit.category),
                    "confidence": hit.confidence,
                    "source": hit.source,
                })
    return leaks


def leak_scan(
    text: str,
    whitelist: list[str],
    excluded_values: list[str],
    items: list[dict],
) -> list[str]:
    sanitized = text
    # 白名单、用户排除项以及生成的假值都不算泄漏（否则拟真电话/邮箱会误报）
    removable = list(whitelist) + list(excluded_values)
    removable += [i.get("replacement", "") for i in items if i.get("replacement")]
    for w in removable:
        if w:
            sanitized = sanitized.replace(w, " ")
    warnings: list[str] = []
    for item in items:
        if (item.get("strategy") != "none" and item["original"] and item["original"] not in excluded_values
                and item["original"] in text):
            warnings.append(f"已识别原文疑似残留：{_mask_for_report(item['original'], item['category'])}")
    checks = [
        ("电话", MOBILE_RE), ("电话", LANDLINE_RE), ("邮箱", EMAIL_RE),
        ("身份证", IDCARD_RE), ("信用代码", USCC_RE),
        ("报价", CURRENCY_AMOUNT_RE), ("报价", CN_AMOUNT_RE),
        ("证照", CERT_RE),
    ]
    for label, pattern in checks:
        for m in pattern.finditer(sanitized):
            value = m.group()
            if label == "身份证" and not idcard_ok(value):
                continue
            if label == "信用代码" and not uscc_ok(value):
                continue
            warnings.append(f"疑似残留{label}：{value[:3]}***")
            break
    for m in BANK_CARD_RE.finditer(sanitized):
        if luhn_ok(re.sub(r"\D", "", m.group())):
            warnings.append(f"疑似残留银行卡号：{m.group()[:4]}***")
            break
    for m in re.finditer(r"\d{7,}", sanitized):
        value = m.group()
        if re.fullmatch(r"(19|20)\d{6}", value):
            continue
        warnings.append(f"存在 ≥7 位连续数字，请人工复核：{value[:3]}***")
        break
    if "@" in sanitized:
        warnings.append("文中残留 @ 符号，请核查是否为漏网邮箱")
    return warnings[:20]


KDF_ITERS = 200_000


def _derive_key(password: str, salt: bytes, iters: int) -> bytes:
    kdf = PBKDF2HMAC(algorithm=SHA256(), length=32, salt=salt, iterations=iters)
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def encrypt_payload(payload: dict, password: str) -> dict:
    salt = os.urandom(16)
    key = _derive_key(password, salt, KDF_ITERS)
    token = Fernet(key).encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode()
    return {
        "v": 2, "kdf": "PBKDF2-SHA256", "iters": KDF_ITERS,
        "salt": salt.hex(), "data": token,
    }


def decrypt_payload(container: dict, password: str) -> dict:
    key = _derive_key(password, bytes.fromhex(container["salt"]),
                      container.get("iters", KDF_ITERS))
    try:
        raw = Fernet(key).decrypt(container["data"].encode())
    except InvalidToken:
        raise ValueError("口令错误或映射文件损坏")
    return json.loads(raw.decode("utf-8"))


def load_mapping_object(path: Path, password: str | None = None) -> dict:
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(obj, dict) and "data" in obj:
        if not HAS_CRYPTO:
            raise ValueError("该映射已加密，请先安装 cryptography")
        if not password:
            raise ValueError("该映射文件已加密，请输入口令")
        obj = decrypt_payload(obj, password)
    if isinstance(obj, dict) and "items" in obj:
        return obj
    if isinstance(obj, dict):
        # 兼容旧版扁平映射 {原文: 占位符}
        return {
            "items": [
                {"category": "COMPANY", "original": k, "replacement": v,
                 "strategy": "fake", "reversible": True}
                for k, v in obj.items()
            ],
        }
    raise ValueError("映射文件格式无法识别")


def load_mapping_data(path: Path, password: str | None = None) -> list[dict]:
    return list(load_mapping_object(path, password)["items"])


def check_mapping_consistency(mapping_path: Path, password: str | None = None,
                              redacted_path: Path | None = None) -> dict:
    """校验 v2 映射中 G1/G2 组的替换值公式；独立财务事实只告警。"""
    obj = load_mapping_object(mapping_path, password)
    items = obj.get("items", [])
    groups = obj.get("groups", [])
    failures: list[dict] = []
    warnings: list[str] = []
    checked = 0
    output_values: dict[str, str] = {}
    if redacted_path:
        _, _, output_roles = _table_semantics(Document(str(redacted_path)))
        for spec in output_roles.values():
            output_values[GroupBuilder.anchor_key(spec["anchor"])] = spec["original"]

    def tolerance(text: str) -> float:
        source = str(text)
        decimals = len(source.split(".", 1)[1].split("%")[0].split("％")[0]) \
            if "." in source else 0
        return max(0.01, 0.5 * (10 ** -decimals))
    for group in groups:
        policy = group.get("policy")
        if policy == "keep_independent":
            warnings.append(f"独立事实组 {group.get('group_id')} 仅告警，不自动修正")
            continue
        member_ids = set(group.get("members", []))
        members = []
        for item in items:
            anchor = item.get("anchor")
            if anchor and GroupBuilder.anchor_key(anchor) in member_ids:
                members.append(item)
        if output_values:
            for member in members:
                output_value = output_values.get(GroupBuilder.anchor_key(member.get("anchor")))
                if output_value:
                    member["replacement"] = output_value
        if group.get("kind") == "corroborating":
            by_role = {item.get("role"): item for item in members}
            bid = GroupBuilder.parse_number(by_role.get("bid_price", {}).get("replacement", ""))
            control = GroupBuilder.parse_number(by_role.get("control_price", {}).get("replacement", ""))
            ratio_control = GroupBuilder.parse_number(by_role.get("ratio_of_control", {}).get("replacement", ""))
            ratio_off = GroupBuilder.parse_number(by_role.get("ratio_off", {}).get("replacement", ""))
            if None not in {bid, control, ratio_control} and control:
                checked += 1
                expected = bid / control * 100
                if abs(expected - ratio_control) > tolerance(by_role.get("ratio_of_control", {}).get("replacement", "")):
                    failures.append({"group_id": group.get("group_id"), "formula": "ratio_of_control", "expected": expected, "actual": ratio_control})
            if None not in {ratio_control, ratio_off}:
                checked += 1
                expected = 100 - ratio_control
                if abs(expected - ratio_off) > tolerance(by_role.get("ratio_off", {}).get("replacement", "")):
                    failures.append({"group_id": group.get("group_id"), "formula": "ratio_off", "expected": expected, "actual": ratio_off})
        elif group.get("kind") == "derived":
            amounts = {item["anchor"].get("row"): GroupBuilder.parse_number(item.get("replacement", ""))
                       for item in members if item.get("role") == "cost_item"}
            ratio_items = [item for item in members if item.get("role") == "cost_ratio"]
            total = sum(value or 0 for value in amounts.values())
            for item in ratio_items:
                value = GroupBuilder.parse_number(item.get("replacement", ""))
                amount = amounts.get(item.get("anchor", {}).get("row"))
                if value is None or amount is None or not total:
                    continue
                checked += 1
                expected = amount / total * 100
                if abs(expected - value) > tolerance(item.get("replacement", "")):
                    failures.append({"group_id": group.get("group_id"), "formula": "cost_ratio", "expected": expected, "actual": value})
    return {"passed": not failures, "checked_groups": len(groups), "checked_formulae": checked, "failures": failures, "warnings": warnings}


# =====================================================================
# 九、主流程：脱敏
# =====================================================================
def _sanitize_stem(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"[^\w\u4e00-\u9fa5.-]+", "_", stem).strip("._") or "文档"
    return stem[:80]


def _write_outputs(
    out_dir: Path,
    stem: str,
    suffix: str,
    payload: dict,
    *,
    report: dict,
    password: str | None,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{stem}_脱敏{suffix}"
    if password:
        out_map = out_dir / f"{stem}_映射.enc"
        map_payload = encrypt_payload(payload, password)
    else:
        out_map = out_dir / f"{stem}_映射.json"
        map_payload = payload
    out_report = out_dir / f"{stem}_报告.json"
    out_map.write_text(json.dumps(map_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    out_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "redacted": out_file,
        "mapping": out_map,
        "report": out_report,
        "mapping_encrypted": bool(password),
    }


def _build_report(
    src: Path,
    mode: str,
    strategies: dict[str, str],
    items: list[dict],
    warnings: list[str],
    outputs: dict[str, Path],
    elapsed: float,
    *,
    use_smart: bool = True,
    strength: str = "balanced",
) -> dict:
    ner_backend = "无"
    if use_smart:
        try:
            import ner_backend  # noqa: PLC0415
            ner_backend = ner_backend.info().get("active", "onnx")
        except Exception:
            ner_backend = "jieba(降级)"
    detail = []
    strength_cn = {"strict": "严格合规档", "balanced": "平衡档", "readable": "可读对账档"}.get(strength, strength)
    stats: dict[str, int] = {}
    for item in items:
        key = f"{item['category_cn']}({item['strategy_cn']})"
        stats[key] = stats.get(key, 0) + item["count"]
        original = _mask_for_report(item["original"], item["category"])
        detail.append({
            "类别": item["category_cn"],
            "原文": original,
            "替换为": item["replacement"],
            "策略": item["strategy_cn"],
            "可逆": item["reversible"],
            "置信度": "高" if item.get("confidence") == "high" else "中",
            "出现次数": item["count"],
        })
    return {
        "工具": "遂新脱敏",
        "引擎版本": ENGINE_VERSION,
        "遮蔽强度": strength_cn,
        "ner_enabled": bool(use_smart),
        "ner_backend": ner_backend,
        "时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "源文件": src.name,
        "替换方式": MODE_CN.get(mode, mode),
        "策略配置": {CAT_CN.get(c, c): STRATEGY_CN.get(s, s) for c, s in strategies.items()},
        "命中统计": stats,
        "置信统计": {
            "高": sum(item["count"] for item in items if item.get("confidence") == "high"),
            "中": sum(item["count"] for item in items if item.get("confidence") != "high"),
        },
        "实体数": len(items),
        "防漏扫描": {"通过": not warnings, "警告": warnings},
        "耗时秒": round(elapsed, 2),
        "输出": {
            "脱敏文档": str(outputs["redacted"]),
            "映射文件": str(outputs["mapping"]),
        },
        "说明": "为避免二次泄漏，报告中的原文均按类别遮盖；完整原文仅保存在映射文件。",
        "明细": detail,
    }


def redact_document(
    src: Path,
    out_dir: Path,
    *,
    mode: str = "placeholder",
    strategies: dict[str, str] | None = None,
    excluded: Iterable[str] | None = None,
    password: str | None = None,
    vocab: list[tuple[str, str]] | None = None,
    whitelist: list[str] | None = None,
    custom_words: str = "",
    use_smart: bool = True,
    strength: str = "balanced",
    external_release: bool = False,
) -> dict:
    t0 = time.time()
    src = Path(src)
    out_dir = Path(out_dir)
    strategies = {parse_category(k): v for k, v in (strategies or {}).items()}
    strategies = {k: STRATEGY_ALIAS.get(v, v) for k, v in strategies.items()}
    strategies = {k: v for k, v in strategies.items() if v in STRATEGY_CN}
    excluded = set(excluded or [])

    extra_vocab, extra_wl = parse_word_spec(custom_words)
    vocab_all = list(extra_vocab) + list(vocab or [])
    whitelist_all = list(whitelist or []) + extra_wl
    use_smart = bool(use_smart and smart_available())

    suffix = src.suffix.lower()
    stem = _sanitize_stem(src.name)
    processed_occurrences = 0
    image_count = 0

    def _scrub_docx_metadata(document) -> None:
        props = document.core_properties
        props.author = "已脱敏"
        props.last_modified_by = "已脱敏"
        props.title = ""
        props.subject = ""
        props.keywords = ""
        props.comments = ""
        props.category = ""
        props.content_status = ""
        props.identifier = ""
        props.language = ""
        props.version = ""
        props.revision = 1
        last_printed = props._element.find(qn("cp:lastPrinted"))
        if last_printed is not None:
            props._element.remove(last_printed)

    if suffix == ".docx":
        doc = Document(str(src))
        records, analysis = _collect_docx(doc, vocab_all, whitelist_all, use_smart)
        _, _, role_anchors = _table_semantics(doc)
        source_text = "\n".join(text for _p, text, _h in records)
        factory = ReplacementFactory(mode, strategies, source_text, strength, external_release)
        factory.apply_group_plan(_table_group_plan(role_anchors))
        excluded_values: list[str] = []
        for para, text, hits in records:
            active = []
            for hit in hits:
                if factory._strategy(hit.category) == "none" or (
                    factory.candidate_only(hit) and not factory.review_mask(hit)):
                    continue
                if hit.key in excluded or hit.occurrence_key in excluded:
                    if hit.text not in excluded_values:
                        excluded_values.append(hit.text)
                    continue
                active.append(hit)
            if not active:
                continue
            processed_occurrences += len(active)
            runs_text = [r.text for r in iter_runs(para)]
            plan_hits = []
            for hit in active:
                repl = factory.get(hit.category, hit.text, hit.confidence, hit=hit)
                plan_hits.append(Hit(hit.start, hit.end, hit.category, hit.text, hit.source,
                                     hit.confidence, hit.occurrence_key, hit.role,
                                     hit.anchor, hit.policy))
                # 用工厂结果覆盖替换文本
                setattr(plan_hits[-1], "_repl", repl)
            plan = []
            for hit in plan_hits:
                spans_plan = _spans_for([hit], runs_text)
                if spans_plan:
                    plan.append((spans_plan[0][0], getattr(hit, "_repl")))
            _replace_spans(para, plan)
            if any(factory._strategy(hit.category) == "mask" for hit in active):
                _apply_mask_color(para)
        # 二次回填：同一敏感值可能在别处以"无锚点/未检出"的形态重复出现。
        # 用首轮已确认的原文→掩码映射在全文档补遮，保证检出即全量回填。
        _apply_known_values_docx(doc, factory)
        # 二轮回填写入的 █ 没有走首轮着色，必须统一补色，否则导出稿黑块/灰块并存
        _recolor_masks(doc)
        image_count = _docx_image_count(doc)
        out_file = out_dir / f"{stem}_脱敏.docx"
        out_dir.mkdir(parents=True, exist_ok=True)
        _scrub_docx_metadata(doc)
        doc.save(str(out_file))
        redacted_lines = [paragraph_text(p) for p in iter_paragraphs(doc)]
        redacted_text = "\n".join(redacted_lines)
    elif suffix in {".txt", ".md", ".markdown"}:
        text = src.read_text(encoding="utf-8", errors="replace")
        records, analysis = _collect_text(text, vocab_all, whitelist_all, use_smart)
        factory = ReplacementFactory(mode, strategies, text, strength, external_release)
        out_lines = []
        excluded_values = []
        for body, hits in records:
            active = []
            for hit in hits:
                if factory._strategy(hit.category) == "none" or (
                    factory.candidate_only(hit) and not factory.review_mask(hit)):
                    continue
                if hit.key in excluded or hit.occurrence_key in excluded:
                    if hit.text not in excluded_values:
                        excluded_values.append(hit.text)
                    continue
                active.append(hit)
            if not active:
                out_lines.append(body)
                continue
            processed_occurrences += len(active)
            new_line = body
            for hit in sorted(active, key=lambda h: h.start, reverse=True):
                repl = factory.get(hit.category, hit.text, hit.confidence, hit=hit)
                new_line = new_line[:hit.start] + repl + new_line[hit.end:]
            out_lines.append(new_line)
        redacted_text = "\n".join(out_lines)
        redacted_lines = out_lines
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"{stem}_脱敏{suffix}"
        out_file.write_text(redacted_text, encoding="utf-8")
    else:
        raise ValueError("暂不支持该文件格式，请上传 .docx / .txt / .md")

    items = factory.items
    warnings = leak_scan(redacted_text, whitelist_all, excluded_values, items)
    # 后置校验：识别层已检出且要求遮蔽的实体若仍明文，必须显式报错（不静默放行）
    residual_leaks = _residual_leaks(records, redacted_lines, factory,
                                     whitelist_all, excluded_values)
    if residual_leaks:
        LOGGER.error("识别层已检出但脱敏稿仍明文的实体 %d 条：%s", len(residual_leaks),
                     "、".join(f"{i['category_cn']}:{i['text']}" for i in residual_leaks[:20]))
        for leak in reversed(residual_leaks):
            warnings.insert(0, f"【漏遮拦截】已识别实体仍为明文：{leak['category_cn']} {leak['text']}")
    if image_count:
        # 图片（扫描件/截图）里的文字不在识别范围内，导出前必须明确提示，
        # 避免用户把「文字已脱敏」误当成「整份文档已脱敏」。
        warnings.append(
            f"文档含 {image_count} 张图片（扫描件/截图），图片中的文字不会被识别或脱敏，请人工核对")
    payload = {
        "version": 2,
        "tool": "遂新脱敏 v3",
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": src.name,
        "mode": mode,
        "items": [i for i in items if i["reversible"]],
        "groups": GroupBuilder.build(items),
        "residual_leaks": residual_leaks,
    }
    report = _build_report(src, mode, strategies, items, warnings,
                           {"redacted": out_file, "mapping": out_dir}, time.time() - t0,
                           use_smart=use_smart, strength=strength)
    outputs = _write_outputs(out_dir, stem, suffix, payload,
                             report=report, password=password)
    report["输出"] = {"脱敏文档": str(outputs["redacted"]), "映射文件": str(outputs["mapping"])}
    outputs["report"].write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    stats = {}
    for item in items:
        key = f"{item['category_cn']}({item['strategy_cn']})"
        stats[key] = stats.get(key, 0) + item["count"]
    return {
        "outputs": outputs,
        "items": items,
        "stats": stats,
        "warnings": warnings,
        "residual_leaks": residual_leaks,
        "occurrences": processed_occurrences,
        "excluded_values": excluded_values,
        "elapsed": round(time.time() - t0, 2),
        "mapping_encrypted": bool(password),
        "images": image_count,
    }


# =====================================================================
# 十、还原
# =====================================================================
def _build_reverse(items: list[dict]) -> dict[str, str]:
    reverse: dict[str, str] = {}
    for item in items:
        if not item.get("reversible", True):
            continue
        repl = item.get("replacement") or ""
        orig = item.get("original") or ""
        if repl and orig and repl not in reverse:
            reverse[repl] = orig
    return reverse


def _replace_literals(text: str, reverse: dict[str, str]) -> tuple[str, int]:
    keys = sorted(reverse, key=len, reverse=True)
    used: list[tuple[int, int]] = []
    hits: list[tuple[int, int, str]] = []
    for key in keys:
        start = 0
        while True:
            idx = text.find(key, start)
            if idx < 0:
                break
            end = idx + len(key)
            if not any(idx < ue and end > us for us, ue in used):
                used.append((idx, end))
                hits.append((idx, end, reverse[key]))
            start = idx + len(key)
    hits.sort(key=lambda x: x[0])
    out = text
    for s, e, orig in reversed(hits):
        out = out[:s] + orig + out[e:]
    return out, len(hits)


def restore_document(
    src: Path,
    mapping_path: Path,
    out_path: Path,
    password: str | None = None,
) -> dict:
    src = Path(src)
    out_path = Path(out_path)
    items = load_mapping_data(Path(mapping_path), password)
    reverse = _build_reverse(items)
    if not reverse:
        raise ValueError("映射为空：本次脱敏没有可还原的假名替换项。星号遮盖和严格删除不可还原，请使用假名替换策略重新生成映射")
    count = 0
    suffix = src.suffix.lower()
    if suffix == ".docx":
        doc = Document(str(src))
        for para in iter_paragraphs(doc):
            text = paragraph_text(para)
            if not text:
                continue
            hits = []
            used: list[tuple[int, int]] = []
            for key in sorted(reverse, key=len, reverse=True):
                start = 0
                while True:
                    idx = text.find(key, start)
                    if idx < 0:
                        break
                    end = idx + len(key)
                    if not any(idx < ue and end > us for us, ue in used):
                        used.append((idx, end))
                        hits.append(Hit(idx, end, "COMPANY", key))
                    start = idx + len(key)
            if not hits:
                continue
            runs_text = [r.text for r in iter_runs(para)]
            plan = []
            for hit in sorted(hits, key=lambda h: h.start):
                spans_plan = _spans_for([hit], runs_text)
                if spans_plan:
                    plan.append((spans_plan[0][0], reverse[hit.text]))
            _replace_spans(para, plan)
            count += len(plan)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(out_path))
    elif suffix in {".txt", ".md", ".markdown"}:
        text = src.read_text(encoding="utf-8", errors="replace")
        new_text, count = _replace_literals(text, reverse)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(new_text, encoding="utf-8")
    else:
        raise ValueError("暂不支持该文件格式，请上传 .docx / .txt / .md")
    return {"replaced": count, "output": str(out_path)}


# =====================================================================
# 十一、命令行
# =====================================================================
def _parse_strategies(items: list[str]) -> dict[str, str]:
    strategies = {}
    for item in items:
        cat, _, strat = item.partition("=")
        cat_key = parse_category(cat.strip(), "")
        strat_key = STRATEGY_ALIAS.get(strat.strip(), strat.strip())
        if not cat_key or strat_key not in STRATEGY_CN:
            raise SystemExit(f"无法理解策略配置: {item!r}（格式: 类别=假名/星号/删除）")
        strategies[cat_key] = strat_key
    return strategies


def main() -> None:
    ap = argparse.ArgumentParser(description="遂新脱敏 v3（纯本地）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("redact", help="识别并脱敏")
    p1.add_argument("docx", type=Path, help="输入 .docx / .txt / .md")
    p1.add_argument("--vocab", type=Path, default=None)
    p1.add_argument("--custom", action="append", default=[],
                    help="补充敏感词，格式 类别|词，可多次使用")
    p1.add_argument("--strategy", action="append", default=[],
                    help="类别=假名/星号/删除，可多次使用（默认全部假名）")
    p1.add_argument("--mode", default="placeholder",
                    choices=["placeholder", "realistic", "占位符", "拟真"],
                    help="假名替换方式：placeholder 占位符 / realistic 拟真")
    p1.add_argument("--password", default=None, help="映射加密口令")
    p1.add_argument("--dry-run", action="store_true", help="只识别不替换")
    p1.add_argument("--out-dir", type=Path, default=None)
    p1.add_argument("--no-smart", action="store_true", help="关闭本地词性智能识别")
    p1.add_argument("--ner", action="store_true", help="兼容旧参数：本地智能识别默认开启")

    p2 = sub.add_parser("restore", help="用映射表还原")
    p2.add_argument("docx", type=Path)
    p2.add_argument("--mapping", type=Path, required=True)
    p2.add_argument("--password", default=None)
    p2.add_argument("-o", "--out", type=Path, required=True)

    args = ap.parse_args()
    if args.cmd == "redact":
        vocab, whitelist = load_vocab(args.vocab)
        custom = "\n".join(args.custom)
        strategies = _parse_strategies(args.strategy)
        mode = {"占位符": "placeholder", "拟真": "realistic"}.get(args.mode, args.mode)
        if args.dry_run:
            analysis = analyze_document(args.docx, vocab=vocab, whitelist=whitelist,
                                        custom_words=custom, use_smart=not args.no_smart)
            print(f"识别到 {len(analysis.findings)} 个实体 / {analysis.occurrences} 处：")
            for f in analysis.findings:
                print(f"  [{f['category_cn']}|{f['source']}] {f['text']}  ×{f['count']}")
            return
        out_dir = args.out_dir or args.docx.parent
        if args.password and not HAS_CRYPTO:
            raise SystemExit("加密映射需要先 pip install cryptography")
        result = redact_document(
            args.docx, out_dir, mode=mode, strategies=strategies,
            password=args.password, vocab=vocab, whitelist=whitelist,
            custom_words=custom, use_smart=not args.no_smart,
        )
        for item in result["items"]:
            print(f"  [{item['category_cn']}|{item['strategy_cn']}] "
                  f"{item['original']} → {item['replacement'] or '(已删除)'} ×{item['count']}")
        print(f"\n脱敏文档: {result['outputs']['redacted']}")
        print(f"映射文件: {result['outputs']['mapping']}")
        print(f"处理报告: {result['outputs']['report']}")
        if result["warnings"]:
            print("防漏扫描警告：")
            for w in result["warnings"]:
                print("  -", w)
    else:
        result = restore_document(args.docx, args.mapping, args.out, args.password)
        print(f"还原 {result['replaced']} 处，输出: {result['output']}")


if __name__ == "__main__":
    main()
