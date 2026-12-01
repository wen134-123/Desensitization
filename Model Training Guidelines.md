# NER 识别率 95% 达标规划 · 操作手册（v2）

> 2026-11-27 起草 v1，同日升级 v2：四个修法补丁全文收录 + 全阶段拆成可勾选的逐步操作。
> 行号锚对应你仓库 `Desensitization` HEAD `2943437` 的 `redactor.py` / `ner_filters.py`。
> 用法：每完成一步勾一个 `[x]`；三关命令（§3）每阶段收尾必跑。

---

## §0 目标口径（先锁数字再动手）

| 编号 | 指标 | 定义 | 目标 |
|---|---|---|---|
| K1 | 漏报红线 | 应脱敏实体未进「脱敏结果∪复核清单」的比例 | **≤2%** |
| K2 | 自动脱敏精度 | 进正文的脱敏项中正确的比例 | **≥95%** |
| K3 | NER 三类 F1 | COMPANY/PERSON/ADDRESS 体检集 F1 | **≥95%**（ADDRESS 待定 ≥90%，见 §7-D2） |
| K4 | 强形态类精度 | 电话/身份证/银行卡/邮箱 | **≥99%** |
| K5 | 复核量 | 每份复核清单条数 / 真阳性占比 | **≤25 条 / ≥60%** |

度量基准 = §2 阶段二产出的体检集（35~40 份跨领域标书），不用 golden_real.jsonl（14 条是冒烟级）。
本期不含：扫描件/PDF 图片标书（OCR 另立项）。

---

## §1 现状基线（2026-11-27 市政标书 dry-run 实测）

| 类别 | 误报 | 误报源层 | 根因 |
|---|---|---|---|
| 人名 | **148** | 规则层 `NAME_STANDALONE_RE` | 姓氏表+分隔符启发式被工程清单词打穿 |
| 电话 | **47** | 规则层 `LANDLINE_RE` | 4 位区号无分隔直连，吃掉清单编码 |
| 公司 | ~35 | 规则+智能层 | 后缀表「部/中心」太宽 |
| 地址 | ~4 | 规则层 | 弱词表；「滨江大道道」双字待查 |

**正向不倒退检查清单（每次改动收尾必逐项确认还在）**：
华筑建工集团有限公司×11、滨河新区建设投资集团、清河县污水处理厂、京辉照明、中鼎国际招标、建行丰台支行、赵振华/林卫东/周世昌/许嘉禾、滨河新区南环路、丰台区详细地址。

---

## §2 阶段规划总览（六阶段，~15 个工作日）

| 阶段 | 内容 | 工期 | 验收硬指标 |
|---|---|---|---|
| 一 | 四件套修复（补丁全文见 §4） | D1~D2 | 市政标书：人名误报 ≤10、电话仅真电话、部门名=0，正向清单全在 |
| 二 | 跨领域体检基准集 | D3~D6 | 一键出 8 领域×5 指标表 |
| 三 | 置信分级+双通道架构 | D6~D8 | 规则层误报不再进正文（K5 达标） |
| 四 | 领域词自动冷启动 | D9~D10 | 盲测新标书人名误报 ≤5，零手工加词 |
| 五 | v6 模型多领域训练 | D10~D14 | K3 达标 + golden_real 不倒退 + gate 全绿 |
| 六 | 门槛固化发版 | D15 | K1~K5 全达标 |

---

## §3 三关验证命令（每阶段收尾固定跑，全过才算有效改动）

```bash
# 关1：过滤层回归（必须全绿）
python test_ner_filters.py

# 关2：发布门禁 11 项（必须全 PASS）
python tools/release_gate.py

# 关3：市政标书体检（dry-run 统计）
python redactor.py redact "华筑建工-投标文件（滨河南环路市政工程）.docx" --ner --dry-run --out-dir /tmp/r2 > /tmp/r2.log
grep -E "^\s+\[" /tmp/r2.log | awk -F']' '{print $1"]"}' | sort | uniq -c | sort -rn
```

每轮分数记入 `docs/AUDIT_HISTORY.md`：日期 / 改动摘要 / K1~K5 / 分领域表。

---

## §4 阶段一：四件套修复（今天就能动手，补丁全文）

