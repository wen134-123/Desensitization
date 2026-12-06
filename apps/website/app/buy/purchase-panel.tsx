"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { createOrder, type Order } from "@/lib/api";

const plans = [
  {
    key: "single" as const,
    title: "单设备授权",
    price: "139.00",
    was: "-¥199.00-",
    ribbon: "立减60.00元",
    features: ["1 台设备", "购买后享1年免费更新"],
  },
  {
    key: "dual" as const,
    title: "双设备授权",
    price: "219.00",
    was: "-¥398.00-",
    ribbon: "立减179.00元",
    features: ["2 台设备", "购买后享1年免费更新"],
  },
];

export function PurchasePanel() {
  const router = useRouter();
  const planParam = useSearchParams().get("plan");
  const initialPlan = planParam === "dual" ? "dual" : "single";
  const [plan, setPlan] = useState<"single" | "dual">(initialPlan);
  const [email, setEmail] = useState("");
  const [organization, setOrganization] = useState("");
  const [note, setNote] = useState("");
  const [agree, setAgree] = useState(false);
  const [status, setStatus] = useState("");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [order, setOrder] = useState<Order | null>(null);

  const selected = plans.find((item) => item.key === plan) ?? plans[0];

  const selectPlan = (key: "single" | "dual") => {
    setPlan(key);
    router.replace(`/buy?plan=${key}`, { scroll: false });
  };

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setStatus("");
    setIsError(false);
    setBusy(true);
    try {
      const combinedNote = [organization.trim(), note.trim()].filter(Boolean).join(" | ");
      const result = await createOrder({ plan, email: email.trim(), note: combinedNote, agree });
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
    <>
      <div className="price-grid-v2" role="radiogroup" aria-label="授权数量">
        {plans.map((item) => {
          const checked = plan === item.key;
          return (
            <article
              key={item.key}
              role="radio"
              aria-checked={checked}
              tabIndex={0}
              className={`${item.key === "dual" ? "featured" : "promo"}${checked ? " selected has-ribbon" : ""}`}
              onClick={() => selectPlan(item.key)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  selectPlan(item.key);
                }
              }}
            >
              <h3>{item.title}</h3>
              <div className="amount-v2"><em>¥</em>{item.price}</div>
              <div className="amount-was">{item.was}</div>
              <ul>
                {item.features.map((feature) => <li key={feature}>{feature}</li>)}
              </ul>
              {checked && <div className="price-ribbon">{item.ribbon}</div>}
            </article>
          );
        })}
      </div>

      <div className="buy-panel">
        {!order ? (
          <>
            <h3>填写邮箱，完成下单</h3>
            <p>选择授权数量后填写接收邮箱。已注册账号会按邮箱自动关联订单。</p>
            <div className="legal-summary"><b>试运行阶段：</b>当前未接入在线支付。这里创建待确认订单，不扣款、不假装支付成功。</div>
            <form className="account-section" onSubmit={submit}>
              <div className="buy-fields">
                <label className="field"><span>接收邮箱</span><input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
                <label className="field"><span>公司/团队（可选）</span><input maxLength={120} value={organization} onChange={(event) => setOrganization(event.target.value)} /></label>
                <label className="field full"><span>使用场景或备注（可选）</span><textarea rows={3} maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} /></label>
              </div>
              <label className="check-inline">
                <input type="checkbox" required checked={agree} onChange={(event) => setAgree(event.target.checked)} />
                <span>我已阅读并同意 <Link href="/terms">用户协议</Link> 与 <Link href="/privacy">隐私政策</Link>。</span>
              </label>
              <div className="buy-submit">
                <button className="btn btn-accent" type="submit" disabled={busy}>
                  {busy ? "提交中…" : `提交订单 · ¥${selected.price}`}
                </button>
                <span className="buy-summary-line">{selected.title} · 购买后享1年免费更新</span>
              </div>
              <p className="buy-status" style={{ color: isError ? "#b91c1c" : undefined }}>{status}</p>
            </form>
          </>
        ) : (
          <section className="account-section">
            <h2>订单已创建</h2>
            <div className="order-list">
              <article className="order-card">
                <b>{order.order_no}</b>
                <span>{order.email}</span>
                <span>{(order.amount_cents / 100).toFixed(2)} {order.currency}</span>
                <em className="status-wait">待确认</em>
              </article>
            </div>
            <p className="buy-status">{status}</p>
            <p className="buy-status">确认完成后我们会发送下载链接与激活指引，也可在 <Link href="/account">个人中心</Link> 查看订单。</p>
          </section>
        )}
      </div>
    </>
  );
}
