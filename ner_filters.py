# -*- coding: utf-8 -*-
"""NER 误报过滤层 v2（新增文件，独立于后端模型）

位置：与 ner_backend.py 同目录。
作用：在 NER 模型输出之后、交给识别管道之前，对每条命中做规则校验，
     不过规则的直接丢弃；"动词包裹真实主体"的命中做裁边修正。

设计原则（为什么敢"宁杀错"）：
    误报的代价 = 预览页人工点一下删除；
    漏报的代价 = 敏感信息泄漏、无法挽回。
    所以过滤层只砍"几乎不可能是真实体"的命中，保住召回。

v2 新增（2026-11-23，真实标书第二轮 33 例误报回归）：
    1. PERSON：末尾序号词规则（路径一/二）+ 黑名单扩充（计取/封面/解除/顾问）
    2. COMPANY：
       - 泛指词拦截（全资子公司/关联公司/两家公司/同一控制下...）
       - 引导动词"裁边"：完成后神佳米公司 → 神佳米公司（同步修正 start 偏移）
       - 脏段特征：含 % / 空格 / 年月日 / 数字量词（11 个公司）→ 丢弃
    3. ADDRESS：道路名≠地址（高速公路/公路 结尾一律不当地址）；
       脏段特征：含括号/顿号 → 丢弃；抽象词表扩充（背景/口径/专项/里程/路径/纳入）
    4. 全类别：含 （ ( 、 三个脏字符之一 → 丢弃（真实公司名/地址不含这些）

遇到新误报怎么扩：只改下面词表区，不改逻辑。
改完跑 test_ner_filters.py 防退化。
"""
from __future__ import annotations

import logging
import re

LOGGER = logging.getLogger(__name__)
FILTER_VERSION = "v6"

# =====================================================================
# 词表（持续补充区——发现新误报先来这里加词）
# =====================================================================

# 通用常识词：任何类别命中此词（精确匹配）一律丢弃
COMMON_BLACKLIST = {
    # 时间
    "周末", "平日", "工作日", "今天", "明天", "昨天", "白天", "夜间", "月底", "季度", "年终",
    # 税费
    "印花税", "增值税", "所得税", "关税", "营业税", "消费税", "契税", "房产税",
    "车船税", "资源税", "城建税", "教育费附加",
    # 金额
    "万元", "千元", "百元", "亿元", "人民币", "美元", "欧元", "港币", "现金", "货款",
    # 商务角色
    "甲方", "乙方", "丙方", "买方", "卖方", "招标人", "投标人", "代理人", "委托人",
    "联系人", "供应商", "承包商", "分包商", "中标人", "招标代理",
    # 流程
    "开标", "评标", "定标", "中标", "废标", "流标", "议标", "询标", "投标", "招标",
    "竞标", "串标", "围标", "询价", "报价", "开票", "发票",
    # 税率账务
    "税率", "税款", "税额", "账户", "账号",
    # 抽象名词（高频误报源）
    "合同", "协议", "项目", "工程", "方案", "思路", "措施", "目标", "计划", "安排",
    "要求", "规定", "制度", "流程", "步骤", "环节", "内容", "情况", "问题", "难点",
    "重点", "要点", "处理", "应对", "管理", "技术", "质量", "安全", "成本", "费用",
    "价格", "金额", "数量", "日期", "时间", "地点", "人员", "组织", "实施", "意见",
    "建议", "结论", "说明", "报告", "文件", "资料", "材料", "清单", "明细", "标准",
    "规范", "指南", "手册", "方法", "途径", "手段", "方面", "角度", "层面", "原则",
    "依据", "基础", "条件", "范围", "方式", "形式", "模式", "类型", "类别", "事项",
    "工作", "任务", "职责", "权限", "义务", "责任", "风险", "利益", "效益", "效果",
    "结果", "成果", "进展", "状态", "原因", "理由", "目的", "意义", "价值", "水平",
    "能力", "经验", "教训", "经历", "背景", "口径", "专项", "里程", "路径", "纳入",
    "解除", "解除合同", "金额页",
}

