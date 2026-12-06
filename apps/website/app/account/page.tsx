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
  requestCode,
  setSessionToken,
  verifyCode,
  type CurrentUser,
  type Invoice,
  type Order,
  requestInvoice,
  requestTrial,
  type Trial,
} from "@/lib/api";

function OrderCard({ order }: { order: Order }) {
  const paid = order.status === "paid";
  return (
    <article className="order-card">
      <b>{order.order_no}</b>
      <span>{order.email}</span>
      <span>{(order.amount_cents / 100).toFixed(2)} {order.currency}</span>
      <em className={paid ? "status-ok" : "status-wait"}>{paid ? "已支付" : "待确认"}</em>
    </article>
  );
}

export default function AccountPage() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [trial, setTrial] = useState<Trial | null>(null);
  const [invoiceOrder, setInvoiceOrder] = useState("");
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

  const submitInvoice = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setInvoiceStatus("提交中…");
    setInvoiceError(false);
    try {
      const result = await requestInvoice({
        order_no: invoiceOrder.trim(),
        title_type: invoiceTitleType,
        title: invoiceTitle.trim(),
        taxpayer_id: taxpayerId.trim(),
        receive_email: receiveEmail.trim() || user?.email || "",
        phone: invoicePhone.trim(),
        remark: invoiceRemark.trim(),
        agree: invoiceAgree,
      });
      setInvoiceStatus(`发票申请已提交，申请编号 ${result.invoice.invoice_no}。`);
      const invoiceResult = await fetchMyInvoices();
      setInvoices(invoiceResult.invoices);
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
              <button className="btn btn-primary" type="button" disabled={busy} onClick={sendCode}>发送验证码</button>
            ) : (
              <button className="btn btn-primary" type="button" disabled={busy} onClick={verify}>验证并登录</button>
            )}
            <p className="legal-updated" style={{ color: authError ? "#b91c1c" : undefined }}>{authStatus}</p>
          </section>
        )}
        {user && (
          <section className="account-section">
            <h2>我的订单</h2>
            <div className="order-list">
              {orders.length ? orders.map((order) => <OrderCard key={order.order_no} order={order} />) : <p>暂无订单。</p>}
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
        {user && (
          <section className="account-section">
            <h2>申请数电票</h2>
            <p className="legal-updated">仅支持已支付订单。个人抬头需姓名；单位抬头需全称和 18 位纳税人识别号。</p>
            <form onSubmit={submitInvoice}>
              <label className="field"><span>订单号</span>
                <input placeholder="BR-YYYYMMDD-000000" value={invoiceOrder} onChange={(event) => setInvoiceOrder(event.target.value)} />
              </label>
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
              <button className="btn btn-primary wide" type="submit">提交开票申请</button>
              <p className="legal-updated" style={{ color: invoiceError ? "#b91c1c" : undefined }}>{invoiceStatus}</p>
            </form>
            {invoices.length > 0 && (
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
            )}
          </section>
        )}
        {!user && (
          <section className="account-section">
            <h2>游客订单查询</h2>
            <p className="legal-updated">如果你没有登录，使用下单邮箱 + 订单号查询。</p>
            <label className="field"><span>订单号</span><input placeholder="BR-YYYYMMDD-000000" value={lookupOrderNo} onChange={(event) => setLookupOrderNo(event.target.value)} /></label>
            <label className="field"><span>下单邮箱</span><input type="email" autoComplete="email" value={lookupEmail} onChange={(event) => setLookupEmail(event.target.value)} /></label>
            <button className="btn btn-ghost" type="button" onClick={findOrder}>查询订单</button>
            <div className="order-list">
              {lookupResult.order && <OrderCard order={lookupResult.order} />}
              {lookupResult.message && <p style={{ color: "#b91c1c" }}>{lookupResult.message}</p>}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
