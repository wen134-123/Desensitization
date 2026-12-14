# NER 数据集目录

本目录用于沉淀与 `redactor.CATEGORIES` 一致的 30 类敏感信息训练与评估样本。结构化字段同时保留规则识别，模型训练与规则互为补充。

## 隔离纪律（重要）

- `holdout.jsonl` 是一次性留出评估集，**禁止**用于训练、调参或人工选模；需要更新时重跑 `tools/build_holdout.py` 并提交版本。
- `confusable_negatives.jsonl` 是「只进留出集」的难负例源（法条编号、车牌车型、规格整串、编号表号、泛指主体、角色空白称谓），**禁止**加入训练源列表；它由 `build_holdout.py --exclusive-sources` 整体并入留出集。
- `regression_cases.jsonl`、`recall_gate.jsonl`、`known_gaps.jsonl`、`eval/golden_real.jsonl` 只做评测/台账，同样禁止回流训练；训练脚本的黑名单会按文本与实体键剔除，`raw_feedback/` 下的同名副本也会被跳过。
- 训练必须走 `tools/train_ner_from_feedback.py`（内置结构自检与评测集黑名单），**禁止绕过脚本直接拼数据集**，否则隔离失效。
- `targeted.jsonl`、`synthetic.jsonl` 中仍有与留出集共享实体的样本，属设计内，由训练脚本运行时剔除。
- 历史数据集 `release_gate.jsonl`（旧样本内评测集）与 `v4-training.jsonl` 已移到 `datasets/_legacy/`，不要重新引入。

## 目录约定

```text
datasets/ner/
  manifest.json          数据集 schema、标签、领域定义
  seed_core.jsonl        第一批人工审核过的种子样本
  raw_feedback/          应用内“导出NER反馈”生成的 JSONL
  train/                 后续由 build_dataset.py 生成
  eval/                  固定回归评估集
```

## 反馈采集

1. 在“识别结果复核”页选择材料领域；
2. 对每一条敏感信息出现位置勾选或取消勾选（覆盖全部 30 类）：
   - 勾选 = `accept`，保存为正例；
   - 取消勾选 = `reject`，保存为硬负例；
3. 点击“导出NER反馈”；
4. 应用会把最小上下文片段追加写入本地 JSONL，不上传任何数据。

开发模式下写入：

```text
datasets/ner/raw_feedback/YYYY-MM-DD/feedback-*.jsonl
```

打包模式下写入用户数据目录：

```text
<用户数据目录>/datasets/ner/raw_feedback/YYYY-MM-DD/feedback-*.jsonl
```

## 样本校验

```bash
python datasets/ner/validate.py
```

脚本会检查 JSONL、span 边界、实体文本一致性和允许的标签/领域。

## 合并到训练集前必须确认

1. `review_status` 为 `confirmed`；
2. 所有 span 的 `start/end` 与 `text` 完全对齐；
3. 负例的 `spans` 为空，且填写了 `hard_negative_reason`；
4. 样本不含未脱敏的真实姓名、证件号、电话、银行卡号或完整地址。