# PERSON 专用黑名单（精确匹配）
PERSON_BLACKLIST = {
    "计取", "封面", "解除", "顾问", "金额页", "项目部", "负责人", "代理人", "委托人",
    "联系人", "经办人", "审核人", "批准人", "中国", "国家", "全国", "全球",
    "楼门长", "单栋", "成因", "总厚", "次梁", "每栋", "空鼓", "全覆盖",
    "勾缝", "危大", "支架",
    "邓白氏",
    "国内", "国外", "上述", "以下",
    # 园林/绿化领域高频普通词：新领域冷启动兜底
    "乌桕", "叶女贞", "叶尖枯", "叶石楠", "叶蝉", "国槐", "夏轻剪",
    "孔深", "施春肥", "施秋肥", "栾树", "白玉兰", "石楠", "常绿小乔",
    "连翘", "梅雨",
    # 医院后勤领域动作/时段词：新领域冷启动兜底
    "司梯安抚", "后清洁", "方保卫处", "夏秋",
    # 数据中心运维领域：库房、保养周期、章节与季节缩写
    "司仓", "季保", "柴发章", "雷季",
}

# COMPANY 专用黑名单（精确匹配：确知不该脱敏的"公司样子"词）
COMPANY_BLACKLIST = {
    "电力集团",            # 精确匹配：只挡原文恰为四字；"XX电力集团"真实主体不受影响
    "全资子公司", "关联公司", "承接公司", "两家公司", "子公司", "母公司", "总公司",
    "该公司", "本公司", "各公司", "该集团", "本集团", "各集团",
    "有关公司", "相关公司", "有关单位", "相关单位", "各单位", "上述单位",
    "合作银行", "授信银行", "开户银行", "开户行", "合作授信银行",
    "被担保企业", "担保方", "反担保方", "合作方", "授信方",
    "本单位", "所属单位", "下属单位", "下属公司", "主持公司", "目标公司",
    "标的公司", "担保公司", "存续公司", "新设公司", "有限责任公司", "股份有限公司",
    "税务师事务所", "会计师事务所", "律师事务所",
    "燃气公司", "供水公司", "供电公司", "物业公司", "报告公司",
    "反馈至公司", "单笔超过5万元报公司", "方主动邀请公司",
    "方无不良银行", "这些文件进入公司", "长期合作厂", "粘结砂浆按厂",
    "低于建筑业上市公司", "投标保证金银行", "城乡建设局",
    "公交公司", "商业银行", "租赁公司", "设备租赁公司", "区域分公司",
    "华北分公司", "协调公司", "申报公司", "数据接入公司", "自动升级至公司",
    "重大风险变化随时上报公司", "其软土地基沟槽支护做法已形成公司",
    "前后直管长度满足厂", "混合料出厂", "设备基础按设备厂",
    "调试需专业厂", "通知燃气公司", "部配合保险公司",
    "部驻地租用沿线闲置厂", "采用集中厂",
    "UPS厂", "大修按厂", "UPS厂家", "大修按厂家",
    # 泛称动作短语（金融担保文档："下游设备厂""直接获得银行"——非实体泛词）
    "下游设备厂", "上游设备厂", "下游厂商", "直接获得银行", "难以获得银行",
    "直接取得银行", "向银行",
}

# 机构后缀（公司命中必须以此收尾——主动用少量召回换大量误报）
COMPANY_SUFFIX_ENDS = (
    "公司", "集团", "有限", "股份", "研究院", "研究所", "大学", "学院",
    "医院", "协会", "商会", "事务所", "银行", "基金会", "工作室", "合伙", "企业",
    "设计院", "支行", "分所", "分公司", "营业部",
    "妇幼保健院", "卫生院", "急救中心", "血站", "养老院",
    "厂", "矿", "场", "站", "队", "社", "馆", "园", "局", "委",
    # 公共服务机构（招标人/交易平台常以「XX运营中心/XX交易中心」出现）；
    # 泛称单字格（如「服务中心」）仍由 _valid_company_core 的长度校验拦掉
    "运营中心", "交易中心", "管理中心", "服务中心",
    # 行业特征收尾词
    "科技", "咨询", "传媒", "物流", "贸易", "实业", "控股", "置业", "地产", "环保",
    "能源", "通信", "电子", "网络", "软件", "数据", "智能", "文化", "教育", "广告",
    "装饰", "园林", "机械", "建设", "建筑", "设计", "监理", "检测", "认证",
)

