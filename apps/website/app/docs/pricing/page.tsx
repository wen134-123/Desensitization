import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "价格与性价比",
  description: "遂新脱敏价格说明：单/双设备与 1、3、6、12 个月订阅，3 天免费试用；与市面法律脱敏工具的买断价格对比与选择建议。",
};

const plans = [
  ["单设备", "1 个月", "适合单次投标项目，处理完即可停用"],
  ["单设备", "3 / 6 个月", "适合一个招标周期内反复使用"],
  ["单设备", "1 年", "长期使用，折算到每月成本最低"],
  ["双设备", "1 / 3 / 6 / 12 个月", "笔记本 + 台式机同时使用，双设备档位更优惠"],
];

const rivals = [
  ["LawRedact 桌面单设备", "¥428 起（标准价 ¥468），买断 + 1 年更新", "https://www.lawredact.com/pricing"],
  ["LawRedact 桌面双设备", "¥628 起（标准价 ¥668），买断 + 1 年更新", "https://www.lawredact.com/pricing"],
  ["LawRedact 年度更新服务", "¥99 / 年（可选）", "https://www.lawredact.com/pricing"],
  ["Lawbot 脱敏猫 个人版单设备", "¥499，买断 + 1 年更新", "https://lawbotai.cn/index.html#pricing"],
  ["Lawbot 脱敏猫 个人版双设备", "¥599，买断 + 1 年更新", "https://lawbotai.cn/index.html#pricing"],
];

export default function PricingDocPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">价格与性价比</span>
        <h1>价格怎么算，值不值</h1>
        <p>我们采用订阅制：按设备和时长购买，注册即享 3 天试用。当前价格以 <Link href="/buy">购买页</Link> 实时展示为准，本文说明计价方式与横向对比。</p>
        <div className="docs-header-actions">
          <Link className="btn btn-accent" href="/buy">查看当前价格</Link>
          <Link className="btn btn-outline-blue" href="/download">先试用 3 天</Link>
        </div>
      </header>

      <section className="docs-section" id="model">
        <h2>我们的计价方式</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>设备</th><th>可选时长</th><th>适合谁</th></tr></thead>
            <tbody>{plans.map(([device, term, who]) => <tr key={device + term}><td>{device}</td><td>{term}</td><td>{who}</td></tr>)}</tbody>
          </table>
        </div>
        <ul>
          <li>一个激活码绑定一台设备；双设备订单提供两个独立激活码。</li>
          <li>同一邮箱续费会叠加时长，不会把已有授权降到更早的到期时间。</li>
          <li>订阅到期后需要续费才能继续使用，这与买断制的「永久使用」不同，下单前请确认使用周期。</li>
          <li>未使用的激活码可在付款后 7 天内自助申请退款，超过 7 天不再受理；已使用或已开票的按人工审核处理。</li>
        </ul>
      </section>

      <section className="docs-section" id="rivals">
        <h2>市面同类工具价格参考</h2>
        <p>以下价格采集自对方官网公开页面（采集时间 2026-12-13），仅作横向参考，实际以对方官网为准。</p>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>产品与版本</th><th>公开价格</th><th>来源</th></tr></thead>
            <tbody>
              {rivals.map(([name, price, url]) => (
                <tr key={name}>
                  <td>{name}</td>
                  <td>{price}</td>
                  <td><a href={url} target="_blank" rel="noreferrer">官网</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <h3>怎么看这些数字</h3>
        <ul>
          <li>对方都是<b>买断制</b>，首年一次性支出 428–668 元，之后如需要新版本再买 ¥99/年更新服务。</li>
          <li>我们按订阅周期付费：如果一年只做一两次投标，只买 1 个月即可，不必一次性买断。</li>
          <li>如果全年高频使用，建议直接选 12 个月，折算到每月通常低于买断首年的月均成本。</li>
          <li>对方在格式覆盖上更广（PDF、Excel、图片、OCR 等），如果你必须处理这些格式，买断制可能更合适。</li>
        </ul>
      </section>

      <section className="docs-section" id="value">
        <h2>同样的钱，差在哪</h2>
        <ul>
          <li><b>不用为不用的月份付费</b>：项目制使用按项目周期购买，避免买断后长期闲置。</li>
          <li><b>双设备不加倍</b>：双设备档位比买两份单设备更便宜，适合笔记本 + 工位机。</li>
          <li><b>先试后买</b>：注册即得 3 天试用，核心功能完整可用，确认效果再付款。</li>
          <li><b>不绑定后续更新费</b>：订阅期内直接使用当前版本，不存在买断后再单独购买更新服务的情况。</li>
        </ul>
        <div className="docs-note">
          <b>建议的购买顺序</b>
          <p>先用 3 天试用跑一份真实格式的标书；确认识别与导出满足要求后，按项目周期选 1 个月或 3 个月；长期使用再换 12 个月。</p>
        </div>
      </section>

      <section className="docs-section" id="related">
        <h2>相关说明</h2>
        <ul>
          <li>下单、支付、发票与退款流程见 <Link href="/docs/orders">订单服务</Link>。</li>
          <li>功能与同行差异见 <Link href="/docs/advantages">产品优势</Link>。</li>
          <li>试用、激活与续费规则见 <Link href="/docs/support">授权与支持</Link>。</li>
        </ul>
      </section>
    </>
  );
}
