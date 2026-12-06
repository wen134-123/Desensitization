import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "购买",
  description:
    "遂新脱敏买断制授权：单设备 ¥139（原价 ¥199，立减60）、双设备 ¥219（原价 ¥398，立减179）。无需注册账号，支付后凭订单号激活。",
};

export default function BuyPage() {
  return (
    <>
      <section className="page-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <span className="hero-eyebrow">一次买断 · 无订阅绑定</span>
          <h1>购买授权</h1>
          <p>
            不设账号体系，支付完成后用订单号 + 邮箱即可激活。更新期内持续获得新版本，到期后软件继续可用。
          </p>
        </div>
      </section>

      <section className="section-v2">
        <div className="container">
          <div className="price-grid-v2">
            <article className="promo">
              <h3>单设备授权</h3>
              <div className="amount-v2"><em>¥</em>139.00</div>
              <div className="amount-was">-¥199.00-</div>
              <ul>
                <li>1 台设备</li>
                <li>更新期内持续更新</li>
                <li>电子发票</li>
              </ul>
              <Link className="btn btn-accent" href="/checkout?plan=single">购买单设备授权</Link>
            </article>
            <article className="featured">
              <span>推荐</span>
              <h3>双设备授权</h3>
              <div className="amount-v2"><em>¥</em>219</div>
              <div className="amount-was">-¥398.00-</div>
              <ul>
                <li>2 台设备</li>
                <li>更新期内持续更新</li>
                <li>优先支持</li>
              </ul>
              <Link className="btn btn-accent" href="/checkout?plan=dual">购买双设备授权</Link>
            </article>
          </div>
          <p className="price-note">更新到期后软件可继续使用 / 续更新 ¥99/年 / 支持支付宝与微信支付</p>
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
              <h3>填写邮箱并支付</h3>
              <p>不需要注册账号，只留一个能收发票和激活信息的邮箱；支付完成后页面会显示订单号。</p>
            </article>
            <article className="step-card">
              <h3>获取激活码</h3>
              <p>支付成功后凭邮箱 + 订单号在「我的订单」查看激活码，也可通过订单邮件获取。</p>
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
              <p>激活前可申请退款；激活后因授权已绑定机器码，原则上不支持退款，请先用试用版验证效果。</p>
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
    </>
  );
}