# 引导动词/泛指前缀：命中以此开头时的"裁边"候选（从长到短匹配）
# 注意：只收"几乎不可能出现在真实公司名开头"的词——
#      和/三/两/本/该 等单字已移除（和记黄埔、三峡集团 是真实公司）
COMPANY_JUNK_LEAD = (
    "同一控制下", "至少完成过", "尚未准备至", "合同签订日至", "合同签订日",
    "完成后", "完成", "已於", "已经", "列入", "名义", "前准备", "同时",
    "通过", "基于", "承接", "需要", "参加", "即时", "服务", "尚未", "准备",
    "截图", "显示", "全资", "控股", "参股", "关联", "联营", "两家", "三家",
    "多家", "数家", "若干", "目标", "标的", "上述", "有关", "相关", "其他",
    "纳入", "至少", "我方", "对方", "双方", "同属", "须显示", "须", "已", "过", "了", "至",
    "下属", "所属",          # 下属公司/所属公司——泛指
    "此处粘贴", "团队成员",  # 模板占位文本
    "即",
)

# 类目描述模式（"电力能源类集团"这类泛指）
COMPANY_CATEGORY_PAT = re.compile(r"类(集团|公司|企业|单位|机构|主体)")
COMPANY_PHRASE_PAT = re.compile(
    r"^(?:兄弟医院|配合医院|同类医院|综合医院|专科医院|呼叫医院|实际随医院|"
    r"每年配合医院|意外伤即刻按医院|后勤形象即医院|专业公司|片长可竞聘公司|"
    r"上月工资直接打入个人银行|分包给具备资质的专业公司)$"
)
COMPANY_GENERIC_LEAD_PAT = re.compile(
    r"^(?:园区内|园区|噪声|机械作业|执行|运营公司|项目现场|现场)"
)
# 泛指子公司模式（"全资子公司"——真实公司名不会以"子公司"收尾）
COMPANY_SUB_PAT = re.compile(r"(全资|控股|参股|联营|合资|直接|间接)?子公司$")
COMPANY_CONTEXT_LINK_PAT = re.compile(
    r"^人[\u4e00-\u9fa5·]{1,6}系(?=[\u4e00-\u9fa5A-Za-z0-9（）()&]+(?:公司|集团|研究院|研究所|事务所))"
)
# 脏段特征：数字量词（"11 个公司"）
COMPANY_MEASURE_PAT = re.compile(r"\d+\s*个")
# 脏段特征：年月日混入命中（"已於二〇二四年八月十四日..."）
DATE_PAT = re.compile(
    r"[〇零一二三四五六七八九]{4}年|\d{4}年|年[〇零一二三四五六七八九\d]+月|月[〇零一二三四五六七八九\d]+日"
)

# 抽象名词（子串匹配即丢弃——公司/地址命中里出现这些词=分句切脏了）
ABSTRACT_TRAP = (
    "方案", "思路", "措施", "要点", "难点", "重点", "流程", "步骤", "环节",
    "途径", "方法", "手段", "方面", "角度", "层面", "原则", "依据", "情况",
    "问题", "意见", "建议", "结论", "背景", "口径", "专项", "里程", "路径", "纳入",
    "粘贴",  # "此处粘贴团队成员公司"——模板占位文本
    "适用",
)

