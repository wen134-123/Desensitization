# PRD 开发版 · 后台发票操作增强 v1.0

> 2026-12-04 · BidRedact 阿里云后端（aliyun-server/app.py @ v13, 14e5fc1）
> 目标：管理员全程在 /admin 后台完成「导出待开票清单 → 电子税务局开票 → 回填票号 → 通知用户」闭环，不再碰命令行
> 规模：后端 +1 接口 +10 行邮件，前端 UI 约加 40-60 行 JS；预计 0.5-1 天

---

## 1. 现状盘点（v13 实际实现，本文以此为准）

| 组件 | 位置 | 现状 |
|---|---|---|
| invoices 表 | `aliyun-server/schema-auth-orders.sql` L53-73 | 独立表，status 值域 `pending / issued / rejected`（schema L67 默认 pending） |
| 用户申请发票 | `POST /api/v1/invoices`（app.py L1082） | 已实现，生成 INV-YYYYMMDD-NNNNNN，发申请确认邮件（L1126） |
| 用户查发票 | `GET /api/v1/invoices/mine`（L1134） | 已实现 |
| 管理员回填 | `POST /api/v1/admin/invoices/{invoice_no}`（L1150） | 接口已实现（AdminInvoiceRequest：status/invoice_number/invoice_url/provider），**但后台无按钮，只能 curl** |
| 后台 UI | `GET /admin`（L751，内嵌 HTML/JS 字符串模板） | 通用数据库浏览器：tab 切表 + 全字段搜索，**无导出、无行级操作按钮** |
| 邮件 | `send_email(to, subject, content)`（L164，async） | 现成，调用方用 try/except + `LOGGER.error` 兜底（参照 L1126-1130） |
| CSV 工具 | `csv_cell()`（L572）、`attachment_disposition()` | 现成；feedback 导出（L715-727）是完整参照模板 |

**待开票状态值是 `pending`**（不是 requested）。

**三个差距**：
- G1 后台无导出待开票清单 → 开票信息靠看屏幕手抄
- G2 回填接口无 UI → 开完票只能 curl
- G3 issued 后无邮件通知 → 用户只能自己刷 /account 发现

## 2. 改动 A1：导出待开票清单接口

**新增 `GET /api/v1/admin/invoices/export.csv`**（放在 L1150 附近的 admin 区，鉴权用现有 `Depends(require_admin_token)`，L317）：

```python
@app.get("/api/v1/admin/invoices/export.csv")
def export_pending_invoices(_: None = Depends(require_admin_token)) -> Response:
    connection = connect_db()
    try:
        rows = connection.execute(
            """SELECT invoice_no, order_no, amount_cents, currency, title_type,
                      title, taxpayer_id, receive_email, phone, remark, created_at
               FROM invoices WHERE status = 'pending'
               ORDER BY created_at ASC LIMIT 500"""
        ).fetchall()
    finally:
        connection.close()
    headers = ["申请编号", "订单号", "金额(元)", "抬头类型", "抬头名称",
               "纳税人识别号", "接收邮箱", "手机号", "备注", "申请时间"]
    lines = [",".join(headers)]
    for row in rows:
        amount = f"{row['amount_cents'] / 100:.2f}"
        lines.append(",".join([
            csv_cell(row["invoice_no"]), csv_cell(row["order_no"]), csv_cell(amount),
            csv_cell("企业单位" if row["title_type"] == "company" else "个人"),
            csv_cell(row["title"]), csv_cell(row["taxpayer_id"] or ""),
            csv_cell(row["receive_email"]), csv_cell(row["phone"] or ""),
            csv_cell(row["remark"] or ""), csv_cell(row["created_at"]),
        ]))
    body = "\ufeff" + "\r\n".join(lines) + "\r\n"
    filename = f"bidredact-invoices-{datetime.now(timezone.utc).date().isoformat()}.csv"
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": attachment_disposition(filename),
                             "Cache-Control": "no-store"})
```

要点：
1. **列序对齐电子税务局蓝字开票填写顺序**，照 CSV 从左到右抄即可
2. 金额转元两位小数（amount_cents/100），发票类型列不需要——数电普票由你在开票界面固定选择
3. 上限 500 行够用数年；超了说明该接阶段 2 了
4. **CSV 公式注入加固**（现有 csv_cell 只处理引号/逗号/换行，不防公式注入）：新增小函数，value 以 `=`/`+`/`-`/`@`/TAB 开头时前置 `'`，发票导出改用它；feedback 现有导出行为不动（可后续统一，本次不强制）
5. 可选（推荐）：导出后对这批 pending 写 `order_events`/日志一条 `invoice.exported count=N`，便于对账——若嫌重可跳过，不影响验收

## 3. 改动 A2：后台 UI——导出按钮 + 行级「开具」按钮

位置：`admin_database_ui()`（L751）内嵌的 JS 模板，`shell()` 渲染区（L436-520 一带）。

**A2-1 顶部操作条**（L68 附近的按钮区，`刷新 / 退出` 同排）：
- 当 `activeTable === "invoices"` 时显示 `<button onclick="exportInvoices()">导出待开票 CSV</button>`（其他表隐藏）
- `exportInvoices()` = `window.open("/api/v1/admin/invoices/export.csv", "_blank")` 前手动带 `Authorization` 头做不到——**改用 fetch + blob 下载**：

