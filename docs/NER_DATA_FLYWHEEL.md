# NER 数据飞轮与小模型领域微调实现方案

> 目标：在不依赖大量真实材料的前提下，建立“识别 → 人工确认 → 样本沉淀 → 规则/测试/模型更新 → 回归评估”的闭环，持续降低误报率和漏报率。  
> 适用范围：与 `redactor.CATEGORIES` 一致的 30 类敏感信息，全部支持反馈样本沉淀与 NER 微调。`PERSON`、`COMPANY`、`ADDRESS` 保留既有模型标签兼容；`IDCARD / PHONE / EMAIL / DOCNO / AMOUNT / DATE / BANK / VEHICLE` 等结构化字段在参与训练的同时继续保留规则识别，形成双保险。
> 隐私边界：所有飞轮数据默认只写入本机项目或用户数据目录；云端上传默认关闭。用户显式勾选并逐条确认后，只上传其选择的复核片段，不上传完整文档、映射文件或口令。高风险领域默认只上传判定与实体哈希。如使用大模型辅助造数，只使用虚构模板或已人工脱敏后的片段。

## 1. 为什么这套方案适合当前模型

当前识别链路是：

```text
redactor.detect()
    ↓
ner_backend.detect()
    ↓
OnnxNer / JiebaNer
    ↓
ner_filters.filter_hits()
    ↓
规则层 / 词库层 / 人工复核
```

模型的短板主要不是“模型完全不行”，而是训练分布与产品语料不一致。它没有充分学到招投标、财税、法律、金融审计、贸易、医疗、人事、知识产权、政务信创等场景中的上下文，所以在“纳入集团”“电力能源类集团”“处理路”“应对思路”这类边界词上容易跟着表面特征走。

持续加黑名单只能止血；数据飞轮的作用是把每次错误转换成三类资产：

1. **规则资产**：结构明显、泛化性强的错误走 `ner_filters.py`；
2. **回归资产**：所有确认过的错误都进入 `test_ner_filters.py`；
3. **训练资产**：带上下文、带真实边界的样本进入训练集，用于小模型领域微调。

## 2. 总体架构

```text
用户上传文档
    ↓
引擎识别
    ↓
复核区展示命中
    ↓
用户确认/修改/删除命中
    ↓
反馈采样器抽取最小上下文片段
    ↓
写入 datasets/ner/raw_feedback/
    ↓
人工/半自动归类：正例 / 负例 / 边界修正 / 领域无关噪声
    ↓
同步更新词库、ner_filters.py、test_ner_filters.py
    ↓
每积累 100～300 条或每周合并一次训练集
    ↓
小模型微调 / 评估 / 导出 ONNX
    ↓
通过发布门禁后替换 models/ner/
```

## 3. 数据目录设计

建议在项目根目录新增：

```text
datasets/
  ner/
    README.md
    manifest.json
    raw_feedback/                 # 从识别结果导出的原始反馈，不进安装包
      2026-11-24/
        doc-xxxxx.jsonl
    synthetic/                    # 冷启动合成语料，人工审核后进入 train
      bidding_finance.jsonl
      legal.jsonl
      finance_audit.jsonl
      trade_cross_border.jsonl
      medical_health.jsonl
      hr_organization.jsonl
      intellectual_property.jsonl
      government_it.jsonl
      hard_negatives.jsonl
    train/
      train.jsonl
      dev.jsonl
    eval/
      core_regression.jsonl       # 每次规则/模型改动必跑
      domain_smoke.jsonl          # 八个领域的最小覆盖
      release_gate.jsonl          # 发布前人工确认过的最终集
      golden_real.jsonl           # 公开真实文本黄金集，防止同源数据自我打分
    exports/
      labels_v1.json
      metrics_v1.json
```

`raw_feedback/` 只用于过程数据，不进入 PyInstaller 打包资源；`train/`、`eval/` 中只保留片段样本，不保留完整原始文档。

## 4. 样本格式

统一使用 JSONL，一行一个样本：

```json
{
  "id": "20261124-000001",
  "version": "v1",
  "domain": "bidding_finance",
  "doc_type": "bid",
  "source": "human_review",
  "review_status": "confirmed",
  "text": "根据合同约定，乙方应于 2026 年 3 月 1 日前完成电力集团负责范围内的资料移交。",
  "context_before": 60,
  "context_after": 60,
  "spans": [
    {
      "start": 36,
      "end": 40,
      "label": "COMPANY",
      "entity": "电力集团",
      "decision": "accept",
      "reason": "文中为真实实施主体"
    }
  ],
  "hard_negative_reason": null,
  "risk_level": "high",
  "created_at": "2026-11-24T10:30:00+08:00"
}
```

