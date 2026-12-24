# -*- coding: utf-8 -*-
"""NER 误报过滤层 v2 回归测试 —— 两轮真实标书误报全量当基准。

运行：python test_ner_filters.py   （纯 Python，无需安装任何依赖）
预期：全部 PASS。

基准线：
    第一轮（2026-11-20）真实标书误报 9 例 → 全过滤
    第二轮（2026-11-23）真实标书误报 33 例 → 全过滤或裁边修正
    真实体样例 10 例 → 全保留（防误杀退化）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import ner_backend
import ner_filters
from ner_filters import filter_hits

FAILED = []


def run_case(name, category, text, expect_keep):
    hit = {"start": 10, "end": 10 + len(text), "category": category, "text": text}
    kept = filter_hits("", [hit])
    ok = bool(kept) == expect_keep
    if not ok:
        FAILED.append(name)
    mark = "PASS" if ok else "FAIL"
    action = "保留" if expect_keep else "过滤"
    print(f"[{mark}] {name}: [{category}]「{text}」 预期{action}")


def run_trim_case(name, raw, expect_trimmed):
    """裁边用例：命中被保留，但文本被剥成干净实体、start 同步右移"""
    hit = {"start": 10, "end": 10 + len(raw), "category": "COMPANY", "text": raw}
    kept = filter_hits("", [hit])
    ok = len(kept) == 1 and kept[0]["text"] == expect_trimmed \
        and kept[0]["start"] == 10 + (len(raw) - len(expect_trimmed))
    if not ok:
        FAILED.append(name)
        print(f"[FAIL] {name}: 「{raw}」→ {kept}")
    else:
        print(f"[PASS] {name}: 「{raw}」→ 裁边保留「{expect_trimmed}」")


def run_context_case(name, text, span, expect_keep):
    """上下文用例：命中位置取自真实段落，验证依赖前后文的过滤规则"""
    idx = text.find(span)
    hit = {"start": idx, "end": idx + len(span), "category": "PERSON", "text": span}
    kept = filter_hits(text, [hit])
    ok = bool(kept) == expect_keep
    if not ok:
        FAILED.append(name)
    mark = "PASS" if ok else "FAIL"
    action = "保留" if expect_keep else "过滤"
    print(f"[{mark}] {name}: 「{span}」在「{text}」中 预期{action}")


print("=== 第一轮基准（9 例误报，全过滤）===")
run_case("R1-1", "PERSON", "周末", False)
run_case("R1-2", "PERSON", "印花税", False)
run_case("R1-3", "PERSON", "万元", False)
run_case("R1-4", "COMPANY", "纳入集团", False)
run_case("R1-5", "COMPANY", "电力集团", False)
run_case("R1-6", "COMPANY", "电力能源类集团", False)
run_case("R1-7", "ADDRESS", "处理路", False)
run_case("R1-8", "ADDRESS", "应对思路", False)
run_case("R1-9", "ADDRESS", "并在方案中给出合规的处理路", False)

print("=== 第二轮基准一：人名误报（8 例，全过滤）===")
run_case("R2-P1", "PERSON", "计取", False)
run_case("R2-P2", "PERSON", "万元", False)
run_case("R2-P3", "PERSON", "印花税", False)
run_case("R2-P4", "PERSON", "封面", False)
run_case("R2-P5", "PERSON", "解除", False)
run_case("R2-P6", "PERSON", "路径一", False)
run_case("R2-P7", "PERSON", "路径二", False)
run_case("R2-P8", "PERSON", "顾问", False)

print("=== 第二轮基准二：公司误报（16 例，过滤或裁边）===")
run_case("R2-C1", "COMPANY", "全资子公司", False)
run_case("R2-C2", "COMPANY", "关联公司", False)
run_case("R2-C3", "COMPANY", "同一控制下全资子公司", False)
run_case("R2-C4", "COMPANY", "两家公司", False)
run_case("R2-C5", "COMPANY", "两家同属招商中铁 100% 直接控制的全资子公司", False)
run_case("R2-C6", "COMPANY", "基于两公司", False)
run_trim_case("R2-C7", "完成后神佳米公司", "神佳米公司")
run_trim_case("R2-C8", "完成神佳米公司", "神佳米公司")
run_case("R2-C9", "COMPANY", "已於二〇二四年八月十四日十六时三十分通过招商局集团", False)
run_case("R2-C10", "COMPANY", "截图须显示事务所", False)
run_case("R2-C11", "COMPANY", "承接公司", False)
run_case("R2-C12", "COMPANY", "至少完成过 11 个公司", False)
run_trim_case("R2-C13", "需要榆林公司", "榆林公司")
run_trim_case("R2-C14", "参加榆神公司", "榆神公司")
run_trim_case("R2-C15", "即时服务榆神公司", "榆神公司")
run_trim_case("R2-C16", "尚未准备至神佳米公司", "神佳米公司")

print("=== 第二轮基准三：地址误报（18 例，全过滤）===")
run_case("R2-A1", "ADDRESS", "准确把握项目思路", False)
run_case("R2-A2", "ADDRESS", "把握与特殊性税务处理两条路", False)
run_case("R2-A3", "ADDRESS", "同处陕西高速公路", False)
run_case("R2-A4", "ADDRESS", "吸收合并思路", False)
run_case("R2-A5", "ADDRESS", "吸收合并背景", False)
run_case("R2-A6", "ADDRESS", "对本项目的思路", False)
run_case("R2-A7", "ADDRESS", "并非简单具备高速路口径", False)
run_case("R2-A8", "ADDRESS", "并单换具备高速公路", False)
run_case("R2-A9", "ADDRESS", "序号 8 为高速公路", False)
run_case("R2-A10", "ADDRESS", "我方未被纳入招商局公路", False)
run_case("R2-A11", "ADDRESS", "方案设计中可形成两种企业所得税", False)
run_case("R2-A12", "ADDRESS", "晋冀高速路、晋冀高速有限责任公司吸收合并晋路", False)
run_case("R2-A13", "ADDRESS", "晋冀高速吸收合并路", False)
run_case("R2-A14", "ADDRESS", "正是判断税务处理思路", False)
run_case("R2-A15", "ADDRESS", "涉及高速公路", False)
run_case("R2-A16", "ADDRESS", "免费高速专项", False)
run_case("R2-A17", "ADDRESS", "里程与关键路径", False)
run_case("R2-A18", "ADDRESS", "陕西榆神高速公路（采购已书面告知）", False)

print("=== 第三轮基准（2026-11-23 新增误报，全过滤）===")
run_case("R3-C17", "COMPANY", "此处粘贴团队成员公司", False)
run_case("R3-C18", "COMPANY", "曹有限公司", False)
run_case("R3-C19", "COMPANY", "下属公司", False)
run_case("R3-C20", "COMPANY", "已于二〇二四年八月十四日十六时三十分通过招商局集团", False)
run_case("R3-A19", "ADDRESS", "先与主管税务机关就适用路径", False)
run_case("R3-A20", "ADDRESS", "本项目在企业所得税上存在两条可选路", False)
run_case("R3-A21", "ADDRESS", "与企业所得税处理思路", False)
run_case("R3-A22", "ADDRESS", "涉及高速公路论证", False)

print("=== 第四轮基准（规则层同步误报，过滤或裁边）===")
run_case("R4-P1", "PERSON", "金额页", False)
run_case("R4-C1", "COMPANY", "主持公司", False)
run_trim_case("R4-C2", "合同签订日至神佳米公司", "神佳米公司")
run_case("R4-C3", "COMPANY", "有限责任公司", False)
run_case("R4-C4", "COMPANY", "下属公司", False)
run_case("R4-C5", "COMPANY", "税务师事务所", False)
# 2026-11-27：某某某×N 为文档自带化名占位符，无真实敏感信息可脱敏，预期改为过滤。
# 旧预期「裁边保留某某串」依赖 11-26 旧版过滤层的占位符放行分支，现版硬校验已无此分支。
run_case("R4-C6", "COMPANY", "人陈立恒系某某某某某某某某某某某某某某", False)
run_trim_case("R4-C7", "列入招商局公路网络科技控股有限公司", "招商局公路网络科技控股有限公司")
run_trim_case("R4-C8", "前准备至神佳米公司", "神佳米公司")
run_trim_case("R4-C9", "即同时服务榆神公司", "榆神公司")
run_trim_case("R4-C10", "名义参加榆神公司", "榆神公司")
run_case("R4-A1", "ADDRESS", "先与主管区县税务机关就适用路", False)
run_case("R4-A2", "ADDRESS", "负责神木至佳县路", False)

print("=== 正例基准（10 例真实体，全保留）===")
run_case("OK-1", "PERSON", "张伟", True)
run_case("OK-2", "PERSON", "欧阳文山", True)
run_case("OK-3", "PERSON", "阿依古丽·买买提", True)
run_case("OK-4", "COMPANY", "华信科技有限公司", True)
run_case("OK-5", "COMPANY", "中建三局集团有限公司", True)
run_case("OK-6", "COMPANY", "晋冀高速有限责任公司", True)
run_case("OK-7", "COMPANY", "招商局集团", True)
run_case("OK-8", "ADDRESS", "北京市海淀区中关村大街27号", True)
run_case("OK-9", "ADDRESS", "杭州市西湖区文三路", True)
run_case("OK-10", "ADDRESS", "西安市雁塔区小寨西路7号", True)

print("=== 第五轮基准（2026-11-27 新增误报，全过滤）===")
run_case("R5-P1", "PERSON", "空鼓", False)
run_case("R5-P2", "PERSON", "成因", False)
run_case("R5-P3", "PERSON", "总厚", False)
run_case("R5-P4", "PERSON", "次梁", False)
run_case("R5-P5", "PERSON", "每栋", False)
run_case("R5-P6", "PERSON", "楼门长", False)
run_case("R5-C1", "COMPANY", "燃气公司", False)
run_case("R5-C2", "COMPANY", "供水公司", False)
run_case("R5-C3", "COMPANY", "供电公司", False)
run_case("R5-C4", "COMPANY", "物业公司", False)
run_case("R5-C5", "COMPANY", "报告公司", False)
run_case("R5-C6", "COMPANY", "低于建筑业上市公司", False)
run_case("R5-A1", "ADDRESS", "社区消防通道", False)
run_case("R5-A2", "ADDRESS", "利用社区现有道路作为运输通道", False)
run_case("R5-A3", "ADDRESS", "必要时由街道", False)
run_case("R5-A4", "ADDRESS", "施工期间协助社区清理楼道", False)
run_case("R5-A5", "ADDRESS", "保留面砖区域涂刷透明憎水剂两道", False)
run_case("R5-A6", "ADDRESS", "进线由社区配电房专用回路", False)
run_case("R5-A7", "ADDRESS", "重大事件同时报告属地街道", False)
run_case("R5-A8", "ADDRESS", "既有建筑改造的第一道关口是弄", False)

print("=== 第六轮基准（数据中心运维新增误报，全过滤）===")
run_case("R6-C1", "COMPANY", "UPS厂", False)
run_case("R6-C2", "COMPANY", "大修按厂", False)
run_case("R6-C3", "COMPANY", "UPS厂家", False)
run_case("R6-C4", "COMPANY", "大修按厂家", False)
run_case("R6-P1", "PERSON", "司仓", False)
run_case("R6-P2", "PERSON", "季保", False)
run_case("R6-P3", "PERSON", "柴发章", False)
run_case("R6-P4", "PERSON", "雷季", False)

print("=== 第七轮基准（2026-12-22 门禁失败：人名截断，上下文过滤）===")
run_context_case("R7-P1", "邓白氏编码：12-345-6789", "邓白", False)
run_context_case("R7-P2", "由邓白签署本合同。", "邓白", True)

print("=== 接线测试：ner_backend.detect() 是否经过过滤层 ===")
saved_backend, saved_flag = ner_backend._BACKEND, ner_backend._BACKEND_LOADED


class _FakeBackend:
    name = "fake"

    def detect(self, _text):
        return [
            {"start": 0, "end": 2, "category": "PERSON", "text": "周末"},
            {"start": 3, "end": 9, "category": "COMPANY", "text": "华信科技"},
        ]


try:
    ner_backend._BACKEND = _FakeBackend()
    ner_backend._BACKEND_LOADED = True
    out = ner_backend.detect("周末 华信科技")
    texts = [h["text"] for h in out]
    ok = "周末" not in texts and "华信科技" in texts
    if not ok:
        FAILED.append("接线测试")
    print(f"[{'PASS' if ok else 'FAIL'}] detect() 输出={texts}（周末被滤掉、华信科技保留）")
finally:
    ner_backend._BACKEND, ner_backend._BACKEND_LOADED = saved_backend, saved_flag

print("=" * 40)
if FAILED:
    print(f"结果：{len(FAILED)} 例失败 → {FAILED}")
    sys.exit(1)
print("结果：全部通过 ✅")