### 4.1 修法一（P0）：独立姓氏命中改「双通道表决」——杀 148 个人名误报

- [ ] **步骤 1**：打开 `redactor.py`，定位第 ~767 行（`for m in NAME_STANDALONE_RE.finditer(text)` 段）

改前：
```python
for m in NAME_STANDALONE_RE.finditer(text):
    name = m.group(1)
    if _person_ok(name, require_surname=True):
        add(m.start(1), m.end(1), "PERSON", "规则")
```

- [ ] **步骤 2**：改为「先攒候选、不输出」：
```python
standalone_person: list[tuple[int, int]] = []
for m in NAME_STANDALONE_RE.finditer(text):
    name = m.group(1)
    if _person_ok(name, require_surname=True):
        standalone_person.append((m.start(1), m.end(1)))
```

- [ ] **步骤 3**：在智能层。定位 `if use_smart:` 分支，让 `ner_backend.detect()` 的**原始返回**在该分支可访问（raw 未筛 `_person_ok` 的那份），跑完 `ner_hits` 后补表决输出：
```python
for start, end in standalone_person:
    if any(h["category"] == "PERSON" and h["start"] < end and h["end"] > start
           for h in raw_ner_hits):        # detect() 原始返回，过 _person_ok 筛之前那份
        add(start, end, "PERSON", "规则")
```
要点：表决必须用**原始返回**——`ner_hits()` 内部已用 `_person_ok` 筛过一遍，用筛后的列表会漏掉被本地校验误杀的真名。

- [ ] **步骤 4**：确认 ROLE_RE（`项目经理：赵振华` 那段）**没有动**——它 precision 高，保持直通。

- [ ] **步骤 5**：跑 §3 三关。验收：人名唯一误报 148→≤10（只剩真名）；水泥/管道/成新/施工员/高程/公里全部消失；赵振华/林卫东/周世昌/许嘉禾仍在。

取舍说明：这等于放弃「姓氏独立命中」的独立召回换精度。保守备选：表决不通过的命中不丢弃，降级输出为「低置信待复核」（阶段三会正式做分级，此步可先直改）。

### 4.2 修法二（P1）：LANDLINE_RE 拆两条——杀 47 个电话误报

- [ ] **步骤 1**：`redactor.py` 第 306~309 行。误报根源：`0\d{2,3}[-]?…` 允许 4 位区号无分隔直连，清单编码 `040101001001` 被切成「区号 0401+号码 01001001」。

- [ ] **步骤 2**：整段替换为：
```python
LANDLINE_RE = re.compile(
    r"(?<!\d)(?:0\d{2}\d{7,8}(?:[-－—]\d{1,6})?"        # 3位区号才允许无分隔直连
    r"|0\d{2,3}[-－—]\d{7,8}(?:[-－—]\d{1,6})?"          # 带 - 的照旧，3/4位区号都行
    r"|400[-－—]?\d{3}[-－—]?\d{4}|800[-－—]?\d{3}[-－—]?\d{4})(?!\d)")
```

- [ ] **步骤 3**：快速自验（不跑全量也能先验）：
```bash
python3 -c "
import re; s=open('redactor.py',encoding='utf-8').read()
ns={}; exec(compile([__import__('ast').FunctionDef] if False else [],'','exec'),ns)
"
# 或直接交互验证：
python3 -c "
from redactor import LANDLINE_RE
print(LANDLINE_RE.findall('040101001001'))       # 期望 []
print(bool(LANDLINE_RE.search('0411-88888888'))) # 期望 True
print(bool(LANDLINE_RE.search('01088888888')))   # 期望 True
"
```

- [ ] **步骤 4**：跑 §3 三关。验收：电话唯一误报 47→仅剩真电话；`040101001001` 类清单编码 0 命中。

### 4.3 修法三（P2）：两处后缀表收紧——杀部门名误报