字段说明：

| 字段 | 说明 |
|---|---|
| `domain` | `bidding_finance / legal / finance_audit / trade_cross_border / medical_health / hr_organization / intellectual_property / government_it` |
| `source` | `guide_seed / synthetic / regex_distill / human_review / model_prelabel_human_confirm` |
| `review_status` | 只有 `confirmed` 才可进入 `train/` 或 `eval/` |
| `spans[].decision` | `accept` 正例，`reject` 负例，`trim` 边界裁剪 |
| `hard_negative_reason` | 负例原因，如 `泛指类目`、`动词引导误切`、`抽象路径` |
| `risk_level` | `high` 表示曾造成实际误报或漏报 |

负例不单独造一个类别标签，而是以“该片段没有 span”表达。例如：

```json
{
  "text": "公司在方案中给出合规的处理路，并说明关键难点及应对思路。",
  "spans": [],
  "hard_negative_reason": "处理路/应对思路 不是 ADDRESS"
}
```

## 5. 没有大量真实材料时的冷启动数据源

### 5.1 指南和 PRD 造种子集

从《敏感信息识别与脱敏指南》和 `PRD.md` 中抽取典型实体和业务句式，先做 800～1500 条合成片段。建议比例：

| 类型 | 目标占比 | 说明 |
|---|---:|---|
| 正例 | 45% | 真实公司、人名、地址的多种表达 |
| 易混淆负例 | 35% | 当前已经发现的误报和同型陷阱 |
| 无实体普通句 | 20% | 防止模型过度敏感 |

必须覆盖八类材料场景：

| 领域 | 重点上下文 |
|---|---|
| 招投标与财税凭证 | 投标人、代理机构、项目负责人、发票、合同金额、税务处理 |
| 法律 | 当事人、原告、被告、代理律师、案号、地址送达、诉讼请求 |
| 金融与审计 | 账户主体、审计机构、会计所、银行、金额、凭证编号 |
| 贸易与跨境 | 供应商、进口商、报关行、港口地址、订单号、币种 |
| 医疗与健康 | 医院、科室、医生、患者、病历号、就诊地址 |
| 人事与组织 | 员工、候选人、部门、公司主体、薪酬、身份证、入职日期 |
| 知识产权 | 申请人、代理机构、发明人、专利号、商标号、著作权登记号 |
| 政务与信创 | 单位名称、处室、经办人、公文号、政务系统地址 |

注意：合成数据中的公司、人名、地址、编号必须使用虚构值；不要直接使用真实个人姓名、真实证件号或真实地址。

### 5.2 高置信规则蒸馏

结构化字段不需要大模型预标注：

- 统一社会信用代码、组织机构代码、身份证、护照号；
- 手机号、邮箱、网址、IP、MAC；
- 案号、发文字号、合同号、专利号、车牌、VIN；
- 日期、金额、银行卡号候选。

这些样本可以用规则自动抽取后人工快速确认，形成 `source=regex_distill` 的数据集。

### 5.3 复核区主动学习

优先采样三类片段：

1. **被人工删除的命中**：潜在误报；
2. **人工新增的命中**：潜在漏报；
3. **人工拖动或修改边界的命中**：边界歧义样本。

这类样本价值最高，比随机收集整份文档更有训练效率。

### 5.4 大模型辅助，但不上传真实文档

可以用豆包、智谱等模型做两件事：

1. 根据模板批量生成虚构业务句子；
2. 对没有敏感信息的公开/合成片段预标注。

禁止把真实标书、凭证、判决书、病历等原文交给云模型。所有预标注结果都必须人工确认后才能进入 `confirmed` 数据集。

## 6. 每处理一份文档的飞轮流程

### 6.1 采集反馈

已实现本地反馈导出接口：

```http
POST /api/ner/feedback/export
```

同时实现可选云端反馈接口；只有用户在反馈弹窗中勾选上传并逐条确认后才会调用。上传粒度记录在 `context_mode`：

```text
hash   实体哈希 + 判定结果，不上传原文/上下文；高风险领域默认
result 实体 + 判定结果，不上传上下文
short  实体 + 前后约 60 字上下文
full   实体 + ≤500 字复核片段
```

