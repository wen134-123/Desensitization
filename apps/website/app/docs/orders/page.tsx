import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "订单服务",
  description: "遂新脱敏订单服务：下单、支付、激活码发放、续费叠加、发票申请、退款条件与订单状态说明。",
};

const statuses = [
  ["待支付", "订单已创建，尚未完成支付", "进入个人中心重新支付；超时未支付的订单不会发放激活码"],
  ["已支付", "支付成功，激活码已发放", "到个人中心复制激活码，在客户端激活"],
  ["部分退款", "双设备订单中部分激活码已退款", "剩余激活码继续有效"],
  ["已退款", "订单已退款", "对应激活码失效，客户端联网同步后授权终止"],
  ["已开票", "发票已按申请开具", "不可重复申请；如需红冲请联系支持"],
];

export default function OrdersPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">订单服务</span>
        <h1>下单、发票与退款</h1>
        <p>支付与订单操作都在个人中心完成。本页说明各环节规则与时间限制，避免在邮件里来回确认。</p>
        <div className="docs-header-actions">
          <Link className="btn btn-accent" href="/buy">购买授权</Link>
          <Link className="btn btn-outline-blue" href="/account">进入个人中心</Link>
        </div>
      </header>

      <section className="docs-section" id="flow">
        <h2>完整流程</h2>
        <ol>
          <li><b>选择套餐</b>：在购买页选择单/双设备与时长，确认页面显示的价格与折扣。</li>
          <li><b>支付</b>：使用支付宝扫码完成支付，支付成功后订单状态变为「已支付」。</li>
          <li><b>领取激活码</b>：激活码会自动发放到该邮箱的订单下，可在个人中心查看与复制。</li>
          <li><b>激活客户端</b>：在客户端激活页输入激活码，一个码绑定一台设备。</li>
          <li><b>开票 / 退款</b>：按需在个人中心提交申请，状态与驳回原因都在订单里显示。</li>
        </ol>
      </section>

      <section className="docs-section" id="status">
        <h2>订单状态说明</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>状态</th><th>含义</th><th>你可以做什么</th></tr></thead>
            <tbody>{statuses.map(([name, meaning, action]) => <tr key={name}><td>{name}</td><td>{meaning}</td><td>{action}</td></tr>)}</tbody>
          </table>
        </div>
        <div className="docs-note">
          <b>支付成功但没有激活码？</b>
          <p>先刷新个人中心确认订单状态；若仍为「待支付」而支付宝已扣款，请把订单号与支付截图（可隐去敏感信息）发给支持邮箱，不要重复下单。</p>
        </div>
      </section>

      <section className="docs-section" id="renew">
        <h2>续费与时长叠加</h2>
        <ul>
          <li>同一邮箱续费会叠加到当前到期时间之后，不会覆盖或缩短已有授权。</li>
          <li>到期后需要续费才能继续使用，没有额外宽限期；建议在到期前完成续费。</li>
          <li>换设备需要重新激活；若设备标识变化导致无法通过校验，请联系支持处理。</li>
        </ul>
      </section>

      <section className="docs-section" id="invoice">
        <h2>发票</h2>
        <ul>
          <li>可开票金额以个人中心实际展示为准，未激活的激活码不计入当前可开票金额。</li>
          <li>抬头类型与发票类型相互关联：个人抬头只能开电子普通发票；单位抬头（企业或个体工商户）可选电子普通发票或增值税专用发票。</li>
          <li>选择单位抬头时必须填写 15–20 位纳税人识别号，开专票同样需要，请与营业执照保持一致。</li>
          <li>同一订单不要重复提交申请，重复提交不会生成多张发票。</li>
          <li>已开票订单退款需要先处理发票红冲，按人工审核流程办理。</li>
        </ul>
      </section>

      <section className="docs-section" id="refund">
        <h2>退款</h2>
        <ul>
          <li>未使用的激活码可在付款后 7 天内通过个人中心自助申请退款，从支付成功时间起算。</li>
          <li>超过 7 天不再支持自助退款，请在期限内确认是否需要退款。</li>
          <li>已使用的激活码不支持退款；双设备订单拆分退款时，只有未使用的激活码可以单独申请。</li>
          <li>管理员赠送的激活码没有实际支付，不支持退款，也不计入可开票金额。</li>
          <li>已开票或不符合自动退款条件的申请进入人工审核，审核结果与原因会在订单中显示。</li>
          <li>退款完成后对应激活码失效，客户端联网同步后授权终止；已导出的文件不会被回收。</li>
        </ul>
      </section>

      <section className="docs-section" id="help">
        <h2>需要人工处理</h2>
        <p>发送邮件至 <a className="docs-inline-link" href="mailto:15340997323@189.cn">15340997323@189.cn</a>，附订单号、下单邮箱与问题描述。涉及授权问题时附激活码即可，<b>不要发送文档内容、映射文件或口令</b>。</p>
        <p>授权规则与换机说明见 <Link href="/docs/support">授权与支持</Link>；价格与计费方式见 <Link href="/docs/pricing">价格与性价比</Link>。</p>
      </section>
    </>
  );
}