# ADDRESS 专用
ADDRESS_BLACKLIST = {
    "地址", "联系地址", "通讯地址", "注册地址", "办公地址", "目的地", "终到站",
    "社区消防通道", "利用社区现有道路作为运输通道", "必要时由街道",
    "必要时邀请街道", "施工期间协助社区清理楼道", "进线由社区配电房专用回路",
    "重大事件同时报告属地街道", "保留面砖区域涂刷透明憎水剂两道",
    "既有建筑改造的第一道关口是弄",
}
# 行政区划（配道路后缀用："杭州市西湖区文三路"→留）
DISTRICT_PAT = re.compile(r"(省|市|区|县|镇|乡|村|街道|新区|开发区)")
# 门牌号（"27号/3栋/501室"→留）
NUMBER_PAT = re.compile(r"\d+\s*(号|栋|幢|楼|室|层|座|单元|号院)")
# 地址强后缀（以此收尾→留）
ADDRESS_STRONG_SUFFIX = (
    "大厦", "广场", "中心", "大道", "大街", "胡同", "弄", "桥", "机场",
    "园区", "工业园", "产业园", "软件园", "基地", "苑", "小区", "公寓",
)
# 道路名≠地址："XX高速公路/公路/高速专项"结尾一律不当地址
GENERIC_ROAD_PAT = re.compile(r"(高速公路?|高速专项|收费公路)$")
# 道路相关词出现在句中也不是地址（"涉及高速公路论证/先与主管税务机关…"）
# 注意：只用于 ADDRESS，不影响 COMPANY（晋冀高速有限责任公司 是真实公司）
GENERIC_ROAD_KEY_PAT = re.compile(r"高速|国道|省道|快速路")
# "路"结尾陷阱词："两条路/两条可选路/思路/出路/道路..."
ROAD_TRAP_PAT = re.compile(r"([一两二三四五几\d]+条.{0,4}(路|径)|思路|道路|路线|出路|路子|心路|财路|活路|可选路)$")
ROUTE_PAT = re.compile(r"[\u4e00-\u9fa5]{1,6}至[\u4e00-\u9fa5]{1,6}(?:路|公路|大道|街|巷)$")
GENERIC_ADDRESS_PAT = re.compile(
    r"利用|必要时|施工期间|保留|进线|重大事件|既有建筑|通道$|楼道$|回路$|关口$"
)
ADDRESS_SENTENCE_PAT = re.compile(
    r"^(?:以|根据|用于|禁止|穿越|如经查实|两处均为|某城区|本公司已完整阅读)|"
    r"(?:主干道|河道|雨水管|车道|道路)$"
)

# 全类别脏字符：真实公司名/地址不含括号、顿号、百分号
DIRTY_CHARS = ("（", "(", "、", "%")

# PERSON 合法形态
PERSON_CJK_PAT = re.compile(r"^[\u4e00-\u9fa5]{2,4}$")
PERSON_ETHNIC_PAT = re.compile(r"^[\u4e00-\u9fa5·]{2,10}$")
# PERSON 末尾序号（"路径一/路径二"——真人名极少以序号收尾）
PERSON_TAIL_NUM_PAT = re.compile(r"[一二三四五六七八九十\d]$")

# 模型会在数字串内部切碎片："23,000个"→"23"、"LC-004"→"004"、"低于45%"→"45"。
# 数值类与编号类实体必须带单位/百分号/字母前缀才算完整形态；裸数字一律不单独成实体。
NUMERIC_CATEGORIES = {
    "AMOUNT", "CONTRACT", "REG_CAPITAL", "AMOUNT_DEPOSIT",
    "RATIO_DERIVED", "RATIO_COST", "FINANCE_METRIC", "DATE",
    "CODE", "DOCNO", "CERT", "FINANCE", "ORGCODE",
}
BARE_NUMBER_PAT = re.compile(r"^[\d.,，]+$")
# 泛指主体带连词前缀（"如目标公司"）：剥掉连词后再查黑名单
GENERIC_LEAD_CHARS = "如若该本对向由与和及将等经"


# =====================================================================
# 校验规则
# =====================================================================
def _has_dirty_char(t: str) -> bool:
    return any(c in t for c in DIRTY_CHARS)


def _keep_person(t: str) -> bool:
    if not t:
        return False
    if t in COMMON_BLACKLIST or t in PERSON_BLACKLIST:
        return False
    if PERSON_TAIL_NUM_PAT.search(t):            # 路径一 / 路径二
        return False
    if PERSON_CJK_PAT.fullmatch(t):              # 2-4 个汉字
        return True
    if "·" in t and PERSON_ETHNIC_PAT.fullmatch(t):  # 少数民族姓名
        return True
    return False


def _followed_by_shi(text: str, hit: dict) -> bool:
    """人名紧跟「氏」的是「邓白氏」「张氏」这类机构简称/称谓，不是完整人名。

    例：「邓白氏编码：12-345-6789」模型会截断成人名「邓白」，
    精确黑名单（PERSON_BLACKLIST）匹配不到，需按上下文剔除。
    """
    end = hit.get("end")
    if not isinstance(end, int) or end >= len(text or ""):
        return False
    return text[end] == "氏"