```http
POST /api/ner/feedback/upload
GET  /api/ner/feedback/config
```

服务端接收器以 `aliyun-server/app.py` 为准（生产链路：`https://sxwork.top/api/v1/feedback`，手工导入、训练样本预校验、30% 负例占比闸都在这里）。仓库里另外两份历史实现仅作参考，不再作为生产入口：

1. `feedback_server/app.py`：早期自建 FastAPI 服务（8100 端口），已标注停用，不要同步校验规则。
2. `cloudflare/src/index.js`：Cloudflare Worker 版本，配合 D1 存反馈、R2 发布 `.app.zip` 和 `manifest.json`。

当前生产接口为：

```http
POST /api/v1/feedback
```

客户端通过 `feedback_config.json` 配置 HTTPS 接收地址与仅可上传的令牌；导出令牌只保存在服务端，不能用客户端令牌导出数据。配置为空或地址不是 HTTPS 时，云端上传自动关闭，应用仍只执行本机数据飞轮。云端反馈默认保留 180 天，可用管理员令牌按提交号删除。更新地址通过 `update_config.json` 指向 Worker 的 `GET /manifest.json`。

云端反馈进入训练流程：

```bash
# 1. 导出训练格式（扁平导出也可以，导入脚本会自动转换）
curl -fsS "https://你的域名/api/v1/feedback/export.training.jsonl" \
  -H "X-BidRedact-Feedback-Token: $FEEDBACK_EXPORT_TOKEN" -o feedback-training.jsonl

# 2. 导入本机 raw_feedback；之后训练脚本会自动读取
.venv-build/bin/python tools/import_feedback_export.py feedback-training.jsonl

# 3. 训练候选模型
.venv-build/bin/python tools/train_ner_from_feedback.py --epochs 3
```

后台审核 + 一键训练：

1. 后台进入“识别反馈提交”，点“通过”时会先展示片段内容与隐私粒度；仅哈希/仅结果的提交会标注“不可训练”；
2. 点击“开始训练（已审核样本）”，创建训练任务；
3. 训练机运行 worker 后会自动领取任务并训练：

```bash
export BIDREACT_TRAINING_URL='https://你的域名'
export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
.venv-build/bin/python tools/training_worker.py
```

worker 只使用本任务快照训练，训练完成后自动运行 `tools/release_gate.py`：

- 门禁未通过：任务标记失败，样本退回待训练，后台不能发版；
- 门禁通过：任务标记完成，并上传模型产物压缩包，支持训练机与打包机分离。

任务被领取后若 worker 崩溃，服务端会在 `TRAINING_JOB_TIMEOUT_HOURS`（默认 6 小时）后自动回收；后台也可对“训练中/失败”的任务点“重置”。

训练完成后，后台“训练任务”点击“提交发版”，创建发版任务。打包机运行：

```bash
export BIDREACT_TRAINING_URL='https://你的域名'
export BIDREACT_TRAINING_TOKEN='服务端 .env 里的 TRAINING_WORKER_TOKEN'
.venv-build/bin/python tools/release_worker.py
```

发版约束：

- 只有门禁通过的任务才能提交发版；
- 版本号必须高于线上 `manifest.json` 的当前版本，且同一训练任务只能发版一次；
- 服务端会重新计算安装包 sha256 并与 worker 上报值比对；
- 发版 worker 优先下载训练机回传的模型产物，找不到时才用本地 `model_output` 路径；
- 发布成功后恢复源码里的版本号，模型备份只保留最近 3 份。

回归测试：

```bash
python3 tools/test_feedback_training_flow.py
```

Cloudflare 资源命名与部署约定：

```text
R2 bucket      bidredact-release
D1 database    bidredact-feedback
Worker         bidredact-feedback
Secret         FEEDBACK_TOKEN
发布清单       R2: manifest.json
安装包         R2: releases/BidRedact-<version>.app.zip
```

发布新版时执行：

```bash
PYINSTALLER_CONFIG_DIR=/private/tmp/pyinstaller-cache ./build_macos.sh
ditto -c -k --keepParent dist/BidRedact.app dist/BidRedact-<version>.app.zip
wrangler r2 object put bidredact-release/manifest.json --remote \
  --file=dist/manifest.json --content-type=application/json
wrangler r2 object put bidredact-release/releases/BidRedact-<version>.app.zip --remote \
  --file=dist/BidRedact-<version>.app.zip --content-type=application/zip
```

