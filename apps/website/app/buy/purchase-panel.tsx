"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { QRCodeSVG } from "qrcode.react";
import { DisabledButton } from "@/components/disabled-button";
import { checkRepurchase, createOrder, createPayment, createQrPayment, lookupOrder, type Order } from "@/lib/api";
import {
  deviceOptions,
  durations,
  fetchSiteConfig,
  parsePlanKey,
  planKey,
  priceForPlan,
  type DeviceType,
  type DurationKey,
  type SiteConfig,
} from "@/lib/plans";

export function PurchasePanel() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialPlan = parsePlanKey(searchParams.get("plan"));
  const returnedOrder = searchParams.get("order");
  const [device, setDevice] = useState<DeviceType>(initialPlan?.device ?? "single");
  const [duration, setDuration] = useState<DurationKey>(initialPlan?.duration ?? "1m");
  const plan = planKey(device, duration);
  const [email, setEmail] = useState("");
  const [organization, setOrganization] = useState("");
  const [note, setNote] = useState("");
  const [agree, setAgree] = useState(false);
  const [status, setStatus] = useState("");
  const [tone, setTone] = useState<"info" | "ok" | "error">("info");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [payBusy, setPayBusy] = useState(false);
  const [order, setOrder] = useState<Order | null>(null);
  const [repurchaseInfo, setRepurchaseInfo] = useState("");
  const [repurchaseOpen, setRepurchaseOpen] = useState(false);
  const [isMobile, setIsMobile] = useState(false);
  const [qrCode, setQrCode] = useState("");
  const [qrError, setQrError] = useState("");
  const [qrBusy, setQrBusy] = useState(false);
  const [config, setConfig] = useState<SiteConfig | null>(null);

  const selectedDuration = durations.find((item) => item.key === duration) ?? durations[0];
  const selectedDevice = deviceOptions.find((item) => item.key === device) ?? deviceOptions[0];
  const selectedPrice = priceForPlan(config, device, duration);
  const selected = {
    title: `${selectedDevice.label.replace("（更优惠）", "")} · ${selectedDuration.title}`,
    price: selectedPrice.price,
    original: selectedPrice.original,
  };
  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim());

  useEffect(() => {
    setIsMobile(/Android|iPhone|iPad|iPod|Mobile|HarmonyOS/i.test(navigator.userAgent));
    let alive = true;
    fetchSiteConfig().then((data) => {
      if (alive) setConfig(data);
    });
    return () => {
      alive = false;
    };
  }, []);

  const loadQr = async (target: Order) => {
    setQrBusy(true);
    setQrError("");
    try {
      const result = await createQrPayment(target.order_no, target.email);
      if (result.paid) {
        setOrder({ ...target, status: "paid" });
        setQrCode("");
        return;
      }
      setQrCode(result.qr_code);
    } catch (qrFail) {
      setQrCode("");
      setQrError(qrFail instanceof Error ? qrFail.message : "二维码支付暂不可用");
    } finally {
      setQrBusy(false);
    }
  };

  useEffect(() => {
    if (!order || order.status === "paid" || isMobile) return;
    void loadQr(order);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [order?.order_no, isMobile]);

  useEffect(() => {
    if (!order || order.status === "paid" || !qrCode) return;
    const timer = setInterval(async () => {
      try {
        const result = await lookupOrder(order.email, order.order_no);
        if (result.order.status === "paid") {
          setOrder(result.order);
          setQrCode("");
          setTone("ok");
          setStatus("支付成功，激活码已生成。");
        }
      } catch {
        // 轮询失败静默重试
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [order, qrCode]);

  const selectDevice = (key: DeviceType) => {
    setDevice(key);
    router.replace(`/buy?plan=${planKey(key, duration)}`, { scroll: false });
  };

  const selectDuration = (key: DurationKey) => {
    setDuration(key);
    router.replace(`/buy?plan=${planKey(device, key)}`, { scroll: false });
  };

  const doCreate = async (forceNew: boolean) => {
    setBusy(true);
    try {
      const combinedNote = [organization.trim(), note.trim()].filter(Boolean).join(" | ");
      const result = await createOrder({ plan, email: email.trim(), note: combinedNote, agree, force_new: forceNew });
      setOrder(result.order);
      setQrCode("");
      setQrError("");
      if (result.order.status === "paid") {
        setTone("ok");
        setStatus("支付成功，激活码已生成。");
        return;
      }
      setTone("info");
      setStatus(isMobile
        ? "订单已创建，正在为你打开支付宝收银台…"
        : "订单已创建，请使用支付宝扫码支付。");
      if (isMobile) void startPayment(result.order);
    } catch (submitError) {
      setIsError(true);
      setTone("error");
      setStatus(submitError instanceof Error ? submitError.message : "下单失败");
    } finally {
      setBusy(false);
    }
  };

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setStatus("");
    setIsError(false);
    try {
      const check = await checkRepurchase(email.trim());
      if (check.has_paid) {
        const first = check.plans[0];
        setRepurchaseInfo(first ? `${first.label} · 已支付 ${first.count} 笔` : "该邮箱已有已支付订单");
        setRepurchaseOpen(true);
        return;
      }
    } catch {
      // 重复购买校验失败不阻塞下单
    }
    await doCreate(false);
  };

  const startPayment = async (target?: Order) => {
    const current = target ?? order;
    if (!current) return;
    setStatus("");
    setIsError(false);
    setPayBusy(true);
    try {
      const result = await createPayment(current.order_no, current.email);
      if (result.paid) {
        setOrder({ ...current, status: "paid" });
        setTone("ok");
        setStatus("该订单已支付，无需重复付款。");
        return;
      }
      if (isMobile) {
        window.location.href = result.pay_url;
        return;
      }
      const win = window.open(result.pay_url, "_blank");
      if (!win) {
        window.location.href = result.pay_url;
        return;
      }
      win.opener = null;
      setTone("info");
      setStatus("已在新标签页打开支付宝收银台；支付完成后回到本页点击「刷新支付状态」。");
    } catch (payError) {
      setIsError(true);
      setTone("error");
      setStatus(payError instanceof Error ? payError.message : "发起支付失败");
    } finally {
      setPayBusy(false);
    }
  };

  const refresh = async () => {
    if (!order) return;
    setStatus("");
    setIsError(false);
    setPayBusy(true);
    try {
      const result = await lookupOrder(order.email, order.order_no);
      setOrder(result.order);
      if (result.order.status === "paid") {
        setTone("ok");
        setStatus("支付已确认，激活码已生成，可下载客户端并激活。");
      } else {
        setTone("error");
        setStatus("暂未收到支付结果，请稍候再刷新。");
      }
    } catch (refreshError) {
      setIsError(true);
      setTone("error");
      setStatus(refreshError instanceof Error ? refreshError.message : "查询失败");
    } finally {
      setPayBusy(false);
    }
  };

  return (
    <>
      <div className="plan-switch" role="radiogroup" aria-label="设备数量">
        {deviceOptions.map((item) => {
          const checked = device === item.key;
          return (
            <button
              key={item.key}
              type="button"
              role="radio"
              aria-checked={checked}
              className={checked ? "active" : ""}
              onClick={() => selectDevice(item.key)}
            >
              {item.label}
            </button>
          );
        })}
      </div>
      <div className="price-grid-v2 plan-grid-4" role="radiogroup" aria-label="订阅时长">
        {durations.map((item) => {
          const checked = duration === item.key;
          const price = priceForPlan(config, device, item.key);
          return (
            <article
              key={item.key}
              role="radio"
              aria-checked={checked}
              tabIndex={0}
              className={checked ? "selected" : ""}
              onClick={() => selectDuration(item.key)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  selectDuration(item.key);
                }
              }}
            >
              <h3>{item.title}</h3>
              <div className="amount-v2"><em>¥</em>{price.price}</div>
              <p className="amount-was">{price.original ? `原价 ¥${price.original}` : "\u00a0"}</p>
              {price.discount ? <div className="price-ribbon">立减 ¥{price.discount}</div> : null}
            </article>
          );
        })}
      </div>

      <div className="buy-panel">
        {!order ? (
          <>
            <h3>填写邮箱，完成下单</h3>
            <p>选择设备数量与订阅时长后填写接收邮箱。已注册账号会按邮箱自动关联订单，续费时长自动叠加。</p>
            {returnedOrder && (
              <div className="legal-summary"><b>订单 {returnedOrder}：</b>支付流程已返回，通常数秒内自动确认；也可在 <Link href="/account">个人中心</Link> 查看状态。</div>
            )}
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
                <DisabledButton
                  className="btn btn-accent"
                  type="submit"
                  disabled={busy || !emailValid || !agree}
                  disabledReason={busy ? "正在提交，请稍候" : !emailValid ? "请先填写有效的接收邮箱" : "请先阅读并同意用户协议与隐私政策"}
                >
                  {busy ? "提交中…" : `提交订单 · ¥${selected.price}`}
                </DisabledButton>
                <span className="buy-summary-line">{selected.title} · 订阅期内免费更新</span>
              </div>
              <p className="buy-status" style={{ color: isError ? "#b91c1c" : undefined }}>{status}</p>
            </form>
          </>
        ) : (
          <section className="account-section">
            <h2>{order.status === "paid" ? "支付成功" : "订单已创建"}</h2>
            <div className="order-list">
              <article className="order-card">
                <div className="order-card-main">
                  <div className="order-card-head">
                    <b className="order-amount">{(order.amount_cents / 100).toFixed(2)} {order.currency}</b>
                    {order.status === "paid"
                      ? <em className="order-status status-done">已支付</em>
                      : <em className="order-status status-pending">支付中</em>}
                  </div>
                  <div className="order-info">
                    <p><span>订单号码：</span><b>{order.order_no}</b></p>
                    <p><span>下单邮箱：</span><b>{order.email}</b></p>
                  </div>
                </div>
              </article>
            </div>
            {order.status === "paid" && order.activation_codes?.length ? (
              <div className="legal-summary">
                <b>激活码：</b>
                {order.activation_codes.map((item) => (
                  <p key={item.code}>
                    <code style={{ userSelect: "all", fontWeight: 800 }}>{item.code}</code>
                    <span style={{ marginLeft: 8, color: "#64748b" }}>
                      可开票 ¥{(item.amount_cents / 100).toFixed(2)}
                    </span>
                  </p>
                ))}
                <p>每个激活码可绑定 1 台设备；打开客户端输入激活码完成绑定，激活后可在本机离线使用。</p>
              </div>
            ) : order.status === "paid" && order.activation_code ? (
              <div className="legal-summary">
                <b>激活码：</b><code style={{ userSelect: "all", fontWeight: 800 }}>{order.activation_code}</code>
                <p>打开客户端 → 输入该激活码完成绑定，激活后可在本机离线使用。</p>
              </div>
            ) : null}
            {order.status !== "paid" && !isMobile && qrCode && (
              <div className="pay-qr">
                <QRCodeSVG value={qrCode} size={180} level="M" />
                <div className="pay-qr-side">
                  <b>请用支付宝 App 扫码支付</b>
                  <p>应付 ¥{(order.amount_cents / 100).toFixed(2)} · 支付成功后本页会自动更新</p>
                  <div className="pay-qr-actions">
                    <DisabledButton
                      className="btn btn-ghost"
                      type="button"
                      onClick={() => void loadQr(order)}
                      disabled={qrBusy}
                      disabledReason="正在刷新二维码，请稍候"
                    >
                      {qrBusy ? "刷新中…" : "刷新二维码"}
                    </DisabledButton>
                    <DisabledButton
                      className="btn btn-accent"
                      type="button"
                      onClick={refresh}
                      disabled={payBusy}
                      disabledReason="正在查询支付状态，请稍候"
                    >
                      我已支付，立即查询
                    </DisabledButton>
                  </div>
                  <p className="pay-qr-tip">
                    扫码后用手机支付宝完成付款。扫不了？<button className="link-btn" type="button" onClick={() => void startPayment()}>改用网页收银台支付</button>
                  </p>
                </div>
              </div>
            )}
            {order.status !== "paid" && (!qrCode || isMobile) && (
              <>
                {qrError && !isMobile && <p className="buy-status" style={{ color: "#b91c1c" }}>{qrError}</p>}
                <div className="buy-submit">
                  <DisabledButton
                    className="btn btn-accent"
                    type="button"
                    onClick={() => void startPayment()}
                    disabled={payBusy}
                    disabledReason="正在发起支付，请稍候"
                  >
                    {payBusy ? "处理中…" : `去支付宝支付 · ¥${(order.amount_cents / 100).toFixed(2)}`}
                  </DisabledButton>
                  <DisabledButton
                    className="btn btn-ghost"
                    type="button"
                    onClick={refresh}
                    disabled={payBusy}
                    disabledReason="正在查询支付状态，请稍候"
                  >
                    刷新支付状态
                  </DisabledButton>
                </div>
              </>
            )}
            {status && <p className={`buy-status status-${tone}`}>{status}</p>}
            {order.status !== "paid" ? (
              <p className="buy-status">支付完成后订单会自动确认，激活码会显示在本页并发送到邮箱。</p>
            ) : (
              <p className="buy-status">可在 <Link href="/account">个人中心</Link> 查看订单、激活码，并申请开票。</p>
            )}
          </section>
        )}
      </div>
      {repurchaseOpen && (
        <div
          className="modal-mask"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setRepurchaseOpen(false);
          }}
        >
          <div className="refund-modal" role="dialog" aria-modal="true" aria-labelledby="repurchaseTitle">
            <button className="modal-close" type="button" aria-label="关闭" onClick={() => setRepurchaseOpen(false)}>×</button>
            <h2 id="repurchaseTitle">确认再次购买</h2>
            <p className="refund-order">{repurchaseInfo}</p>
            <p className="refund-warn">该邮箱已有已支付订单，确认要再买一份吗？</p>
            <div className="order-actions">
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => {
                  setRepurchaseOpen(false);
                  void doCreate(true);
                }}
              >
                确认购买
              </button>
              <button className="btn btn-ghost" type="button" onClick={() => setRepurchaseOpen(false)}>取消</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
