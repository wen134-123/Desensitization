import { Suspense } from "react";
import Link from "next/link";
import type { Metadata } from "next";
import { PurchasePanel } from "./purchase-panel";

export const metadata: Metadata = {
  title: "购买",
  description:
    "遂新脱敏订阅制授权：1 个月 / 3 个月 / 半年 / 1 年，支持单设备与双设备（限时测试价），支付宝在线支付。使用邮箱账号下单并管理订单。",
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
            使用邮箱账号下单并管理订单。支付完成后可在个人中心查看激活码，再用激活码激活客户端。订阅期内持续获得新版本，续费时长自动叠加到原到期时间。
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
              <h3>登录或注册邮箱账号</h3>
              <p>使用可正常收信的邮箱注册并登录，用于接收通知和管理订单；提交后页面会显示订单号。</p>
            </article>
            <article className="step-card">
              <h3>获取激活码</h3>
              <p>支付完成后在「个人中心」查看激活码，也可通过支付成功页和订单邮件获取。</p>
            </article>
            <article className="step-card">
              <h3>在本机激活</h3>
              <p>打开客户端输入激活码，完成本机绑定即可。需要换机时可在 <Link href="/account#device-transfer">订单查询 → 换机申请</Link> 提交，审核通过后原设备自动失效。详见 <Link href="/docs/quickstart#activation">激活指引</Link>。</p>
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
              <p>未使用的激活码支持付款后 7 天内在「个人中心」申请退款；已使用的激活码不支持自助退款，已开票或其他异常情形请联系支持邮箱。</p>
            </details>
            <details>
              <summary>换电脑怎么办？</summary>
              <p>激活码绑定当前设备。需要换机时，在 <Link href="/account#device-transfer">换机申请</Link> 提交订单号与激活码，审核通过后可在新设备继续激活，剩余天数不变。</p>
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