Worker 会把清单里的 `download_key` 转成可下载的 HTTPS 地址，客户端更新检查读取 `version`、`url`、`notes`。

最小记录格式：

```json
{
  "doc_hash": "sha256:...",
  "domain": "bidding_finance",
  "chunk_id": 12,
  "text": "纳入集团管理后，需重新评估流程。",
  "model_hits": [
    {"start": 0, "end": 4, "category": "COMPANY", "text": "纳入集团", "status": "rejected"}
  ],
  "human_hits": [],
  "missed_hits": []
}
```

默认记录：

- 命中片段前后 50～100 字；
- 文档 SHA-256；
- 用户动作；
- 模型版本；
- 过滤层版本。

默认不记录完整文档。

### 6.2 归类决策

每次反馈按以下优先级处理：

```text
1. 是否属于结构化字段？
   是 → 修正 redactor.py 正则/词库，同时保留确认后的实体样本参与 NER 微调，形成双保险。

2. 是否是稳定泛指、模板词、抽象词？
   是 → ner_filters.py 增加通用校验或裁边。

3. 是否与上下文强相关？
   是 → 保存带上下文样本，进入训练集，不轻易加黑名单。

4. 是否可能反复出现？
   是 → test_ner_filters.py 增加回归用例。
```

### 6.3 同步更新三个文件

每轮飞轮输出必须检查：

| 文件 | 更新内容 |
|---|---|
| `ner_backend.py` | 只有模型导出、标签映射、分块或解码逻辑变化时才改；不要把业务黑名单写进去 |
| `ner_filters.py` | 新增可泛化的裁边、上下文校验、领域陷阱规则；黑名单只做兜底 |
| `test_ner_filters.py` | 新增误报、漏报、边界裁剪、接线测试；确保旧规则不回退 |

更新模板：

```python
# R5-A1: “适用路”属于路径描述，不是地址
run_case("R5-A1", "ADDRESS", "先与主管税务机关确认适用路", False)

# R5-C1: “纳入集团管理”不是公司
run_case("R5-C1", "COMPANY", "纳入集团管理后应重新评估流程", False)

# R5-OK-1: 上下文中的真实主体应保留
run_case("R5-OK-1", "COMPANY", "电力集团负责实施本项目", True)
```

注意“电力集团”这类词不要简单全局拉黑。应保留上下文能力：

```text
纳入集团管理            → 过滤
电力能源类集团          → 过滤
电力集团负责实施        → 保留或人工确认
```

### 6.4 批量训练节奏

不要每份文档都训练一次。建议：

| 触发条件 | 动作 |
|---|---|
| 新增 100 条 confirmed 样本 | 合并训练集 |
| 每周固定合并 | 生成数据集版本 |
| 单类别新增 300 条 | 做一次微调实验 |
| 当前误报率下降不足 30% | 检查样本质量而不是继续加规则 |
| 漏报率上升超过 0.5% | 禁止发布该模型 |

## 7. 微调实现

### 7.1 训练目标

训练全部 30 类敏感信息的 token 分类，共 `30 × 4 + 1 = 121` 个 BMESO 标签。为兼容既有模型，`COMPANY` 和 `ADDRESS` 分别沿用 `ORGANIZATION` 和 `LOCATION` 标签名，其余类别直接使用官网类别 key：

```text
O
B-PERSON M-PERSON E-PERSON S-PERSON
B-ORGANIZATION M-ORGANIZATION E-ORGANIZATION S-ORGANIZATION
B-LOCATION M-LOCATION E-LOCATION S-LOCATION
B-PHONE M-PHONE E-PHONE S-PHONE
……其余类别均使用相同的 B/M/E/S 结构
```

训练前必须显式补齐全部 121 个标签，不能依赖 HanLP 从当前训练批次自动推断，否则缺少单字实体的类别会漏掉 S 标签。导出时生成与分类层一致的 `labels.json`，并保留旧客户端对 `ORGANIZATION / LOCATION / PERSON` 的解码兼容。

### 7.2 推荐脚本

新增：

```text
datasets/ner/build_dataset.py      # 合并/去重/划分 train/dev
datasets/ner/convert_to_bio.py     # offset spans → token labels
datasets/ner/train_ner.py          # 小模型 token classification
datasets/ner/export_onnx.py        # 导出 model.onnx/tokenizer.json/labels.json
datasets/ner/run_eval.py           # 输出 P/R/F1 和误报率
datasets/ner/regression_check.py   # 调用 ner_backend.detect() 做端到端回归
```