- [ ] **步骤 1**：`redactor.py` 第 389~394 行 `COMPANY_SUFFIXES`：删掉 `"中心"`（管道中心/支座中心/预埋件中心/墩柱中心/复核中心全部来自它）。`"厂"` **保留**（清河县污水处理厂是真实体）。
- [ ] **步骤 2**：`ner_filters.py` 第 88 行起 `COMPANY_SUFFIX_ENDS`：删掉 `"部"` 和 `"中心"`。真实公司名几乎都有「有限公司/集团/支行」等更长后缀兜底，OK 正例基准不受影响。
- [ ] **步骤 3**：`FILTER_VERSION` 加 1。
- [ ] **步骤 4**（可选加固）：`_valid_company_core` 里加兜底：
```python
if re.fullmatch(r"[\u4e00-\u9fa5]{2,6}(?:部|中心)", t):
    return None
```
- [ ] **步骤 5**：跑 §3 三关。验收：部门名类误报=0；test_ner_filters.py 的 OK 正例（中建三局集团有限公司/招商局集团/晋冀高速有限责任公司）全绿。

### 4.4 修法四（P3）：小尾巴

- [ ] **步骤 1**：`redactor.py` 第 438 行起 `PERSON_STOP`：追加 `"马歇尔", "成孔"`（马歇尔=道路工程 Marshall 试验 ×4；成孔=钻孔术语 ×3）。
- [ ] **步骤 2**：「临江市滨江大道**道**」双字排查：
```bash
python3 -c "
import docx, re
d = docx.Document('华筑建工-投标文件（滨河南环路市政工程）.docx')
for p in d.paragraphs:
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                s = c.text
                if '滨江大道' in s:
                    i = s.find('滨江大道'); print(repr(s[max(0,i-10):i+15]))
" | sort -u | head
```
若原文就是「大道道」→ 记为文档噪声不管；若原文单「道」而报告双「道」→ 裁边/拼接 bug，记 TODO 并贴我定位。

### 4.5 阶段一收尾

- [ ] 三关全过 + §1 正向不倒退清单逐项确认。
- [ ] 把改后统计表贴我核对误杀。
- [ ] git commit（建议分开提交：修法一/二三/四各一个 commit，方便回滚）。

---

## §5 阶段二：跨领域体检基准集（D3~D6）

### 5.1 采集

- [ ] 8 领域 × 4~5 份 ≈ **35~40 份**，.docx 优先：

| 领域 | 检索关键词（中国政府采购网/省公共资源交易中心） |
|---|---|
| 市政/房建 | 「市政工程 中标公告 doc」「施工招标 doc」 |
| 电力能源 | 「电力工程 中标结果」 |
| 水利 | 「水利工程 招标文件」 |
| IT 采购 | 「信息化 采购 招标」 |
| 勘察设计 | 「勘察设计 中标公告」 |
| 监理 | 「监理 招标 中标」 |
| 货物采购 | 「货物类 采购 中标」 |
| 财税服务（对照老领域） | 「会计师 服务机构 采购」 |

- [ ] 存放：`eval/audit_bench/docs/<领域>/<编号>.docx`；登记 `bench_manifest.jsonl`（doc_id/领域/来源 URL/文件名）。
- [ ] 质量门槛：python-docx 能抽出正文且表格不塌（抽取失败的样本淘汰，失败率单独记录为已知边界 R3）。

### 5.2 抽检标注（每份 ~10 分钟，不全文标注）

- [ ] 误报抽检：跑 `redact --dry-run` → 导出命中 → 逐条标 `TP/FP`。
- [ ] 漏报抽检：人工通读 2~3 页正文，标出应脱敏实体 → 与管道命中做差集记 `FN`。
- [ ] 标注文件：`eval/audit_bench/audit_labels/<doc_id>.jsonl`，每行：
```json
{"value": "滨河新区南环路", "category": "ADDRESS", "verdict": "TP", "note": ""}
```
- [ ] **入库前虚构化**：value 里真实公司/人名/地址按黄金集规则替换为虚构值，防止真实实体进 git。
- [ ] 每领域留 **1 份盲测**永不参与调参（防自标自测的自我循环，R1）。

### 5.3 体检脚本 `tools/eval_audit.py`

- [ ] 输入：`audit_labels/*.jsonl`；输出：markdown 报告——8 领域 × {K1~K5 + 三类 P/R/F1}。
- [ ] 验收命令：`python tools/eval_audit.py` 一键全量；市政基线数字落表。
- [ ] 收尾：分数写入 `docs/AUDIT_HISTORY.md`。