```javascript
async function exportInvoices() {
  const response = await fetch("/api/v1/admin/invoices/export.csv", {
    headers: { Authorization: `Bearer ${sessionStorage.getItem("bidredact_admin_token") || ""}` }
  });
  if (!response.ok) { alert("导出失败"); return; }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = response.headers.get("content-disposition")?.split("filename=")[1]?.replaceAll('"', "") || "invoices.csv";
  a.click(); URL.revokeObjectURL(url);
}
```
（`a.download` 取文件名这一行允许简化成写死 `invoices.csv`，验收不看文件名。）

**A2-2 行级「开具」按钮**：
- 行渲染处（rows 拼装 `<td>` 的位置）：`activeTable === "invoices"` 且该行 `status === "pending"` 时，行尾追加一格 `<button class="secondary" onclick="issueInvoice('INV-xxx')">开具</button>`
- `issueInvoice(invoiceNo)`：弹出内联小表单（实现方式不限——prompt() 三连或行内表单均可，验收只看功能）：
  - 数电票号码（**必填**，前端空值拦截）
  - 发票链接（选填，数电票版式文件 URL）
  - 服务商（选填，默认「数电普票」可留空）
- 提交 `POST /api/v1/admin/invoices/{invoiceNo}`，body `{status:"issued", invoice_number, invoice_url, provider}`，Authorization 头同现有 `api()` 封装；成功后 `refresh()`
- 已 issued/rejected 的行不显示按钮

**A2-3（顺带，1 行）**：「发票申请」tab 的搜索框 placeholder 提示改为「搜索本表字段...（输 pending 筛待开票）」。

## 4. 改动 A3：开具完成后邮件通知

位置：`update_invoice()`（L1150-1176），在 UPDATE 成功、`updated` 取出之后：

```python
if payload.status == "issued" and invoice["status"] != "issued":   # 幂等：重复标记不重发
    try:
        await send_email(
            updated["receive_email"],
            f"遂新脱敏 电子发票已开具 {updated['invoice_no']}",
            f"您的发票已开具完成。\n订单号：{updated['order_no']}\n数电票号码：{updated['invoice_number']}\n"
            + (f"发票链接：{updated['invoice_url']}\n" if updated["invoice_url"] else "")
            + "电子发票已由税务系统同步发送至本邮箱，也可登录电子税务局 App「税务数字账户」下载。",
        )
    except Exception as exc:
        LOGGER.error("invoice issued email failed: %s", exc)   # 邮件失败不阻塞回填
```

要点：
1. **幂等判断用 UPDATE 前的旧 status**（L1157 取出的 `invoice` 行）——你把同一张票重复标 issued 不重复发信；pending→issued→pending→issued 这类操作重发一次可接受
2. **不承诺附件**：数电票由税务侧自动交付 receive_email（开票时填的），站内这封只是确认+留档；措辞照上
3. `update_invoice` 是 async def（L1150），`await send_email` 直接可用

## 5. 验收清单

**A1 导出**
- [ ] pending 订单导出：列序/金额两位小数/抬头类型中文映射正确
- [ ] Excel 打开无乱码（BOM 生效）、抬头含逗号/引号不串列、以 `=` 开头的恶意抬头在 Excel 中不被当公式执行
- [ ] 无 pending 时导出仅表头行，HTTP 200
- [ ] 无 ADMIN_TOKEN → 401；feedback 导出行为不变（回归）

**A2 UI**
- [ ] 发票申请 tab 显示导出按钮，其他 tab 不显示；下载的 CSV 与 curl 结果一致
- [ ] pending 行有开具按钮，issued/rejected 行没有
- [ ] 票号留空提交被前端拦截；填票号提交后行状态变 issued 且按钮消失（refresh 后仍在）
- [ ] 开具后用户端 `GET /api/v1/invoices/mine` 能看到 status=issued、invoice_number、invoice_url

**A3 邮件**
- [ ] 首次置 issued 收到邮件，内容含订单号/票号/链接（有则含）
- [ ] 重复标 issued 不重复发信；置 rejected 不发信
- [ ] SMTP 故障时回填接口仍返回 200，日志出现 invoice issued email failed

**回归**
- [ ] `POST /api/v1/invoices`、`GET /api/v1/invoices/mine`、后台其他 tab、feedback 导出全部不受影响
- [ ] 后台登录/退出/搜索功能不变

## 6. 实施后日常 SOP（操作手册）

1. 后台 → 发票申请 tab → 点「导出待开票 CSV」（或搜索框输 pending 核对数量）
2. 北京电子税务局【蓝字发票开具】照 CSV 逐张开（品名：信息技术服务\*软件技术服务；交付邮箱填 CSV「接收邮箱」列）
3. 回后台逐行点「开具」→ 填数电票号码（+链接）→ 提交 → 用户自动收到站内确认邮件，税务侧同时已把 PDF/OFD 发到其邮箱
4. 月末：后台搜索 issued 与税务数字账户对账

前置依赖：你的个体户税务户档 + 数电票核定办妥前，「蓝字发票开具」不可用——线上流程与办税两线并行互不阻塞。