最小命令：

```bash
python datasets/ner/build_dataset.py --raw datasets/ner/raw_feedback --out datasets/ner/train
python datasets/ner/convert_to_bio.py --input datasets/ner/train/train.jsonl --output datasets/ner/train/bio_train.jsonl
python datasets/ner/train_ner.py --train datasets/ner/train/bio_train.jsonl --dev datasets/ner/train/bio_dev.jsonl --epochs 3
python datasets/ner/export_onnx.py --model runs/ner-v2 --output models/ner-candidate
python datasets/ner/run_eval.py --model models/ner-candidate --eval datasets/ner/eval/release_gate.jsonl
python datasets/ner/regression_check.py --model models/ner-candidate
```

### 7.3 训练超参起点

| 参数 | 起点值 | 说明 |
|---|---:|---|
| epochs | 3 | 数据少时先不加长 |
| learning rate | 2e-5 | token classification 常用起点 |
| batch size | 8～16 | CPU/Mac GPU 按内存调整 |
| max seq len | 256 | 与现有 `CHUNK_CHARS=320` 接近 |
| weight decay | 0.01 | 常规设置 |
| early stop | dev loss 连续 2 轮不降 | 防止小数据过拟合 |

### 7.4 类别权重

当前最痛的是误报，训练时可给负例和 `O` 标签更高权重。初始比例建议：

```text
O: 1.0
PERSON: 1.2
COMPANY: 1.5
ADDRESS: 1.5
hard_negative_context: 1.8
```

每轮评估后再调整，不要一上来使用复杂损失函数。

## 8. 评估与发布门禁

不能只看总 F1。每次模型候选必须输出：

| 指标 | 定义 | 目标 |
|---|---|---|
| Precision | 类别级精确率 | 逐类看，不只看均值 |
| Recall | 类别级召回率 | 不低于上一版 |
| FP / 10k chars | 每 1 万字符误报数 | 明显下降 |
| FN / 10k chars | 每 1 万字符漏报数 | 不上升 |
| hard-negative pass rate | 已知误报过滤比例 | 100% |
| positive retention rate | 真实体保留比例 | ≥ 98% |
| boundary accuracy | 边界完全一致比例 | 逐类评估 |
| human confirm cost | 每份文档需人工确认次数 | 下降 |

发布前必须同时满足：

1. `test_ner_filters.py` 全部通过；
2. `eval/core_regression.jsonl` 全部通过；
3. `datasets/ner/release_gate.jsonl` 通过保留集门槛；
4. `datasets/ner/eval/golden_real.jsonl` 通过真实公开黄金集门槛；
5. 八个领域 smoke test 至少各 20 条通过；
6. 误报率下降，漏报率不上升；
7. ONNX 在当前 CPU 上冷加载和推理符合 PRD 性能预算；
8. 模型文件大小不超过当前安装包可接受上限。

真实公开黄金集来自公开招标/中标公示的片段，只保留公开公司、代理机构、联系人和地址，不收录证件号、银行卡号、电话或完整原始文档。当前初始集为 14 条、11 个正例片段和 3 个高频硬负例片段，门槛为样本数 ≥ 10；PERSON F1 ≥ 0.85；COMPANY F1 ≥ 0.90；ADDRESS F1 ≥ 0.85。该集必须与保留集同时通过才允许发布。

## 9. 灰度替换流程

1. 训练产物先输出到 `models/ner-candidate/`；
2. 使用环境变量 `REDACT_NER_BACKEND=onnx` 指向候选模型做对比测试；
3. 通过回归后再替换 `models/ner/model.onnx`、`tokenizer.json`、`labels.json`；
4. 记录 `datasets/ner/exports/metrics_vN.json`；
5. 打包 `BidRedact.app`；
6. 在真实样本文档上做最终人工抽检。

### 2026-11-25 合成数据模型评估

冷启动集位于 `datasets/ner/synthetic.jsonl`，覆盖 PRD 中八个业务领域；固定回归集位于 `datasets/ner/regression_cases.jsonl`。本次使用 1,259 条样本训练 `v2` 候选模型，5 个 epoch，最佳 dev F1 为 98.61%。

在真实反馈片段与回归用例上的对比：