---

## §6 阶段三~五（操作要点）

### 阶段三：置信分级 + 双通道架构（D6~D8）

- [ ] 命中三档：**高置信**（强形态正则 ∪ 规则+NER 双确认 ∪ 角色词锚定）→ 直接脱敏；**中置信**（单通道命中）→ 复核清单**不进正文**；**低置信**（PERSON_STOP/领域白名单命中）→ 丢弃。
- [ ] 落点：`redactor.py` 的 `add()` 流程加 `confidence` 参数；报告 schema 加 `confidence: high|medium`（数据格式锁 v1 → v1.1，向后兼容）。
- [ ] 修法一的 `standalone_person` 表决输出改接分级：通过→高置信直脱，未通过→中置信复核（替换阶段一的临时直改）。
- [ ] 验收：市政标书重跑——正文人名误报 ≤10、复核清单 ≤25 条且真名在列（K5）。

### 阶段四：领域词自动冷启动（D9~D10）

- [ ] 预处理加一步（`redactor.py` 进入识别前）：
```python
import jieba
from collections import Counter
words = Counter()
for seg in jieba.cut(text):
    if re.fullmatch(r"[\u4e00-\u9fa5]{2,4}", seg):
        words[seg] += 1
doc_vocab = {w for w, c in words.items() if c >= 5}   # 阈值可调
```
- [ ] `doc_vocab` 只进**本文档临时白名单**（不写盘、不污染全局）；PERSON/COMPANY 候选先查它再放行。
- [ ] 可选进阶：通用语料词频对比，本文档显著高频词=领域词确认信号。
- [ ] 验收：留作盲测的新领域标书实跑，人名误报 ≤5 且零手工加词。

### 阶段五：v6 模型多领域训练（D10~D14）

- [ ] 数据配比：8 领域 × 1500~2500 句合成（总 ~1.6 万句）+ 老领域（财税/高速）模板占比 **≥30% 防倒退**（R4）。
- [ ] 每领域喂 50~100 个真实感实体+领域词给合成器（市政：桩基/墩柱/预埋件/监理单位…）。
- [ ] 错误案例回流：体检集每轮 FP/FN 判例改写进训练集。
- [ ] 训练（Mac）：`train_ner_from_feedback.py`，~2 万句估 35~40 分钟/轮，迭代 3~4 轮。
- [ ] 三关评测：体检集 K3 达标 + golden_real.jsonl 不倒退 + release_gate 全绿。
- [ ] 升版：candidate → 烟测（万元/印花税/计取/纳入集团/处理路老误报词）→ `models/ner` 正式 v6。

---

## §7 风险与决策点

**风险**：
| 编号 | 风险 | 应对 |
|---|---|---|
| R1 | 自标自测自我循环 | 漏报抽检独立于管道；每领域留 1 份盲测 |
| R2 | ADDRESS 95% 撞天花板 | 放宽 90%+复核兜底（D2），地址类全进复核 |
| R3 | docx 抽取质量（嵌套表格/文本框） | 采集时淘汰差样本；失败率记为已知边界 |
| R4 | v6 老领域倒退 | 老模板 ≥30%；三关含 golden_real |
| R5 | 双通道压召回 | 中置信进复核不丢弃；ROLE_RE 直通保底 |

**待你修正的决策点**（改完发回）：
- D1 · K2 口径：95% 定义在「自动脱敏精度」，还是「含复核的综合 F1」？
- D2 · ADDRESS：接受 90%+复核兜底，还是必须 95%（工期 +3~5 天且不保证）？
- D3 · 复核清单 UI：webapp 现状？中置信「不进正文」依赖它。
- D4 · 标注预算：40 份 × 10 分钟 ≈ 7 小时，能接受？否则砍到 25 份（4 领域）。
- D5 · 抓标书：手点下载 vs 采集脚本（脚本要处理反爬，约半天）？
- D6 · v6 训练预算：35~40 分钟/轮 × 3~4 轮，可接受？
- D7 · 「滨江大道道」：我排查还是你排查？

**时间表**：D4 体检集建成基线落表 → D7 四件套+架构完成 → D10 冷启动盲测 ≤5 → D14 v6 过三关 → D15 K1~K5 全达标。
