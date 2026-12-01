# 跨领域体检基准集

目录约定：

```text
eval/audit_bench/
  bench_manifest.jsonl          # 文档清单和来源
  docs/<domain>/<doc_id>.docx   # 8 领域标书样本
  audit_labels/<doc_id>.jsonl   # 人工确认后的 TP/FP/FN 标签
  audit_report.md               # 一键报告
  audit_report.json             # 机器可读报告
```

支持领域：

```text
municipal_construction, power_energy, water_conservancy, it_procurement,
survey_design, supervision, goods_procurement, finance_tax_service
```

标签 `verdict` 取值：

- `TP`：管道命中，人工确认应脱敏；
- `FP`：管道命中，人工确认不应脱敏；
- `FN`：人工发现漏报；
- `UNLABELED`：自动生成的待确认草稿，不参与指标。

操作：

```bash
# 生成待人工确认的标签草稿
.venv-build/bin/python tools/eval_audit.py --bootstrap

# 人工修改 audit_labels/*.jsonl 中的 verdict 后一键出报告
.venv-build/bin/python tools/eval_audit.py
```

目标门槛按 `Model Training Guidelines.md` §0：K1 ≤ 2%，K2 ≥ 95%，K3 ≥ 95%，K4 ≥ 99%，K5 ≤ 25 条且 TP 比 ≥ 60%。