| 类别 | 旧模型 P / R / F1 | v2 P / R / F1 |
|---|---:|---:|
| PERSON | 0.556 / 0.577 / 0.566 | 0.700 / 0.808 / 0.750 |
| COMPANY | 0.788 / 0.963 / 0.867 | 0.844 / 1.000 / 0.915 |
| ADDRESS | 0.000 / 0.000 / 0.000 | 0.500 / 0.500 / 0.500 |

误报条数从 21 降到 15。`某某某`、`某某某`、`某某某` 等边界截断问题已修复，`北京市海淀区...` 地址起始边界恢复完整。完整报告保存在 `datasets/ner/evaluation-synthetic.json`。

后续复评命令：

```bash
python tools/evaluate_ner.py --baseline models/ner-candidate-v2 --candidate models/ner --output datasets/ner/evaluation-latest.json
python test_ner_filters.py
```

### 2026-11-26 针对性补充集评估

`tools/build_targeted_ner_dataset.py` 新增 3,868 条针对性样本，重点覆盖完整人名、多人名、完整地址、机构主体和高频硬负例。训练总样本为 5,045 条，5 个 epoch，最佳 dev F1 为 99.71%。

| 类别 | v2 P / R / F1 | v3 P / R / F1 |
|---|---:|---:|
| PERSON | 0.700 / 0.808 / 0.750 | 0.700 / 0.808 / 0.750 |
| COMPANY | 0.844 / 1.000 / 0.915 | 0.839 / 0.963 / 0.897 |
| ADDRESS | 0.500 / 0.500 / 0.500 | 1.000 / 1.000 / 1.000 |

总误报从 15 条降到 14 条。`v3` 在地址边界上明显更好，人名保持不变，公司略降。完整报告保存在 `datasets/ner/evaluation-targeted.json`。

复评命令：

```bash
python tools/evaluate_ner.py --baseline models/ner-candidate-v2 --candidate models/ner --output datasets/ner/evaluation-targeted.json
python test_ner_filters.py
```

### 2026-11-26 人名与公司加强集（v4）

本轮继续扩展八个业务领域的合成样本，重点补齐 `PERSON` 和 `COMPANY`。`datasets/ner/targeted.jsonl` 当前包含 9,284 条样本；与种子集、基础合成集合并去重后，`datasets/ner/v4-training.jsonl` 共 10,463 条样本。各文件分布如下：

| 数据文件 | 样本数 | 用途 |
|---|---:|---|
| `datasets/ner/seed_core.jsonl` | 24 | 八领域种子 |
| `datasets/ner/synthetic.jsonl` | 1,157 | 八领域基础样本 |
| `datasets/ner/targeted.jsonl` | 9,284 | 人名/公司/地址加强样本 |
| `datasets/ner/v4-training.jsonl` | 10,463 | v4 训练全集 |

训练先输出到 `models/ner-candidate-person-company`，固定评估通过后已升版为 `models/ner`：

| 类别 | v3 P / R / F1 | v4 P / R / F1 |
|---|---:|---:|
| PERSON | 0.700 / 0.808 / 0.750 | 0.700 / 0.808 / 0.750 |
| COMPANY | 0.839 / 0.963 / 0.897 | 0.867 / 0.963 / 0.912 |
| ADDRESS | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |

固定评估总误报从 14 条降到 13 条；`COMPANY` 误报从 5 条降到 4 条，召回持平，`PERSON` 和 `ADDRESS` 无回退。完整报告保存在 `datasets/ner/evaluation-v4-release.json`。

复评命令：

```bash
.venv-build/bin/python tools/evaluate_ner.py --baseline models/ner-candidate-v2 --candidate models/ner --output datasets/ner/evaluation-v4-release.json
.venv-build/bin/python test_ner_filters.py
.venv-build/bin/python - <<'PY'
from ner_backend import info
print(info())
PY
```

### 2026-11-26 发布门槛（v4 + 过滤层 v2）

发布前使用训练阶段的保留集 `datasets/ner/release_gate.jsonl` 复测，避免用训练集自我打分。从 2026-11-27 起，新增公开真实文本黄金集 `datasets/ner/eval/golden_real.jsonl` 作为第二道发布门槛；两份考卷必须同时通过，只有保留集通过不能发布。过滤层补充 `设计院 / 支行 / 分所 / 分公司 / 营业部` 等真实机构后缀后，公司召回从 0.827 提升到 1.000。

