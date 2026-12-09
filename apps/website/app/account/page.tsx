"use client";

import { useEffect, useState } from "react";
import {
  clearSessionToken,
  fetchCurrentUser,
  fetchMyInvoices,
  fetchMyTrial,
  fetchMyOrders,
  hasSessionToken,
  logout,
  lookupOrder,
  createPayment,
  requestCode,
  setSessionToken,
  verifyCode,
  type CurrentUser,
  type Invoice,
  type Order,
  requestInvoice,
  requestRefund,
  requestTrial,
  type Trial,
} from "@/lib/api";

function fmtTime(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function OrderCard({
  order,
  onPay,
  onInvoice,
  onRefund,
}: {
  order: Order;
  onPay?: () => void;
  onInvoice?: () => void;
  onRefund?: () => void;
}) {
  const paid = order.status === "paid";
  return (
    <article className="order-card">
      <b className="order-no">{order.order_no}</b>
      <span className="order-email">{order.email}</span>
      <span className="order-amount">{(order.amount_cents / 100).toFixed(2)} {order.currency}</span>
      <em className={`order-status ${paid ? "status-ok" : "status-wait"}`}>
        {paid ? "已支付" : order.status === "cancelled" ? "已取消" : order.status === "refunded" ? "已退款" : "未支付"}
      </em>
      {paid && (
        <span className="order-state">
          {order.activated_devices ? `已激活 ${order.activated_devices} 台` : "未激活"}
          {order.refund_status === "pending" && " · 退款审核中"}
          {order.refund_status === "rejected" && ` · 退款被驳回${order.refund_note ? `：${order.refund_note}` : "，可联系支持邮箱"}`}
        </span>
      )}
      <span className="order-time">
        下单 {fmtTime(order.created_at)}
        {order.paid_at ? ` · 支付 ${fmtTime(order.paid_at)}` : ""}
        {order.last_activated_at ? ` · 激活 ${fmtTime(order.last_activated_at)}` : ""}
      </span>
      {paid && order.activation_code && (
        <span className="order-code" style={{ userSelect: "all" }}>
          激活码：<b>{order.activation_code}</b>
          <em className="order-hint">（激活后不支持退款）</em>
        </span>
      )}
      {(onPay || onInvoice || onRefund) && (
        <div className="order-actions">
          {onPay && <button className="btn btn-accent" type="button" onClick={onPay}>去支付</button>}
          {onInvoice && <button className="btn btn-ghost" type="button" onClick={onInvoice}>申请开票</button>}
          {onRefund && <button className="btn btn-ghost" type="button" onClick={onRefund}>申请退款</button>}
        </div>
      )}
    </article>
  );
}

export default function AccountPage() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [trial, setTrial] = useState<Trial | null>(null);
  const [invoiceTitleType, setInvoiceTitleType] = useState<"personal" | "company">("company");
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
  const [refundTarget, setRefundTarget] = useState<{ order_no: string; email: string; amount_cents: number } | null>(null);
  const [refundReason, setRefundReason] = useState("");
  const [refundMsg, setRefundMsg] = useState("");
  const [refundErr, setRefundErr] = useState(false);
  const [orderMsg, setOrderMsg] = useState("");

  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim());
  const codeValid = /^\d{6}$/.test(code.trim());
  const invoiceReady =
    Boolean(invoiceTarget)
    && invoiceTitle.trim().length > 0
    && (invoiceTitleType === "personal" || /^[0-9A-Z]{15,20}$/.test(taxpayerId.trim()))
    && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test((receiveEmail.trim() || user?.email || "").trim())
    && invoiceAgree;
  const lookupReady = lookupOrderNo.trim().length > 0 && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(lookupEmail.trim());

  const loadUser = async () => {
    if (!hasSessionToken()) return;
    try {
      const me = await fetchCurrentUser();
      setUser(me.user);
      const result = await fetchMyOrders();
      setOrders(result.orders);
      const invoiceResult = await fetchMyInvoices();
      setInvoices(invoiceResult.invoices);
      const trialResult = await fetchMyTrial();
      setTrial(trialResult.trial);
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
        setOrders(result.orders);
        const invoiceResult = await fetchMyInvoices();
        const trialResult = await fetchMyTrial();
        if (cancelled) return;
        setInvoices(invoiceResult.invoices);
        setTrial(trialResult.trial);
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
      setLookupResult({ order: result.order });
    } catch (error) {
      setLookupResult({ message: error instanceof Error ? error.message : "查询失败" });
    }
  };

  const applyForTrial = async () => {
    try {
      const result = await requestTrial();
      setTrial(result.trial);
    } catch (error) {
      setInvoiceStatus(error instanceof Error ? error.message : "试用开通失败");
      setInvoiceError(true);
    }
  };

  const openRefund = (order: Order) => {
    setRefundTarget({ order_no: order.order_no, email: order.email, amount_cents: order.amount_cents });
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
        email: refundTarget.email,
        reason: refundReason.trim(),
      });
      if (result.auto_refunded) {
        setRefundErr(false);
        setRefundMsg(`退款完成：${result.message}（申请编号 ${result.refund.refund_no}），款项 1-3 个工作日到账。`);
      } else {
        setRefundErr(false);
        setRefundMsg(`退款申请已提交（${result.refund.refund_no}）：${result.message || "等待人工审核"}`);
      }
      setRefundTarget(null);
      if (user) await loadUser();
      else if (lookupResult.order) setLookupResult({ order: { ...lookupResult.order, refund_status: "pending" } });
    } catch (error) {
      setRefundErr(true);
      setRefundMsg(error instanceof Error ? error.message : "退款申请失败");
    }
  };

  const openInvoice = (order: Order) => {
    setInvoiceTarget({ order_no: order.order_no, email: order.email, amount_cents: order.amount_cents });
    setReceiveEmail(user?.email || order.email);
    setInvoiceTitle("");
    setTaxpayerId("");
    setInvoicePhone("");
    setInvoiceRemark("");
    setInvoiceAgree(false);
    setInvoiceStatus("");
    setInvoiceError(false);
  };

  const payFor = async (order: Order) => {
    setOrderMsg("");
    try {
      const result = await createPayment(order.order_no, order.email);
      if (result.paid) {
        setOrderMsg("该订单已支付。");
        if (user) await loadUser();
        return;
      }
      const win = window.open(result.pay_url, "_blank");
      if (!win) window.location.href = result.pay_url;
      else win.opener = null;
    } catch (error) {
      setOrderMsg(error instanceof Error ? error.message : "发起支付失败");
    }
  };

  const submitInvoice = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!invoiceTarget) return;
    setInvoiceStatus("提交中…");
    setInvoiceError(false);
    try {
      const result = await requestInvoice({
        order_no: invoiceTarget.order_no,
        email: invoiceTarget.email,
        title_type: invoiceTitleType,
        title: invoiceTitle.trim(),
        taxpayer_id: taxpayerId.trim(),
        receive_email: receiveEmail.trim() || user?.email || "",
        phone: invoicePhone.trim(),
        remark: invoiceRemark.trim(),
        agree: invoiceAgree,
      });
      setInvoiceStatus(`发票申请已提交，申请编号 ${result.invoice.invoice_no}。`);
      setInvoiceTarget(null);
      if (user) {
        const invoiceResult = await fetchMyInvoices();
        setInvoices(invoiceResult.invoices);
      }
    } catch (error) {
      setInvoiceStatus(error instanceof Error ? error.message : "发票申请失败");
      setInvoiceError(true);
    }
  };

  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>登录 / 订单</h1>
        <p className="legal-updated">使用邮箱验证码登录。游客订单会按相同邮箱自动关联。</p>
        {user ? (
          <section className="account-section">
            <h2>我的账号</h2>
            <p>{user.email}</p>
            <p className="legal-updated">最近登录：{user.last_login_at || "-"}</p>
            <button className="btn btn-ghost" type="button" onClick={signOut}>退出登录</button>
          </section>
        ) : (
          <section className="account-section">
            <h2>邮箱验证码登录</h2>
            <label className="field"><span>邮箱</span><input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            {showCode && <label className="field"><span>验证码</span><input inputMode="numeric" maxLength={6} value={code} onChange={(event) => setCode(event.target.value)} /></label>}
            {!showCode ? (
              <button className="btn btn-primary" type="button" disabled={busy || !emailValid} onClick={sendCode}>发送验证码</button>
            ) : (
              <button className="btn btn-primary" type="button" disabled={busy || !codeValid} onClick={verify}>验证并登录</button>
            )}
            <p className="legal-updated" style={{ color: authError ? "#b91c1c" : undefined }}>{authStatus}</p>
          </section>
        )}
        {user && (
          <section className="account-section">
            <h2>我的订单</h2>
            {orderMsg && <p className="legal-updated" style={{ color: "#b91c1c" }}>{orderMsg}</p>}
            <div className="order-list">
              {orders.length
                ? orders.map((order) => (
                    <OrderCard
                      key={order.order_no}
                      order={order}
                      onPay={order.status === "pending" ? () => void payFor(order) : undefined}
                      onInvoice={order.status === "paid" ? () => openInvoice(order) : undefined}
                      onRefund={order.status === "paid" && !order.refund_status && !order.activated_devices ? () => openRefund(order) : undefined}
                    />
                  ))
                : <p>暂无订单。</p>}
            </div>
          </section>
        )}
        {user && (
          <section className="account-section">
            <h2>3 天客户端试用</h2>
            {trial ? (
              <div className="legal-summary">
                <b>当前状态：</b>{trial.status === "issued" ? "已开通" : "资格已登记"}
                {trial.expires_at && (
                  <> · 到期时间：{new Date(trial.expires_at).toLocaleDateString("zh-CN")}
                    （{trial.days_left > 0 ? `剩余 ${trial.days_left} 天` : "已到期"}）</>
                )}
                {trial.code && <> · 激活码：<code>{trial.code}</code></>}
                <p>{trial.message}</p>
              </div>
            ) : (
              <p className="legal-updated">注册后会立即开通 3 天客户端试用，无需额外申请。</p>
            )}
            {!trial && <button className="btn btn-primary" type="button" onClick={applyForTrial}>领取 3 天试用</button>}
          </section>
        )}
        {invoiceTarget && (
          <section className="account-section">
            <h2>申请数电票</h2>
            <p className="legal-updated">
              订单 {invoiceTarget.order_no} · ¥{(invoiceTarget.amount_cents / 100).toFixed(2)}
              （金额与订单号已自动带入，个人抬头需姓名；单位抬头需全称和 18 位纳税人识别号）
            </p>
            <form onSubmit={submitInvoice}>
              <label className="field"><span>抬头类型</span>
                <select value={invoiceTitleType} onChange={(event) => setInvoiceTitleType(event.target.value as "personal" | "company")}>
                  <option value="company">单位</option>
                  <option value="personal">个人</option>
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
              <div className="order-actions">
                <button className="btn btn-primary" type="submit" disabled={!invoiceReady}>提交开票申请</button>
                <button className="btn btn-ghost" type="button" onClick={() => setInvoiceTarget(null)}>取消</button>
              </div>
              <p className="legal-updated" style={{ color: invoiceError ? "#b91c1c" : undefined }}>{invoiceStatus}</p>
            </form>
          </section>
        )}
        {refundTarget && (
          <section className="account-section">
            <h2>申请退款</h2>
            <p className="legal-updated">
              订单 {refundTarget.order_no} · ¥{(refundTarget.amount_cents / 100).toFixed(2)}
              （未激活订单支持付款后 7 天内申请，审核通过后由支付宝原路退回）
            </p>
            <p className="refund-warn">提交申请后请勿在客户端激活，激活后订单视为已使用，退款申请会被驳回。</p>
            <form onSubmit={submitRefund}>
              <label className="field"><span>退款原因（可选）</span>
                <textarea rows={3} maxLength={500} value={refundReason} onChange={(event) => setRefundReason(event.target.value)} />
              </label>
              <div className="order-actions">
                <button className="btn btn-primary" type="submit">提交退款申请</button>
                <button className="btn btn-ghost" type="button" onClick={() => setRefundTarget(null)}>取消</button>
              </div>
            </form>
          </section>
        )}
        {refundMsg && (
          <p className="legal-updated" style={{ color: refundErr ? "#b91c1c" : "#15803d", fontWeight: 700 }}>{refundMsg}</p>
        )}
        {user && invoices.length > 0 && (
          <section className="account-section">
            <h2>我的发票</h2>
            <div className="order-list">
              {invoices.map((invoice) => (
                <article className="order-card" key={invoice.invoice_no}>
                  <b>{invoice.invoice_no}</b>
                  <span>{invoice.order_no}</span>
                  <span>{invoice.title}</span>
                  <em className={invoice.status === "issued" ? "status-ok" : "status-wait"}>
                    {invoice.status === "issued" ? "已开具" : invoice.status === "rejected" ? "已驳回" : "待开具"}
                  </em>
                </article>
              ))}
            </div>
          </section>
        )}
        {!user && (
          <section className="account-section">
            <h2>游客订单查询</h2>
            <p className="legal-updated">如果你没有登录，使用下单邮箱 + 订单号查询。</p>
            <label className="field"><span>订单号</span><input placeholder="BR-YYYYMMDD-000000" value={lookupOrderNo} onChange={(event) => setLookupOrderNo(event.target.value)} /></label>
            <label className="field"><span>下单邮箱</span><input type="email" autoComplete="email" value={lookupEmail} onChange={(event) => setLookupEmail(event.target.value)} /></label>
            <button className="btn btn-ghost" type="button" disabled={!lookupReady} onClick={findOrder}>查询订单</button>
            <div className="order-list">
              {lookupResult.order && (
                <OrderCard
                  order={lookupResult.order}
                  onPay={lookupResult.order.status === "pending" ? () => void payFor(lookupResult.order!) : undefined}
                  onInvoice={lookupResult.order.status === "paid" ? () => openInvoice(lookupResult.order!) : undefined}
                  onRefund={
                    lookupResult.order.status === "paid" && !lookupResult.order.refund_status && !lookupResult.order.activated_devices
                      ? () => openRefund(lookupResult.order!)
                      : undefined
                  }
                />
              )}
              {lookupResult.message && <p style={{ color: "#b91c1c" }}>{lookupResult.message}</p>}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
