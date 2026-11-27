"use client";

import Link from "next/link";
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { createOrder, type Order } from "@/lib/api";

export function CheckoutForm() {
  const [plan, setPlan] = useState<"single" | "dual" | null>(null);
  const [email, setEmail] = useState("");
  const [organization, setOrganization] = useState("");
  const [note, setNote] = useState("");
  const [agree, setAgree] = useState(false);
  const [status, setStatus] = useState("");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [order, setOrder] = useState<Order | null>(null);

  const planParam = useSearchParams().get("plan");
  const selectedPlan = plan || (planParam === "single" || planParam === "dual" ? planParam : "single");

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setStatus("");
    setIsError(false);
    setBusy(true);
    try {
      const combinedNote = [organization.trim(), note.trim()].filter(Boolean).join(" | ");
      const result = await createOrder({ plan: selectedPlan, email: email.trim(), note: combinedNote, agree });
      setOrder(result.order);
      setStatus(result.email_sent ? "确认邮件已发送；请保存订单号。" : result.warning || "订单已创建；请保存订单号。");
    } catch (submitError) {
      setIsError(true);
      setStatus(submitError instanceof Error ? submitError.message : "下单失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>邮箱下单</h1>
        <p className="legal-updated">填写邮箱后提交订单。系统发送订单确认；确认完成后发送下载链接与激活指引。已注册账号会按邮箱自动关联订单。</p>
        <div className="legal-summary"><b>Beta 阶段：</b>当前未接入在线支付。这里创建待确认订单，不扣款、不假装支付成功。</div>
        {!order ? (
          <form className="account-section" onSubmit={submit}>
            <label className="field"><span>产品版本</span>
              <select value={selectedPlan} onChange={(event) => setPlan(event.target.value as "single" | "dual")}>
                <option value="single">单设备版 · ¥199 · 1 台设备</option>
                <option value="dual">双设备版 · ¥299 · 2 台设备</option>
              </select>
            </label>
            <label className="field"><span>接收邮箱</span><input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            <label className="field"><span>公司/团队（可选）</span><input maxLength={120} value={organization} onChange={(event) => setOrganization(event.target.value)} /></label>
            <label className="field"><span>使用场景或备注（可选）</span><textarea rows={4} maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label>
            <label className="check-inline">
              <input type="checkbox" required checked={agree} onChange={(event) => setAgree(event.target.checked)} />
              <span>我已阅读并同意 <Link href="/terms">用户协议</Link> 与 <Link href="/privacy">隐私政策</Link>。</span>
            </label>
            <button className="btn btn-primary wide" type="submit" disabled={busy}>{busy ? "提交中…" : "提交订单"}</button>
            <p className="legal-updated" style={{ color: isError ? "#b91c1c" : undefined }}>{status}</p>
          </form>
        ) : (
          <section className="account-section">
            <h2>订单已创建</h2>
            <div className="order-list">
              <article className="order-card"><b>{order.order_no}</b><span>{order.email}</span><span>{(order.amount_cents / 100).toFixed(2)} {order.currency}</span><em className="status-wait">待确认</em></article>
            </div>
            <p className="legal-updated">{status}</p>
          </section>
        )}
      </div>
    </div>
  );
}