| 类别 | 精确率 | 召回率 | F1 | 误报 | 漏报 |
|---|---:|---:|---:|---:|---:|
| PERSON | 0.998 | 0.999 | 0.999 | 2 | 1 |
| COMPANY | 0.999 | 1.000 | 1.000 | 1 | 0 |
| ADDRESS | 1.000 | 1.000 | 1.000 | 0 | 0 |

固定门槛：保留集总样本 ≥ 1,000；每领域 ≥ 100；PERSON F1 ≥ 0.88；COMPANY F1 ≥ 0.92；ADDRESS F1 ≥ 0.90；真实公开黄金集样本 ≥ 10，PERSON F1 ≥ 0.85，COMPANY F1 ≥ 0.90，ADDRESS F1 ≥ 0.85；结构化字段零误报零漏报；过滤层回归全部通过。报告保存在 `docs/RELEASE_GATE.md`。

复测命令：

```bash
.venv-build/bin/python tools/release_gate.py
```

下一轮如果要继续提升 `PERSON`，不要再增加无上下文的姓名片段；应优先补充姓名边界样本（如 `某某某/傅思`、`某某某/周振`）、称谓前后缀、并列人名和标点边界。`COMPANY` 则继续补充“动词引导 + 公司名”的裁边正例、泛指类目负例、机构简称/全称映射和“机构词 + 路线/规则/工作”的歧义负例。

> 当前 `ner_backend.py` 的模型查找顺序是先用户目录、再安装包资源。替换内置模型后，测试机器如果已有旧用户模型，需要清掉用户目录下的旧模型或增加模型版本号，否则可能继续加载旧模型。

## 10. 第一阶段落地排期

### 第 1 步：数据采集骨架，1 天

1. 新建 `datasets/ner/` 目录结构；
2. 定义 JSONL schema；
3. 在复核结果中增加“导出 NER 反馈”能力；
4. 保存当前已确认误报为 `core_regression.jsonl` 初版。

### 第 2 步：冷启动集，2～3 天

1. 从指南和 PRD 生成 800～1500 条虚构样本；
2. 人工审核后划分 `train/dev`；
3. 保证八领域均覆盖；
4. 建立第一版评估报告。

### 第 3 步：规则与测试联动，1 天

1. 把现有误报全部写入 `test_ner_filters.py`；
2. 将稳定规则沉淀到 `ner_filters.py`；
3. 确保所有真实正例不被误杀。

### 第 4 步：微调试点，2～4 天

1. 完成 `convert_to_bio.py`；
2. 用小模型训练 3 个 epoch；
3. 导出 ONNX；
4. 与当前模型在固定评估集上对比。

### 第 5 步：进入日常飞轮

1. 每份文档识别后归档反馈；
2. 每周合并一次；
3. 每积累足够样本做一次训练；
4. 每次发布前跑完整回归。

## 11. 当前最优先补充的样本

按当前已知错误，第一批高价值样本应包含：

### PERSON 负例

```text
计取
万元
印花税
封面
金额页
解除
路径一
路径二
顾问
合同签订人
经办
甲方代表
投标保证金
```

### COMPANY 负例与边界正例

```text
主持公司                    → 过滤
全资子公司                  → 过滤
下属公司                    → 过滤
有限责任公司                → 过滤
税务师事务所                → 过滤
纳入集团管理                → 过滤
电力能源类集团              → 过滤
完成后神佳米公司            → 裁边为 神佳米公司
需要榆神公司                → 裁边为 榆神公司
列入招商局公路网络科技控股有限公司 → 裁边为 招商局公路网络科技控股有限公司
```

### ADDRESS 负例

```text
先与主管区县税务机关就适用路
负责神木至佳县路
关键难点及应对思路
方案中给出合规的处理路
涉及高速公路论证
里程与关键路径
```

### ADDRESS 正例

```text
北京市海淀区中关村大街27号
杭州市西湖区文三路
广州市天河区珠江新城华夏路10号
上海市浦东新区世纪大道100号上海中心大厦
西安市雁塔区小寨西路7号
```

## 12. 结论

短期继续使用规则层止血，中期把每个误报变成“带上下文的样本 + 回归用例”，当 confirmed 数据达到 300～1000 条后启动小模型微调。  
真正的数据飞轮不是把黑名单越养越长，而是让每次识别错误同时沉淀为：

1. 更强的通用过滤规则；
2. 更完整的回归测试；
3. 更符合八类业务场景的训练集；
4. 更低的人工复核成本。

