# 编号前缀路由回放 · 1430

- 样本：`workspace/jobs/20b5b287ee2348a2afa5ec69b608f3b2/医疗注册_202612181430.docx`
- 目标编号：**22** 个（去重）
- 桶位正确率：**100.0%**（22/22）；修复前口径 **45.5%**（10/22）
- 前缀命中率：**100.0%**（22/22）
- 误路由：0；漏检：0；未匹配兜底：0

## 分组统计

| 分组 | 总数 | 正确 | 误路由 | 漏检 |
|---|---|---|---|---|
| 机构编码 | 10 | 10 | 0 | 0 |
| 项目代号 | 5 | 5 | 0 | 0 |
| 文书号 | 7 | 7 | 0 | 0 |

## 误路由清单（当前版本）

无。

## 修复前误路由清单（基线，已由前缀路由纠正）

| 编号 | 分组 | 期望桶 | 实际桶 | 路由 |
|---|---|---|---|---|
| `JG-350102-0102` | 机构编码 | ORGCODE | CODE | 无（旧版直落 CODE） |
| `JG-350102-0217` | 机构编码 | ORGCODE | CODE | 无（旧版直落 CODE） |
| `JG-350102-0345` | 机构编码 | ORGCODE | CODE | 无（旧版直落 CODE） |
| `JG-350102-0466` | 机构编码 | ORGCODE | CODE | 无（旧版直落 CODE） |
| `JG-350102-0581` | 机构编码 | ORGCODE | CODE | 无（旧版直落 CODE） |
| `SLSB-YZ-2026-0312` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |
| `JSQ-YZ-2026-0845` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |
| `LCFA-YZ-2026-0519` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |
| `PGBG-YZ-2026-1107` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |
| `CLHT-YZ-2026-0266` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |
| `TZHG-YZ-2026-0158` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |
| `DAGL-YZ-2026-0094` | 文书号 | DOCNO | CODE | 无（旧版直落 CODE） |

## 未匹配兜底清单（台账 22 条口径）

无。

## 运行期未匹配兜底（全文档，CODE 中置信 + route=unmatched）

| 编号 | 分组 | 期望桶 | 实际桶 | 路由 |
|---|---|---|---|---|
| `JCC-2026-1126` | 运行期 | — | CODE | unmatched |
| `LCJ-2026-0073` | 运行期 | — | CODE | unmatched |
| `CLF-2026-0518` | 运行期 | — | CODE | unmatched |
| `PGF-2026-0119` | 运行期 | — | CODE | unmatched |
| `LSF-2026-0630` | 运行期 | — | CODE | unmatched |

## 漏检清单

无。

## 明细

| 编号 | 分组 | 期望桶 | 实际桶 | 状态 | 前缀命中 |
|---|---|---|---|---|---|
| `JG-350102-0102` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `JG-350102-0217` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `JG-350102-0345` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `JG-350102-0466` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `JG-350102-0581` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `MA2T1U3V-4` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `MA2W2X5Y-6` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `MA2Y8Z9A-0` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `MA2Z9A0B-1` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `MA2B2C3D-4` | 机构编码 | ORGCODE | ORGCODE | routed | 是 |
| `ZK-HbA1c-2026-0073` | 项目代号 | CODE | CODE | routed | 是 |
| `ZK-HbA1c-2026-0073-B1` | 项目代号 | CODE | CODE | routed | 是 |
| `ZK-HbA1c-2026-0073-B2` | 项目代号 | CODE | CODE | routed | 是 |
| `PW-YZ-2026-0031` | 项目代号 | CODE | CODE | routed | 是 |
| `BH-YZ-2026-0028` | 项目代号 | CODE | CODE | routed | 是 |
| `SLSB-YZ-2026-0312` | 文书号 | DOCNO | DOCNO | routed | 是 |
| `JSQ-YZ-2026-0845` | 文书号 | DOCNO | DOCNO | routed | 是 |
| `LCFA-YZ-2026-0519` | 文书号 | DOCNO | DOCNO | routed | 是 |
| `PGBG-YZ-2026-1107` | 文书号 | DOCNO | DOCNO | routed | 是 |
| `CLHT-YZ-2026-0266` | 文书号 | DOCNO | DOCNO | routed | 是 |
| `TZHG-YZ-2026-0158` | 文书号 | DOCNO | DOCNO | routed | 是 |
| `DAGL-YZ-2026-0094` | 文书号 | DOCNO | DOCNO | routed | 是 |