def _valid_company_core(t: str) -> bool:
    """裁边后/原始公司名的硬校验（不含裁边逻辑）"""
    if not t or len(t) < 4:
        return False
    if t in COMMON_BLACKLIST or t in COMPANY_BLACKLIST:
        return False
    if _has_dirty_char(t) or " " in t:           # 脏字符 / 空格
        return False
    if COMPANY_CATEGORY_PAT.search(t):           # 电力能源类集团
        return False
    if COMPANY_SUB_PAT.search(t):                # 全资/控股子公司收尾
        return False
    if COMPANY_MEASURE_PAT.search(t):            # 11 个公司
        return False
    if re.fullmatch(r"[\u4e00-\u9fa5]有限公司", t):  # "曹有限公司"——单字壳名
        return False
    if re.fullmatch(r"[\u4e00-\u9fa5]{2,6}(?:部|中心)", t) and not t.endswith(("急救中心", "保健中心")):
        return False
    if DATE_PAT.search(t):                       # 混入年月日
        return False
    if any(w in t for w in ABSTRACT_TRAP):       # 抽象名词混入
        return False
    return any(t.endswith(s) for s in COMPANY_SUFFIX_ENDS)


def _trim_company(t: str) -> str | None:
    """剥掉引导动词/泛指前缀，返回裁边后的干净公司名；裁不动返回 None。

    例："完成后神佳米公司" → "神佳米公司"；
        "两家公司" 裁完剩 "公司"（<4 字）→ None（整条丢弃）。
    """
    for _ in range(8):                           # 最多剥 8 层，防死循环兜底
        for lead in COMPANY_JUNK_LEAD:           # 词表按长度无序，逐个试
            if t.startswith(lead) and len(t) > len(lead):
                t = t[len(lead):]
                break
        else:
            return t or None
    return None


def _keep_company(hit: dict) -> dict | None:
    """返回修正后的 hit（可能已裁边）或 None（丢弃）。

    关键次序：先查"是否以引导动词开头"——
      是 → 必须裁出干净实体（裁不出=整条丢弃，绝不放行脏段）；
      否 → 走原始硬校验。
    """
    t = (hit.get("text") or "").strip()
    if COMPANY_GENERIC_LEAD_PAT.match(t):
        return None
    if COMPANY_PHRASE_PAT.match(t):
        return None
    core = t.lstrip(GENERIC_LEAD_CHARS)
    if t in COMPANY_BLACKLIST or t in COMMON_BLACKLIST:
        return None
    if core != t and (core in COMPANY_BLACKLIST or core in COMMON_BLACKLIST):
        return None
    linked = COMPANY_CONTEXT_LINK_PAT.match(t)
    if linked:
        trimmed = t[linked.end():]
        if trimmed and _valid_company_core(trimmed):
            fixed = dict(hit)
            fixed["text"] = trimmed
            fixed["start"] = hit.get("start", 0) + linked.end()
            return fixed
    if any(t.startswith(lead) for lead in COMPANY_JUNK_LEAD):
        trimmed = _trim_company(t)
        if trimmed and _valid_company_core(trimmed):
            fixed = dict(hit)
            fixed["text"] = trimmed
            fixed["start"] = hit.get("start", 0) + (len(t) - len(trimmed))
            LOGGER.debug("NER 裁边修正: %s → %s", t, trimmed)
            return fixed
        return None
    return hit if _valid_company_core(t) else None


