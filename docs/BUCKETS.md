# 脱敏类别桶清单（30 类）

> 快照日期：2026-12-25（核对至模型 `v-TR-20261224-218452`）
> **版本与桶集合以 `models/ner/model_meta.json` 的 `version` / `trained_categories` 为准**；本文只是它的镜像。重训后若桶集合有增减，需同步本表并在发版 checklist 里打勾。
> 适用引擎：`redactor.py` 规则层 + `models/ner` 模型层（`labels.json`）

本文是"桶名 ↔ 中文名 ↔ 样例"的唯一对照表。样例均为 `redactor.detect()` 实测命中结果，可直接复制到评测集或反馈样本里复现。

## 一、口径来源

| 事实 | 出处 |
|---|---|
| 桶名的唯一定义 | [redactor.py](../redactor.py#L71-L102) `CATEGORIES` |
| 桶顺序（UI 与统计口径） | `CAT_ORDER = list(CATEGORIES)`，即本文表格行序 |
| 低敏桶及其档位豁免 | `CATEGORY_POLICIES`：`DATE` / `BANK_BRANCH` / `PUBLIC_PLACE` |
| 中文别名 → 桶名 | `ZH2EN`、`parse_category()` |
| 模型标签名 | `models/ner/labels.json`，按 `B-M- E-S-<桶名>` 展开（30×4+1=121 条） |
| 模型标签别名 | [ner_backend.py](../ner_backend.py#L42-L50) `LABEL_MAP`：`ORGANIZATION→COMPANY`、`LOCATION→ADDRESS`，以及 MSRA/BIO 旧标签 |

## 二、桶与样例

| 桶名（类别键） | 中文名 | 脱敏信息样例 | 实测命中 |
|---|---|---|---|
| `COMPANY` | 公司/单位 | 云启建设工程有限公司 | high |
| `PERSON` | 人名 | 法定代表人：林知夏 | high |
| `PHONE` | 电话 | 联系电话 010-6388 5522 | high |
| `IDCARD` | 身份证 | 身份证号码 110106 1969 0225 3517 | high |
| `BANK` | 银行卡/账号 | 开户账号 1100 0106 2000 5300 8811 | medium |
| `EMAIL` | 邮箱 | 邮箱 zhang.san@yunqi.com | high |
| `ADDRESS` | 地址 | 注册地址：江州市云台路18号3号楼501室 | high |
| `AMOUNT` | 报价/金额 | 年度服务费（含税）3,948,000 | medium |
| `CONTRACT` | 合同额 | 合同额（万元）3,980 | medium |
| `RATIO_DERIVED` | 报价派生比例 | 下浮率6.0% | medium |
| `RATIO_COST` | 构成占比 | 占比:6.2% | medium |
| `FINANCE_METRIC` | 财务指标 | 资产负债率38.6% | medium |
| `REG_CAPITAL` | 注册资本 | 注册资本 5,000 万元 | high |
| `AMOUNT_DEPOSIT` | 保证金 | 保证金 50,000元 | high |
| `MATERIAL_SPEC` | 材料规格 | 规格型号：HDPE100 | high |
| `GOV_UNIT` | 机关单位 | 河阳市公安局交通警察支队 | high |
| `PUBLIC_PLACE` | 路口/公共地名 | 黄河路-酒厂路 | high |
| `CODE` | 项目代号 | 招标编号 LC-SW-2026-021 | high |
| `CREDITCODE` | 信用代码 | 统一社会信用代码：91110106700258431K | medium |
| `IDENTITY` | 护照/年龄 | 护照E12345678 | high |
| `CONTACT` | 邮编/网址/社交 | 邮编：213300 | high |
| `ORGCODE` | 机构编码 | 邓白氏编码 12-345-6789 | high |
| `DOCNO` | 文书/业务编号 | （2026）云民初字第0123号 | high |
| `PROJECTNAME` | 项目名称 | 项目名称：临江政务服务平台项目 | high |
| `FINANCE` | 证券/票据 | 发票号码 320225113088 | high |
| `CERT` | 证照编号 | 资质证书编号 D111006745 | high |
| `VEHICLE` | 车辆标识 | 车牌号 京A12345 | high |
| `DATE` | 日期 | 2026年12月18日 | high |
| `BRAND` | 产品/品牌 | 品牌名称：东风天锦 | high |
| `BANK_BRANCH` | 银行分支机构 | 开户银行：招商银行北京建国路支行。 | high |

## 三、按语义分组的归类

- **主体类**：`COMPANY`、`GOV_UNIT`、`PERSON`、`BANK_BRANCH`、`PROJECTNAME`、`PUBLIC_PLACE`
- **联系与位置类**：`PHONE`、`EMAIL`、`ADDRESS`、`CONTACT`
- **证件与编号类**：`IDCARD`、`CREDITCODE`、`CERT`、`ORGCODE`、`DOCNO`、`CODE`、`FINANCE`、`IDENTITY`、`VEHICLE`、`BANK`
- **金额与比率类**：`AMOUNT`、`CONTRACT`、`AMOUNT_DEPOSIT`、`REG_CAPITAL`、`RATIO_DERIVED`、`RATIO_COST`、`FINANCE_METRIC`
- **其他**：`MATERIAL_SPEC`、`BRAND`、`DATE`

比率三桶按左侧科目名锚点分桶（`RATIO_ANCHOR_TABLE`）：资产负债率/研发投入占比/节约率 → `FINANCE_METRIC`；下浮率/占控制价/占限价/执行率 → `RATIO_DERIVED`；支出/成本/来源占比 → `RATIO_COST`；无锚点百分比回退 `AMOUNT`。

### 编号前缀路由（ORGCODE / DOCNO / CODE）

`redactor.PREFIX_ROUTE_TABLE` 按正则前缀定桶，顺序即优先级；未命中前缀时用字符集/长度兜底（≥2 个 ASCII 字母 + ≥3 个数字，且长度 ≥8 或含分隔段）。兜底命中的编号运行期**保守遮蔽为 CODE**，置信度降为中置信并标记 `route=unmatched`，进入人工复核队列（先遮后核），复核确认后再回流训练标签。

| 前缀 | 桶 |
|---|---|
| `JG-` | `ORGCODE`（机构编码） |
| `MA…-…` | `ORGCODE`（组织机构代码） |
| `SLSB- / JSQ- / LCFA- / PGBG- / CLHT- / TZHG- / DAGL-` | `DOCNO`（文书/业务编号） |
| `ZK- / PW- / BH-` | `CODE`（项目代号） |

字段标签语义明确时（机构编码/组织机构代码、文书/业务编号、项目代号/项目编号）按标签兜底路由，不受前缀缺失影响。回放工具：`tools/code_route_replay.py`；1430 台账结果见 [CODE_ROUTE_REPLAY_1430.md](CODE_ROUTE_REPLAY_1430.md)。


## 四、策略口径

`redactor._strategy()`（[redactor.py](../redactor.py#L2510-L2534)）对桶的固定处理：

| 桶 | 口径 |
|---|---|
| `CONTACT` | 锁定星号遮盖，不受档位与用户配置影响 |
| `DATE` | 默认不脱敏（`low_sensitivity`） |
| `PUBLIC_PLACE` | 默认不脱敏，仅落门牌/幢/室的才改判 `ADDRESS` |
| `BANK_BRANCH` | 严格档或外发模式星号遮盖，普通档保留明文 |
| 其余桶 | 按用户配置；未配置时严格档星号兜底、普通档假名替换 |

`WHITELIST`（白名单）只用于策略解析，不是模型标签，也不在 `labels.json` 内。

## 五、维护提醒

新增或改名桶时必须同步的四处：

1. [redactor.py](../redactor.py#L71-L102) `CATEGORIES` + `ZH2EN` 中文别名；
2. `models/ner/labels.json` 与 `model_meta.json` 的 `labels` / `trained_categories`（训练侧由 `tools/train_ner_from_feedback.py` 按 `CATEGORIES` 自动展开，需重训才生效）；
3. [webapp.py](../webapp.py#L641-L649) `FEEDBACK_CATEGORIES`——必须与 `CATEGORIES` 等长（已补齐 `BANK_BRANCH`）。该集合漏一类，对应桶的人工反馈会在本地保存与云端上传两处被静默丢弃，且无法回溯；
4. `tools/release_gate.py` 的 `NER_CATEGORIES` / `EXPECTED_LABEL_COUNT` 由 `CATEGORIES` 派生，重训后自动跟随；但 Macro-F1 只统计评测集中有 gold 正例的类别（门禁取 holdout，仅 PERSON/COMPANY/ADDRESS 三类），规则层 `datasets/ner/rule_eval.jsonl` 目前覆盖 9 桶、其余 21 桶零正例，报告里该表也只列出现过的类别。
