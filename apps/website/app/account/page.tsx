"use client";

import { useEffect, useRef, useState } from "react";
import { DisabledButton } from "@/components/disabled-button";
import {
  cancelInvoice,
  clearSessionToken,
  fetchCurrentUser,
  fetchDeviceTransfers,
  fetchMyInvoices,
  fetchMyTrial,
  fetchMyOrders,
  fetchNotifications,
  hasSessionToken,
  logout,
  lookupOrder,
  markNotificationsRead,
  requestCode,
  requestDeviceTransfer,
  setSessionToken,
  verifyCode,
  type CurrentUser,
  type DeviceTransfer,
  type Invoice,
  type Order,
  type Refund,
  requestInvoice,
  requestRefund,
  type Trial,
} from "@/lib/api";

function fmtTime(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtDate(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit" });
}

function orderStatusMeta(order: Order) {
  if (order.status === "cancelled") return { className: "status-muted", label: "已取消" };
  if (order.status === "refunded") return { className: "status-muted", label: "已退款" };
  if (order.refund_status === "pending") return { className: "status-pending", label: "退款审核中" };
  if (order.refund_status === "rejected") return { className: "status-alert", label: "退款被驳回" };
  if (order.status === "paid") return { className: "status-done", label: "已支付" };
  return { className: "status-muted", label: order.status };
}

function invoiceStatusLabel(status: Invoice["status"]) {
  if (status === "issued") return "已开具";
  if (status === "rejected") return "已驳回";
  if (status === "cancelled") return "已撤销";
  return "待开具";
}

function InvoiceDetails({ invoice, onCancel, unread = false }: { invoice: Invoice; onCancel?: (invoice: Invoice) => void; unread?: boolean }) {
  return (
    <details className="invoice-details">
      <summary>{unread && <span className="notify-dot" aria-label="有状态更新" />}开票信息 · {invoiceStatusLabel(invoice.status)} · ¥{(invoice.amount_cents / 100).toFixed(2)}</summary>
      {invoice.status === "issued" && (
        <p className="invoice-issued-tip" role="status">
          发票已开具，请前往 <b>{invoice.receive_email}</b> 邮箱查收。税务系统会把数电票下载链接发送到该邮箱，若未收到请先检查垃圾邮件。
        </p>
      )}
      <p>申请编号：{invoice.invoice_no}</p>
      <p>开票金额：¥{(invoice.amount_cents / 100).toFixed(2)}</p>
      <p>抬头：{invoice.title}（{invoice.title_type === "company" ? "单位" : "个人"}）</p>
      <p>发票类型：{invoice.invoice_type === "special" ? "增值税专用发票" : "电子普通发票"}</p>
      {invoice.taxpayer_id && <p>纳税人识别号：{invoice.taxpayer_id}</p>}
      <p>接收邮箱：{invoice.receive_email}</p>
      <p>申请时间：{fmtTime(invoice.created_at)}</p>
      {invoice.invoice_number && <p>数电票号码：{invoice.invoice_number}</p>}
      {invoice.invoice_url && (
        <p>发票链接：<a href={invoice.invoice_url} target="_blank" rel="noreferrer">{invoice.invoice_url}</a></p>
      )}
      {invoice.issued_at && <p>开具时间：{fmtTime(invoice.issued_at)}</p>}
      {invoice.status === "rejected" && invoice.reject_reason && <p>驳回原因：{invoice.reject_reason}</p>}
      {invoice.status === "rejected" && (
        (invoice.reject_count ?? 0) >= 2
          ? <p>已驳回 2 次，不可再次提交，请联系支持邮箱</p>
          : <p>可在订单卡片中修改信息后重新提交一次</p>
      )}
      {invoice.status === "pending" && onCancel && (
        <button className="btn btn-ghost" type="button" onClick={() => onCancel(invoice)}>撤销申请</button>
      )}
    </details>
  );
}

function RefundDetails({ refund }: { refund: Refund }) {
  const label = refund.status === "approved" ? "已退款" : refund.status === "rejected" ? "已驳回" : "审核中";
  return (
    <details className="refund-details">
      <summary>退款信息 · {label} · ¥{(refund.amount_cents / 100).toFixed(2)}</summary>
      <p>申请编号：{refund.refund_no}</p>
      <p>当前状态：{label}</p>
      <p>申请时间：{fmtTime(refund.created_at)}</p>
      {refund.reason && <p>退款原因：{refund.reason}</p>}
      {refund.handled_note && <p>处理说明：{refund.handled_note}</p>}
    </details>
  );
}

function OrderCard({
  order,
  invoices = [],
  refunds = [],
  onInvoice,
  onRefund,
  onCancelInvoice,
  unreadInvoiceNos = [],
}: {
  order: Order;
  invoices?: Invoice[];
  refunds?: Refund[];
  onInvoice?: () => void;
  onRefund?: (code: string, amountCents: number) => void;
  onCancelInvoice?: (invoice: Invoice) => void;
  unreadInvoiceNos?: string[];
}) {
  const paid = order.status === "paid";
  const status = orderStatusMeta(order);
  const [copiedCode, setCopiedCode] = useState("");
  // 管理员赠送订单没有实际支付，不支持退款
  const giftOrder = order.payment_provider === "gift";
  const codes = order.activation_codes?.length
    ? order.activation_codes
    : order.activation_code
      ? [{
          code: order.activation_code,
          slot: 1,
          device_limit: 1,
          activated_devices: order.activated_devices || 0,
          amount_cents: order.amount_cents,
        }]
      : [];
  const invoiceableFromCodes = codes.reduce(
    (total, code) => total + (code.activated_devices > 0 ? code.amount_cents : 0), 0);
  const invoicedFromList = invoices
    .filter((invoice) => invoice.status === "pending" || invoice.status === "issued")
    .reduce((total, invoice) => total + invoice.amount_cents, 0);
  const invoiceRemaining = order.invoice_remaining_cents ?? Math.max(0, invoiceableFromCodes - invoicedFromList);
  const pendingInvoice = order.has_pending_invoice ?? invoices.some((invoice) => invoice.status === "pending");
  const hasIssuedInvoice = invoices.some((invoice) => invoice.status === "issued");
  const latestInvoice = [...invoices].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const latestRejected = latestInvoice?.status === "rejected" ? latestInvoice : undefined;
  const resubmitBlocked = Boolean(latestRejected && (latestRejected.reject_count ?? 0) >= 2);
  const invoiceLabel = resubmitBlocked
    ? "不可再申请开票"
    : pendingInvoice
      ? "开票处理中"
      : invoiceRemaining > 0
        ? `${latestRejected ? "重新申请开票" : hasIssuedInvoice ? "申请剩余开票" : "申请开票"} · ¥${(invoiceRemaining / 100).toFixed(2)}`
        : hasIssuedInvoice
          ? "重新开票"
          : "申请开票";
  const invoiceDisabledReason = "激活码未使用（下载客户端后可激活使用），不支持开票";

  const copyCode = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code);
    } catch {
      const helper = document.createElement("textarea");
      helper.value = code;
      document.body.appendChild(helper);
      helper.select();
      document.execCommand("copy");
      helper.remove();
    }
    setCopiedCode(code);
    window.setTimeout(() => setCopiedCode(""), 1600);
  };

  return (
    <article className="order-card">
      <div className="order-card-main">
        <div className="order-card-head">
          <b className="order-amount">{(order.amount_cents / 100).toFixed(2)} {order.currency}</b>
          <em className={`order-status ${status.className}`}>{status.label}</em>
        </div>
        <div className="order-info">
          <p><span>订单号码：</span><b>{order.order_no}</b></p>
          <p><span>下单邮箱：</span><b>{order.email}</b></p>
          <p><span>下单时间：</span><b>{fmtTime(order.created_at)}</b></p>
          {order.paid_at && <p><span>支付时间：</span><b>{fmtTime(order.paid_at)}</b></p>}
          {order.last_activated_at && <p><span>激活时间：</span><b>{fmtTime(order.last_activated_at)}</b></p>}
        </div>
        {onInvoice && (
          <div className="order-actions order-actions-main">
            {pendingInvoice || resubmitBlocked || (!hasIssuedInvoice && invoiceRemaining <= 0) ? (
              <DisabledButton
                className="btn btn-dark"
                type="button"
                disabled
                disabledReason={
                  pendingInvoice
                    ? "开票申请已提交，请等待处理结果"
                    : resubmitBlocked
                      ? "该发票申请已驳回两次，不再支持重新提交，请联系支持邮箱"
                      : invoiceDisabledReason
                }
              >
                {invoiceLabel}
              </DisabledButton>
            ) : (
              <button
                className={`btn ${invoiceRemaining > 0 ? "btn-dark" : "btn-ghost"}`}
                type="button"
                onClick={onInvoice}
              >
                {invoiceLabel}
              </button>
            )}
          </div>
        )}
      </div>
      {paid && codes.map((code) => {
        const used = code.activated_devices > 0;
        const refund = refunds.find((item) => item.activation_code === code.code);
        const refunded = Boolean(code.refunded) || refund?.status === "approved";
        const refundPending = refund?.status === "pending";
        const refundRejected = refund?.status === "rejected";
        return (
          <div className="order-code-block" key={code.code}>
            <div className="order-code-head">
              <span className="order-code-label">
                激活码{codes.length > 1 ? ` ${code.slot}/${codes.length}` : ""}（{giftOrder ? "管理员赠送" : "激活后不支持退款"}）
              </span>
              <em className={`order-status ${refunded ? "status-muted" : refundPending ? "status-pending" : used ? "status-done" : "status-muted"}`}>
                {refunded
                  ? "已退款"
                  : refundPending
                    ? "退款审核中"
                    : used
                      ? (code.device_limit > 1 ? `已激活 ${code.activated_devices}/${code.device_limit} 台` : "已使用")
                      : "未激活"}
              </em>
            </div>
            <div className="order-code-row">
              <code className={used || refunded ? "order-code-used" : undefined}>{code.code}</code>
              <button
                className={`copy-code${copiedCode === code.code ? " copied" : ""}`}
                type="button"
                onClick={() => void copyCode(code.code)}
                aria-label="复制激活码"
                title={copiedCode === code.code ? "已复制" : "复制激活码"}
              >
                {copiedCode === code.code ? (
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>
                ) : (
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>
                )}
              </button>
            </div>
            {giftOrder && !used && !refunded && (
              <div className="order-code-foot">
                <span className="order-code-amount">管理员赠送的激活码不支持退款</span>
              </div>
            )}
            {onRefund && !used && !refunded && !giftOrder && (
              <div className="order-code-foot">
                {refundPending ? (
                  <span className="order-code-amount">退款审核中，请等待处理</span>
                ) : (
                  <button
                    className="btn btn-ghost order-code-invoice"
                    type="button"
                    onClick={() => onRefund(code.code, code.amount_cents)}
                  >
                    {refundRejected ? "重新申请退款" : "申请退款"} · ¥{(code.amount_cents / 100).toFixed(2)}
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}
      {(refunds.length > 0 || invoices.length > 0) && (
        <div className={`order-extra${refunds.length > 0 && invoices.length > 0 ? " two-col" : ""}`}>
          {refunds.length > 0 && (
            <div className="order-extra-col">
              {refunds.map((refund) => <RefundDetails key={refund.refund_no} refund={refund} />)}
            </div>
          )}
          {invoices.length > 0 && (
            <div className="order-extra-col">
              {invoices.map((invoice) => (
                <InvoiceDetails
                  key={invoice.invoice_no}
                  invoice={invoice}
                  onCancel={onCancelInvoice}
                  unread={unreadInvoiceNos.includes(invoice.invoice_no)}
                />
              ))}
            </div>
          )}
        </div>
      )}
      {!codes.length && order.refund_status && (
        <div className="order-refund">
          <details className="refund-details">
            <summary>查看退款详情</summary>
            <p>申请编号：{order.refund_no || "-"}</p>
            <p>
              当前状态：
              {order.refund_status === "pending" ? "审核中" : order.refund_status === "approved" ? "已退款" : "已驳回"}
            </p>
            {order.refund_created_at && <p>申请时间：{fmtTime(order.refund_created_at)}</p>}
            {order.refund_reason && <p>退款原因：{order.refund_reason}</p>}
            {order.refund_note && <p>处理说明：{order.refund_note}</p>}
          </details>
        </div>
      )}
    </article>
  );
}

export default function AccountPage() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [unreadInvoiceNos, setUnreadInvoiceNos] = useState<string[]>([]);
  const [trial, setTrial] = useState<Trial | null>(null);
  const [invoiceTitleType, setInvoiceTitleType] = useState<"personal" | "company">("company");
  const [invoiceType, setInvoiceType] = useState<"normal" | "special">("normal");
  const [invoiceTitle, setInvoiceTitle] = useState("");
  const [taxpayerId, setTaxpayerId] = useState("");
  const [receiveEmail, setReceiveEmail] = useState("");
  const [invoicePhone, setInvoicePhone] = useState("");
  const [invoiceRemark, setInvoiceRemark] = useState("");
  const [invoiceAgree, setInvoiceAgree] = useState(false);
  const [invoiceStatus, setInvoiceStatus] = useState("");
  const [invoiceError, setInvoiceError] = useState(false);
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [showCode, setShowCode] = useState(false);
  const [authStatus, setAuthStatus] = useState("");
  const [authError, setAuthError] = useState(false);
  const [lookupEmail, setLookupEmail] = useState("");
  const [lookupOrderNo, setLookupOrderNo] = useState("");
  const [lookupResult, setLookupResult] = useState<{ order?: Order; message?: string }>({});
  const [busy, setBusy] = useState(false);
  const [invoiceTarget, setInvoiceTarget] = useState<{ order_no: string; email: string; amount_cents: number } | null>(null);
  const [refundTarget, setRefundTarget] = useState<{ order_no: string; activation_code: string; email: string; amount_cents: number } | null>(null);
  const [refundReason, setRefundReason] = useState("");
  const [refundMsg, setRefundMsg] = useState("");
  const [refundErr, setRefundErr] = useState(false);
  const [transferOrderNo, setTransferOrderNo] = useState("");
  const [transferEmail, setTransferEmail] = useState("");
  const [transferCode, setTransferCode] = useState("");
  const [transferReason, setTransferReason] = useState("");
  const [transferMsg, setTransferMsg] = useState("");
  const [transferErr, setTransferErr] = useState(false);
  const [transferBusy, setTransferBusy] = useState(false);
  const [transfers, setTransfers] = useState<DeviceTransfer[]>([]);
  const [toast, setToast] = useState("");
  const toastTimer = useRef<number | null>(null);

  const showToast = (message: string) => {
    setToast(message);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(""), 3000);
  };

  useEffect(() => () => {
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
  }, []);

  // 未登录从头部「订单查询」进入时，直接定位到游客订单查询区块
  useEffect(() => {
    if (user || window.location.hash !== "#guest-orders") return;
    document.getElementById("guest-orders")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [user]);

  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim());
  const codeValid = /^\d{6}$/.test(code.trim());
  const invoiceReady =
    Boolean(invoiceTarget)
    && invoiceTitle.trim().length > 0
    && (invoiceTitleType === "personal" || /^[0-9A-Z]{15,20}$/.test(taxpayerId.trim()))
    && (invoiceType === "normal" || invoiceTitleType === "company")
    && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test((receiveEmail.trim() || user?.email || "").trim())
    && invoiceAgree;
  const lookupReady = lookupOrderNo.trim().length > 0 && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(lookupEmail.trim());
  const transferEmailValue = (transferEmail || user?.email || "").trim();
  const transferReady =
    transferOrderNo.trim().length > 0
    && transferCode.trim().length > 0
    && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(transferEmailValue);
  const invoiceDisabledReason = !invoiceTarget
    ? "请先选择需要开票的订单"
    : !invoiceTitle.trim()
      ? (invoiceTitleType === "company" ? "请填写单位名称" : "请填写个人姓名")
      : invoiceTitleType === "company" && !/^[0-9A-Z]{15,20}$/.test(taxpayerId.trim())
        ? "请填写正确的纳税人识别号"
        : !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test((receiveEmail.trim() || user?.email || "").trim())
          ? "请填写有效的接收邮箱"
          : !invoiceAgree
            ? "请勾选开票信息确认"
            : "";

  const loadInvoiceNotifications = async () => {
    if (!hasSessionToken()) {
      setUnreadInvoiceNos([]);
      return;
    }
    try {
      const result = await fetchNotifications();
      setUnreadInvoiceNos(result.invoice_nos);
      if (result.invoice_count > 0) await markNotificationsRead("invoice");
    } catch {
      setUnreadInvoiceNos([]);
    }
  };

  const loadUser = async () => {
    if (!hasSessionToken()) return;
    try {
      const me = await fetchCurrentUser();
      setUser(me.user);
      const result = await fetchMyOrders();
      setOrders(result.orders.filter((item) => item.status !== "pending"));
      const invoiceResult = await fetchMyInvoices();
      setInvoices(invoiceResult.invoices);
      const trialResult = await fetchMyTrial();
      setTrial(trialResult.trial);
      await loadInvoiceNotifications();
    } catch {
      clearSessionToken();
      setUser(null);
    }
  };

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      if (!hasSessionToken()) return;
      try {
        const me = await fetchCurrentUser();
        const result = await fetchMyOrders();
        if (cancelled) return;
        setUser(me.user);
        setOrders(result.orders.filter((item) => item.status !== "pending"));
        const invoiceResult = await fetchMyInvoices();
        const trialResult = await fetchMyTrial();
        if (cancelled) return;
        setInvoices(invoiceResult.invoices);
        setTrial(trialResult.trial);
        await loadInvoiceNotifications();
      } catch {
        if (!cancelled) clearSessionToken();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const sendCode = async () => {
    if (!email.trim()) return;
    setBusy(true);
    try {
      const result = await requestCode(email.trim());
      setShowCode(true);
      setAuthStatus(result.mode === "signup" ? "验证码已发送；验证后自动创建账号。" : "验证码已发送；验证后登录并关联历史订单。");
      setAuthError(false);
    } catch (error) {
      setAuthStatus(error instanceof Error ? error.message : "请求失败");
      setAuthError(true);
    } finally {
      setBusy(false);
    }
  };

  const verify = async () => {
    setBusy(true);
    try {
      const result = await verifyCode(email.trim(), code.trim());
      setSessionToken(result.token);
      setAuthStatus(result.is_new_user ? "账号已创建，已自动开通 3 天试用。" : "登录成功。");
      setAuthError(false);
      await loadUser();
    } catch (error) {
      setAuthStatus(error instanceof Error ? error.message : "请求失败");
      setAuthError(true);
    } finally {
      setBusy(false);
    }
  };

  const signOut = async () => {
    try {
      await logout();
    } catch {
    } finally {
      clearSessionToken();
      window.location.reload();
    }
  };

  const findOrder = async () => {
    try {
      const result = await lookupOrder(lookupEmail.trim(), lookupOrderNo.trim());
      if (result.order.status === "pending") {
        setLookupResult({ message: "该订单尚未支付，请返回购买页重新发起付款。" });
        return;
      }
      setLookupResult({ order: result.order });
      setTransferOrderNo(result.order.order_no);
      setTransferEmail(result.order.email);
      await loadTransfers(result.order.order_no, result.order.email);
    } catch (error) {
      setLookupResult({ message: error instanceof Error ? error.message : "查询失败" });
    }
  };

  const openRefund = (order: Order, code: string, amountCents: number) => {
    setRefundTarget({ order_no: order.order_no, activation_code: code, email: order.email, amount_cents: amountCents });
    setRefundReason("");
    setRefundMsg("");
    setRefundErr(false);
  };

  const submitRefund = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!refundTarget) return;
    setRefundMsg("提交中…");
    setRefundErr(false);
    try {
      const result = await requestRefund({
        order_no: refundTarget.order_no,
        activation_code: refundTarget.activation_code,
        email: refundTarget.email,
        reason: refundReason.trim(),
      });
      setRefundTarget(null);
      setRefundMsg("");
      showToast(result.auto_refunded
        ? `退款完成：${result.message}（申请编号 ${result.refund.refund_no}），款项 1-3 个工作日到账。`
        : `退款申请已提交（申请编号 ${result.refund.refund_no}）：${result.message || "等待人工审核"}`);
      if (user) await loadUser();
      else await findOrder();
    } catch (error) {
      setRefundErr(true);
      setRefundMsg(error instanceof Error ? error.message : "退款申请失败");
    }
  };

  const openInvoice = (order: Order, amountCents: number, existing?: Invoice) => {
    setInvoiceTarget({ order_no: order.order_no, email: order.email, amount_cents: amountCents });
    setInvoiceTitleType(existing?.title_type ?? "company");
    setInvoiceType(existing?.invoice_type ?? "normal");
    setInvoiceTitle(existing?.title ?? "");
    setTaxpayerId(existing?.taxpayer_id ?? "");
    setReceiveEmail(existing?.receive_email || user?.email || order.email);
    setInvoicePhone(existing?.phone ?? "");
    setInvoiceRemark(existing?.remark ?? "");
    setInvoiceAgree(false);
    setInvoiceStatus("");
    setInvoiceError(false);
  };

  const invoiceFor = (order: Order, orderInvoices: Invoice[]) => {
    const remaining = order.invoice_remaining_cents ?? 0;
    if (remaining <= 0 && orderInvoices.some((invoice) => invoice.status === "issued")) {
      showToast("当前已激活的激活码已全部开票，如需重新开票请联系 15340997323@189.cn");
      return;
    }
    const rejected = orderInvoices.find((invoice) => invoice.status === "rejected");
    openInvoice(order, remaining, rejected);
  };

  const submitInvoice = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!invoiceTarget) {
      showToast("请先选择需要开票的订单");
      return;
    }
    if (!invoiceReady) {
      showToast(invoiceDisabledReason || "请完善开票信息");
      return;
    }
    setInvoiceStatus("提交中…");
    setInvoiceError(false);
    try {
      const result = await requestInvoice({
        order_no: invoiceTarget.order_no,
        email: invoiceTarget.email,
        title_type: invoiceTitleType,
        invoice_type: invoiceType,
        title: invoiceTitle.trim(),
        taxpayer_id: taxpayerId.trim(),
        receive_email: receiveEmail.trim() || user?.email || "",
        phone: invoicePhone.trim(),
        remark: invoiceRemark.trim(),
        agree: invoiceAgree,
      });
      setInvoiceTarget(null);
      setInvoiceStatus("");
      showToast(`发票申请已提交，申请编号 ${result.invoice.invoice_no}`);
      if (user) {
        const invoiceResult = await fetchMyInvoices();
        setInvoices(invoiceResult.invoices);
      } else if (lookupResult.order) {
        await findOrder();
      }
    } catch (error) {
      setInvoiceStatus(error instanceof Error ? error.message : "发票申请失败");
      setInvoiceError(true);
    }
  };

  const cancelInvoiceRequest = async (order: Order, invoice: Invoice) => {
    if (!window.confirm(`确认撤销开票申请 ${invoice.invoice_no}？`)) return;
    try {
      await cancelInvoice(invoice.invoice_no, order.email);
      showToast("开票申请已撤销");
      if (user) await loadUser();
      else await findOrder();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "撤销开票申请失败");
    }
  };

  const submitTransfer = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!transferReady) return;
    setTransferBusy(true);
    setTransferErr(false);
    setTransferMsg("提交中…");
    try {
      const result = await requestDeviceTransfer({
        order_no: transferOrderNo.trim().toUpperCase(),
        activation_code: transferCode.trim().toUpperCase(),
        email: transferEmailValue,
        reason: transferReason.trim(),
      });
      setTransferMsg(
        result.already_pending
          ? `该激活码已有待审核的换机申请（申请编号 ${result.transfer.transfer_no}），请耐心等待审核结果。`
          : `换机申请已提交，申请编号 ${result.transfer.transfer_no}。审核通过后原设备会自动失效，你在新设备输入同一激活码即可继续使用剩余天数。`,
      );
      await loadTransfers(transferOrderNo, transferEmailValue);
    } catch (error) {
      setTransferErr(true);
      setTransferMsg(error instanceof Error ? error.message : "换机申请提交失败");
    } finally {
      setTransferBusy(false);
    }
  };

  const loadTransfers = async (orderNo: string, mail: string) => {
    try {
      const result = await fetchDeviceTransfers(orderNo.trim().toUpperCase(), mail.trim());
      setTransfers(result.transfers);
    } catch {
      setTransfers([]);
    }
  };

  const license = user?.license;
  const invoiceByOrder = new Map<string, Invoice[]>();
  for (const invoice of invoices) {
    const list = invoiceByOrder.get(invoice.order_no) ?? [];
    list.push(invoice);
    invoiceByOrder.set(invoice.order_no, list);
  }
  return (
    <div className="page-plain account-page">
      <div className="container narrow account-container">
        <h1>登录 / 订单</h1>
        <p className="legal-updated">使用邮箱验证码登录。游客订单会按相同邮箱自动关联。</p>
        {user ? (
          <section className="account-section">
            <h2>我的账号</h2>
            <p>{user.email}</p>
            <p className="legal-updated">最近登录：{fmtTime(user.last_login_at) || "-"}</p>
            {license?.activated && (
              <div className="account-license">
                <p>
                  <span>授权状态：</span>
                  <b>
                    {license.permanent
                      ? "已激活 · 永久"
                      : license.expired
                        ? "已过期"
                        : `已激活 · 剩余 ${license.days_left} 天`}
                  </b>
                </p>
                {license.expires_at && <p><span>到期时间：</span><b>{fmtDate(license.expires_at)}</b></p>}
                {!license.permanent && !license.expired && (license.days_left ?? 0) <= 7 && (
                  <p className="license-expiry-tip" role="status">
                    {license.days_left === 0
                      ? "授权即将在今天到期，到期后客户端将停止使用，请尽快续费。"
                      : `授权将在 ${license.days_left} 天后到期，到期后客户端将停止使用，请及时续费。`}
                    <a className="btn btn-primary license-renew-btn" href="/buy">立即续费</a>
                  </p>
                )}
              </div>
            )}
            {!license?.activated && <p className="legal-updated">授权状态：未激活</p>}
            {trial && (
              <p className="legal-updated">
                试用期：
                {trial.status === "activated" ? "已激活" : trial.status === "issued" ? "已开通" : "已登记"}
                {trial.status === "activated" ? (
                  <>
                    {trial.expires_at && ` · 到期 ${fmtDate(trial.expires_at)}`}
                    {` · ${trial.days_left > 0 ? `剩余 ${trial.days_left} 天` : "已到期"}`}
                  </>
                ) : (
                  ` · 激活后开始计算 ${trial.duration_days} 天`
                )}
                {trial.code && <> · 激活码：<code className="trial-code">{trial.code}</code></>}
              </p>
            )}
            <button className="btn btn-ghost" type="button" onClick={signOut}>退出登录</button>
          </section>
        ) : (
          <section className="account-section">
            <h2>邮箱验证码登录</h2>
            <label className="field"><span>邮箱</span><input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            {showCode && <label className="field"><span>验证码</span><input inputMode="numeric" maxLength={6} value={code} onChange={(event) => setCode(event.target.value)} /></label>}
            {!showCode ? (
              <DisabledButton
                className="btn btn-primary"
                type="button"
                disabled={busy || !emailValid}
                disabledReason={busy ? "正在发送，请稍候" : "请先填写有效的邮箱地址"}
                onClick={sendCode}
              >
                发送验证码
              </DisabledButton>
            ) : (
              <DisabledButton
                className="btn btn-primary"
                type="button"
                disabled={busy || !codeValid}
                disabledReason={busy ? "正在验证，请稍候" : "请输入 6 位邮箱验证码"}
                onClick={verify}
              >
                验证并登录
              </DisabledButton>
            )}
            <p className="legal-updated" style={{ color: authError ? "#b91c1c" : undefined }}>{authStatus}</p>
          </section>
        )}
        {user && (
          <section className="account-section">
            <h2>我的订单</h2>
            <div className="order-list">
              {orders.length
                ? orders.map((order) => (
                    <OrderCard
                      key={order.order_no}
                      order={order}
                      invoices={invoiceByOrder.get(order.order_no) ?? order.invoices}
                      refunds={order.refunds}
                      onInvoice={order.status === "paid"
                        ? () => invoiceFor(order, invoiceByOrder.get(order.order_no) ?? order.invoices ?? [])
                        : undefined}
                      onRefund={order.status === "paid"
                        ? (code, amountCents) => openRefund(order, code, amountCents)
                        : undefined}
                      onCancelInvoice={order.status === "paid"
                        ? (invoice) => void cancelInvoiceRequest(order, invoice)
                        : undefined}
                      unreadInvoiceNos={unreadInvoiceNos}
                    />
                  ))
                : <p>暂无订单。</p>}
            </div>
          </section>
        )}
        <section className="account-section" id="device-transfer">
          <h2>换机申请</h2>
          <p className="legal-updated">
            一个激活码只能绑定一台设备。更换电脑时提交申请，管理员审核通过后原设备会自动失效，
            在新设备输入同一激活码即可继续使用剩余天数，到期时间保持不变。
          </p>
          <form onSubmit={submitTransfer}>
            <label className="field">
              <span>订单号</span>
              <input placeholder="BR-YYYYMMDD-000000" value={transferOrderNo} onChange={(event) => setTransferOrderNo(event.target.value)} />
            </label>
            <label className="field">
              <span>下单邮箱</span>
              <input
                type="email"
                autoComplete="email"
                value={transferEmailValue}
                readOnly={Boolean(user)}
                onChange={(event) => setTransferEmail(event.target.value)}
              />
            </label>
            <label className="field">
              <span>激活码</span>
              <input placeholder="SX-XXXX-XXXX-XXXX" value={transferCode} onChange={(event) => setTransferCode(event.target.value.toUpperCase())} />
            </label>
            <label className="field">
              <span>申请说明（可选）</span>
              <textarea rows={2} maxLength={300} value={transferReason} onChange={(event) => setTransferReason(event.target.value)} />
            </label>
            {transferMsg && (
              <p className="legal-updated" style={{ color: transferErr ? "#b91c1c" : "#15803d", fontWeight: 700 }}>{transferMsg}</p>
            )}
            <DisabledButton
              className="btn btn-primary"
              type="submit"
              disabled={!transferReady || transferBusy}
              disabledReason={transferBusy ? "正在提交，请稍候" : "请填写订单号、下单邮箱与激活码"}
            >
              提交换机申请
            </DisabledButton>
          </form>
          {transfers.length > 0 && (
            <div className="order-list">
              {transfers.map((item) => {
                const label = item.status === "approved" ? "已通过" : item.status === "rejected" ? "已驳回" : "待审核";
                return (
                  <div key={item.transfer_no} className="transfer-item">
                    <p>
                      <b>{item.transfer_no}</b>
                      <span className={`status-chip ${item.status === "approved" ? "status-done" : item.status === "rejected" ? "status-alert" : "status-pending"}`}>{label}</span>
                    </p>
                    <p className="legal-updated">激活码：{item.activation_code} · 提交时间：{fmtTime(item.created_at)}</p>
                    {item.handled_at && <p className="legal-updated">处理时间：{fmtTime(item.handled_at)}</p>}
                    {item.admin_note && <p className="legal-updated">处理说明：{item.admin_note}</p>}
                    {item.status === "approved" && (
                      <p className="legal-updated">原设备已解绑，请在新设备输入该激活码完成激活。</p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>
        {invoiceTarget && (
          <div
            className="modal-mask"
            onMouseDown={(event) => {
              if (event.target === event.currentTarget) setInvoiceTarget(null);
            }}
          >
            <div className="refund-modal invoice-modal" role="dialog" aria-modal="true" aria-labelledby="invoiceTitle">
              <button className="modal-close" type="button" aria-label="关闭" onClick={() => setInvoiceTarget(null)}>×</button>
              <h2 id="invoiceTitle">申请数电票</h2>
              <p className="refund-order">订单 {invoiceTarget.order_no}</p>
              <div className="refund-amount">
                <span>开票金额</span>
                <b>¥{(invoiceTarget.amount_cents / 100).toFixed(2)}</b>
              </div>
              <form onSubmit={submitInvoice}>
                <label className="field"><span>抬头类型</span>
                  <select
                    value={invoiceTitleType}
                    onChange={(event) => {
                      const next = event.target.value as "personal" | "company";
                      setInvoiceTitleType(next);
                      if (next === "personal") setInvoiceType("normal");
                    }}
                  >
                    <option value="company">单位（企业 / 个体工商户）</option>
                    <option value="personal">个人</option>
                  </select>
                </label>
                <label className="field"><span>发票类型</span>
                  <select value={invoiceType} onChange={(event) => setInvoiceType(event.target.value as "normal" | "special")}>
                    <option value="normal">电子普通发票</option>
                    <option value="special" disabled={invoiceTitleType === "personal"}>增值税专用发票</option>
                  </select>
                </label>
                <label className="field"><span>{invoiceTitleType === "company" ? "单位名称" : "个人姓名"}</span>
                  <input required maxLength={200} value={invoiceTitle} onChange={(event) => setInvoiceTitle(event.target.value)} />
                </label>
                {invoiceTitleType === "company" && (
                  <label className="field"><span>纳税人识别号</span>
                    <input required maxLength={18} value={taxpayerId} onChange={(event) => setTaxpayerId(event.target.value.toUpperCase())} />
                  </label>
                )}
                <label className="field"><span>接收邮箱</span>
                  <input type="email" autoComplete="email" required value={receiveEmail} onChange={(event) => setReceiveEmail(event.target.value)} />
                </label>
                <label className="field"><span>手机号（用于接收开票通知，可选）</span>
                  <input maxLength={40} value={invoicePhone} onChange={(event) => setInvoicePhone(event.target.value)} />
                </label>
                <label className="field"><span>备注（可选）</span>
                  <textarea rows={3} maxLength={300} value={invoiceRemark} onChange={(event) => setInvoiceRemark(event.target.value)} />
                </label>
                <label className="check-inline">
                  <input type="checkbox" required checked={invoiceAgree} onChange={(event) => setInvoiceAgree(event.target.checked)} />
                  <span>我确认发票信息准确，并同意用于开具数电票。</span>
                </label>
                {invoiceStatus && (
                  <p className="legal-updated" style={{ color: invoiceError ? "#b91c1c" : "#15803d", fontWeight: 700 }}>{invoiceStatus}</p>
                )}
                <div className="order-actions">
                  <DisabledButton
                    className="btn btn-primary"
                    type="submit"
                    disabled={!invoiceReady}
                    disabledReason={invoiceDisabledReason || "请完善开票信息"}
                  >
                    提交开票申请
                  </DisabledButton>
                  <button className="btn btn-ghost" type="button" onClick={() => setInvoiceTarget(null)}>取消</button>
                </div>
              </form>
            </div>
          </div>
        )}
        {refundTarget && (
          <div
            className="modal-mask"
            onMouseDown={(event) => {
              if (event.target === event.currentTarget) setRefundTarget(null);
            }}
          >
            <div className="refund-modal" role="dialog" aria-modal="true" aria-labelledby="refundTitle">
              <button className="modal-close" type="button" aria-label="关闭" onClick={() => setRefundTarget(null)}>×</button>
              <h2 id="refundTitle">申请退款</h2>
              <p className="refund-order">订单 {refundTarget.order_no}</p>
              <div className="refund-amount">
                <span>退款金额</span>
                <b>¥{(refundTarget.amount_cents / 100).toFixed(2)}</b>
              </div>
              <p className="refund-warn">
                未激活订单支持付款后 7 天内申请，审核通过后由支付宝原路退回。提交申请后请勿在客户端激活，激活后订单视为已使用，退款申请会被驳回。
              </p>
              <form onSubmit={submitRefund}>
                <label className="field"><span>退款原因（可选）</span>
                  <textarea rows={3} maxLength={500} value={refundReason} onChange={(event) => setRefundReason(event.target.value)} />
                </label>
                {refundMsg && (
                  <p className="legal-updated" style={{ color: refundErr ? "#b91c1c" : "#15803d", fontWeight: 700 }}>{refundMsg}</p>
                )}
                <div className="order-actions">
                  <button className="btn btn-outline" type="submit">提交退款申请</button>
                  <button className="btn btn-ghost" type="button" onClick={() => setRefundTarget(null)}>取消</button>
                </div>
              </form>
            </div>
          </div>
        )}
        {!user && (
          <section className="account-section" id="guest-orders">
            <h2>游客订单查询</h2>
            <p className="legal-updated">如果你没有登录，使用下单邮箱 + 订单号查询。</p>
            <label className="field"><span>订单号</span><input placeholder="BR-YYYYMMDD-000000" value={lookupOrderNo} onChange={(event) => setLookupOrderNo(event.target.value)} /></label>
            <label className="field"><span>下单邮箱</span><input type="email" autoComplete="email" value={lookupEmail} onChange={(event) => setLookupEmail(event.target.value)} /></label>
            <DisabledButton
              className="btn btn-ghost"
              type="button"
              disabled={!lookupReady}
              disabledReason={!lookupOrderNo.trim() ? "请先填写订单号" : "请先填写下单邮箱"}
              onClick={findOrder}
            >
              查询订单
            </DisabledButton>
            <div className="order-list">
              {lookupResult.order && (
                <OrderCard
                  order={lookupResult.order}
                  invoices={lookupResult.order.invoices}
                  refunds={lookupResult.order.refunds ?? []}
                  onInvoice={lookupResult.order.status === "paid"
                    ? () => invoiceFor(lookupResult.order!, lookupResult.order!.invoices ?? [])
                    : undefined}
                  onRefund={lookupResult.order.status === "paid"
                    ? (code, amountCents) => openRefund(lookupResult.order!, code, amountCents)
                    : undefined}
                  onCancelInvoice={lookupResult.order.status === "paid"
                    ? (invoice) => void cancelInvoiceRequest(lookupResult.order!, invoice)
                    : undefined}
                />
              )}
              {lookupResult.message && <p style={{ color: "#b91c1c" }}>{lookupResult.message}</p>}
            </div>
          </section>
        )}
      </div>
      {toast && <div className="site-toast" role="status">{toast}</div>}
    </div>
  );
}