def _keep_address(t: str) -> bool:
    if not t or len(t) < 3:
        return False
    if t in COMMON_BLACKLIST or t in ADDRESS_BLACKLIST:
        return False
    if GENERIC_ADDRESS_PAT.search(t):
        return False
    if ADDRESS_SENTENCE_PAT.search(t):
        return False
    if _has_dirty_char(t):                       # 括号/顿号/%（脏分句）
        return False
    if any(w in t for w in ABSTRACT_TRAP):       # 思路/背景/口径/专项/里程/路径...
        return False
    if GENERIC_ROAD_PAT.search(t):               # 道路名不是地址（高速公路/公路）
        return False
    if GENERIC_ROAD_KEY_PAT.search(t):           # 句中出现 高速/国道/省道 → 方案语句
        return False
    if ROAD_TRAP_PAT.search(t):                  # 两条路/出路/路线...
        return False
    if ROUTE_PAT.search(t):                      # 神木至佳县路是路线描述
        return False
    if NUMBER_PAT.search(t):                     # 有门牌号 → 留
        return True
    if any(t.endswith(s) for s in ADDRESS_STRONG_SUFFIX):  # 大厦/广场/园区 → 留
        return True
    if DISTRICT_PAT.search(t) and t.endswith(("路", "街", "巷", "道")):
        return t[:-1] not in COMMON_BLACKLIST    # 区划+路名 → 留（"处理路"被常识词拦）
    return False


# =====================================================================
# 对外接口
# =====================================================================
def _is_number_fragment(hit: dict) -> bool:
    """数值类命中是否只是数字串碎片（裸数字一律丢弃）。"""
    if hit.get("category") not in NUMERIC_CATEGORIES:
        return False
    return bool(BARE_NUMBER_PAT.fullmatch((hit.get("text") or "").strip()))


def _ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


EMBEDDED_PAT = re.compile(r"^[A-Za-z0-9.,%％]+$")


def _is_embedded_fragment(text: str, hit: dict) -> bool:
    """命中是否被从更长的字母数字串里切开（"DN400"→"N400"、"2,000"→"000"）。

    只判断纯字母数字形态；带中文的命中不参与，避免误砍真实主体。
    """
    t = (hit.get("text") or "").strip()
    if not EMBEDDED_PAT.fullmatch(t):
        return False
    start, end = int(hit.get("start", -1)), int(hit.get("end", -1))
    if start < 0 or end > len(text):
        return False
    left = text[start - 1] if start else ""
    right = text[end] if end < len(text) else ""
    if left and _ascii_alnum(left):
        return True
    if right and _ascii_alnum(right):
        return True
    if (left and left in "%％") or (right and right in "%％"):
        return True
    if (left and left in "-_/－—") or (right and right in "-_/－—"):
        return True
    if left and left in ",，." and start >= 2 and text[start - 2].isdigit():
        return True
    if right and right in ",，." and end + 1 < len(text) and text[end + 1].isdigit():
        return True
    return False


def filter_hits(text: str, hits: list[dict]) -> list[dict]:
    """过滤 NER 命中。

    参数：
        text: 命中所来源的完整段落文本（用于上下文规则，如人名后接「氏」）
        hits: 后端输出，每条 {"start","end","category","text"}
    返回：
        通过校验的命中列表。COMPANY 命中可能已被裁边（start/text 同步修正）；
        未知类别不过滤、原样放行。
    """
    kept: list[dict] = []
    for hit in hits:
        cat = hit.get("category")
        t = (hit.get("text") or "").strip()
        if len(t) < 2:
            # 单字不构成完整实体（工作台账里的「路」「民」「目」等高频误报），全类别统一丢弃
            LOGGER.debug("NER 误报过滤: [%s] %s（单字）", cat, t)
            continue
        if _is_number_fragment(hit) or _is_embedded_fragment(text, hit):
            LOGGER.debug("NER 误报过滤: [%s] %s（数字碎片）", cat, t)
            continue
        if cat == "COMPANY":
            fixed = _keep_company(hit)
            if fixed is None:
                LOGGER.debug("NER 误报过滤: [%s] %s", cat, t)
            else:
                if fixed["text"] != t:
                    LOGGER.debug("NER 裁边修正: %s → %s", t, fixed["text"])
                kept.append(fixed)
            continue
        checker = {"PERSON": _keep_person, "ADDRESS": _keep_address}.get(cat)
        keep = checker is None or checker(t)
        if keep and cat == "PERSON" and _followed_by_shi(text, hit):
            keep = False
        if keep:
            kept.append(hit)
        else:
            LOGGER.debug("NER 误报过滤: [%s] %s", cat, t)
    dropped = len(hits) - len(kept)
    if dropped:
        LOGGER.info("NER 过滤层: %d 条命中，过滤/修正 %d 条", len(hits), dropped)
    return kept
