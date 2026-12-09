import { Suspense } from "react";
import Link from "next/link";
import type { Metadata } from "next";
import { PurchasePanel } from "./purchase-panel";

export const metadata: Metadata = {
  title: "购买",
  description:
    "遂新脱敏订阅制授权：1 个月 / 3 个月 / 半年 / 1 年，支持单设备与双设备（限时测试价），支付宝在线支付。填写邮箱即可下单。",
};

export default function BuyPage() {
  return (
    <div className="page-plain">
      <section className="page-hero buy-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <span className="hero-eyebrow">订阅制授权 · 到期可续费</span>
          <h1>购买授权</h1>
          <p>
            不设账号体系，填写邮箱即可下单。支付完成后用订单号 + 邮箱激活。订阅期内持续获得新版本，续费时长自动叠加到原到期时间。
          </p>
        </div>
      </section>

      <section className="section-v2 price-section-v2">
        <div className="container">
          <Suspense fallback={<div className="buy-loading">正在加载购买选项…</div>}>
            <PurchasePanel />
          </Suspense>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>购买流程</span>
            <h2>三步拿到激活码</h2>
          </div>
          <div className="steps-3">
            <article className="step-card">
              <h3>填写邮箱并提交订单</h3>
              <p>不需要注册账号，只留一个能收发票和激活信息的邮箱；提交后页面会显示订单号。</p>
            </article>
            <article className="step-card">
              <h3>获取激活码</h3>
              <p>订单确认后凭邮箱 + 订单号在「我的订单」查看激活码，也可通过订单邮件获取。</p>
            </article>
            <article className="step-card">
              <h3>在本机激活</h3>
              <p>打开客户端输入激活码，绑定机器码即可。换机可自助解绑，每年 2 次。详见 <Link href="/activate">激活指引</Link>。</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>购买前确认</span>
            <h2>常见问题</h2>
          </div>
          <div className="faq-grid">
            <details>
              <summary>可以开发票吗？</summary>
              <p>可以。支付后凭订单号申请电子发票，默认开具个人或企业普票。</p>
            </details>
            <details>
              <summary>支持退款吗？</summary>
              <p>未激活的订单支持付款后 7 天内在「我的订单」申请退款；已激活订单因授权已绑定机器码，不支持自助退款，请联系支持邮箱。</p>
            </details>
            <details>
              <summary>换电脑怎么办？</summary>
              <p>激活码绑定机器码，换机时在客户端「帮助 - 解绑」自助解绑，每自然年 2 次。</p>
            </details>
            <details>
              <summary>一台设备算几个授权？</summary>
              <p>一个激活码对应一台机器。同一台设备重装系统后可用原激活码重新激活。</p>
            </details>
          </div>
        </div>
      </section>
    </div>
  );
}
