# NER 数据集目录

本目录用于沉淀与 `redactor.CATEGORIES` 一致的 30 类敏感信息训练与评估样本。结构化字段同时保留规则识别，模型训练与规则互为补充。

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
