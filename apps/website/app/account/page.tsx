"use client";

import { useEffect, useState } from "react";
import {
  clearSessionToken,
  fetchCurrentUser,
  fetchMyOrders,
  hasSessionToken,
  logout,
  lookupOrder,
  requestCode,
  setSessionToken,
  verifyCode,
  type CurrentUser,
  type Order,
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
      setAuthStatus(result.is_new_user ? "账号已创建。" : "登录成功。");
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
