import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "激活指引",
  description:
    "遂新脱敏激活三步：安装客户端、输入激活码、完成本机绑定。含机器码说明与自助换绑规则。",
};

export default function ActivatePage() {
  return (
    <>
      <section className="page-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <span className="hero-eyebrow">激活 · 本机绑定</span>
          <h1>激活指引</h1>
          <p>
            激活码是唯一凭证，不需要账号密码。首次激活时客户端会生成机器码并完成绑定，之后离线也能正常使用。
          </p>
        </div>
      </section>

      <section className="section-v2">
        <div className="container">
          <div className="steps-3">
            <article className="step-card">
              <h3>安装并打开客户端</h3>
              <p>从 <Link href="/download">下载页</Link> 安装后打开遂新脱敏，用注册后自动发放的试用激活码即可先验证效果。</p>
            </article>
            <article className="step-card">
              <h3>输入激活码</h3>
              <p>点击右上角「激活」，粘贴购买得到的激活码。激活码区分大小写，前后不要带空格。</p>
            </article>
            <article className="step-card">
              <h3>完成绑定</h3>
              <p>客户端会把机器码与激活码绑定并显示剩余有效期。绑定成功后断网也能使用全部功能。</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>绑定规则</span>
            <h2>机器码与换绑</h2>
          </div>
          <div className="help-article">
            <h2>机器码是什么</h2>
            <p>
              机器码是根据本机硬件信息生成的一串标识（形如 <code>3530-C4CE-2A8B-0937-9B48</code>），用于把激活码锁定到当前设备。
              它不包含文档内容，也不包含可识别个人身份的信息。
            </p>
            <h3>换电脑</h3>
            <ul>
              <li>在旧设备客户端「帮助 - 解绑」中解除绑定，每自然年 2 次。</li>
              <li>解绑后在新设备输入同一个激活码即可重新绑定。</li>
              <li>设备损坏无法解绑时，通过支持渠道提供订单号人工处理。</li>
            </ul>
            <h3>重装系统</h3>
            <p>同一台设备重装系统后，用原激活码重新激活即可，不占用换绑次数。</p>
          </div>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>排查</span>
            <h2>激活失败怎么办</h2>
          </div>
          <div className="faq-grid">
            <details>
              <summary>提示「激活码已被使用」</summary>
              <p>说明该激活码已绑定其他机器。若确认是本人在旧设备上激活过，先解绑再激活；否则联系支持并提供订单号。</p>
            </details>
            <details>
              <summary>提示「授权已过期」</summary>
              <p>更新期到期后仍可继续使用旧版本；如需新版本，购买续更新（¥99.00/年）。</p>
            </details>
            <details>
              <summary>断网后提示授权异常</summary>
              <p>客户端每 7 天做一次授权心跳，长期断网会进入宽限期。恢复联网一次即可重新校验。</p>
            </details>
            <details>
              <summary>找不到订单号</summary>
              <p>订单号在支付成功页和订单邮件中。也可用购买邮箱在 <Link href="/account">我的订单</Link> 中查询。</p>
            </details>
          </div>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="help-article">
            <h2>还需要帮助？</h2>
            <p>
              激活与授权问题可联系 <a href="mailto:15340997323@189.cn">15340997323@189.cn</a>，请附上订单号与机器码（客户端「帮助 - 关于」可复制）。
              更多问题见 <Link href="/help">帮助中心</Link>。
            </p>
          </div>
        </div>
      </section>
    </>
  );
}
