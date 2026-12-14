import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "授权与支持",
  description: "遂新脱敏试用、订阅、激活异常、换机、退款、发票、常见使用问题与联系支持说明。",
};

export default function SupportPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">授权与支持</span>
        <h1>授权、订单与问题排查</h1>
        <p>购买、退款和开票在个人中心办理；本页说明客户端授权规则，并提供常见问题入口。</p>
      </header>

      <section className="docs-section" id="license">
        <h2>试用与订阅</h2>
        <ul>
          <li>注册邮箱账号后自动发放 3 天试用激活码，试用期从该激活码首次激活时开始计算。</li>
          <li>试用期内识别、复核、导出等核心功能完整可用；到期后可购买正式订阅。</li>
          <li>正式授权按订阅有效期使用，到期后需要续费，无额外宽限期。</li>
          <li>同一邮箱续费会叠加有效订阅时长；重新激活时不会把已有授权降级到更早的到期时间。</li>
          <li>一个激活码绑定一台设备。双设备订单会提供两个独立激活码，每个绑定一台设备。</li>
        </ul>
        <div className="docs-header-actions docs-section-actions">
          <Link className="btn btn-accent" href="/buy">购买授权</Link>
          <Link className="btn btn-outline-blue" href="/account">进入个人中心</Link>
        </div>
      </section>

      <section className="docs-section" id="activation-issues">
        <h2>激活与换机排查</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>提示激活码已绑定其他设备</summary><p>一个激活码只能绑定一台设备。需要换机时，在 <Link href="/account#device-transfer">订单查询 → 换机申请</Link> 提交订单号与激活码，管理员审核通过后原设备会自动失效，在新设备输入同一激活码即可继续使用剩余天数；不要在官网或邮件中附带文档内容。</p></details>
          <details><summary>提示授权已过期</summary><p>前往购买页续费，或在个人中心核对当前邮箱下的订阅与激活码状态。续费后在客户端重新激活或同步授权。</p></details>
          <details><summary>激活请求无法完成</summary><p>检查网络、激活码是否完整，以及系统时间是否正确。激活码不区分大小写，首尾空格会自动忽略。</p></details>
          <details><summary>重装系统后还能使用吗？</summary><p>使用原激活码重新激活即可。若系统更换导致设备标识变化、无法通过校验，请联系支持处理。</p></details>
        </div>
      </section>

      <section className="docs-section" id="orders">
        <h2>退款与发票</h2>
        <ul>
          <li>未使用的激活码可在付款后 7 天内通过个人中心申请退款；超过 7 天不再受理，重复提交不会重复创建退款申请。</li>
          <li>已使用的激活码不支持退款。双设备订单拆分退款时，仅未使用的激活码可以单独申请。</li>
          <li>已开具发票或不符合自动退款条件的申请，需要人工审核。</li>
          <li>可开票金额以个人中心实际展示为准；未激活的激活码不计入当前可开票金额。</li>
          <li>个人抬头开具电子普通发票；单位抬头（企业或个体工商户）可选电子普通发票或增值税专用发票。</li>
        </ul>
        <p>具体入口、申请状态和驳回原因请在 <Link href="/account">个人中心</Link> 查看，不要在支持邮件中发送支付密码等敏感凭证。</p>
      </section>

      <section className="docs-section" id="usage-issues">
        <h2>常见使用问题</h2>
        <div className="faq-grid docs-faq-grid">
          <details><summary>支持 PDF、扫描件或 Excel 吗？</summary><p>暂不支持。当前导入 .docx、.txt、.md、.markdown；图片、印章和手写签名需要人工检查。</p></details>
          <details><summary>识别错了怎么办？</summary><p>在复核页取消误标条目。漏标时补充敏感词并重新识别，不要用直接修改导出品代替完整复核。</p></details>
          <details><summary>星号遮盖可以还原吗？</summary><p>不可以。只有假名替换生成的内容可以依靠加密映射与口令还原。</p></details>
          <details><summary>修改了策略或强度，需要重新识别吗？</summary><p>一般可直接重新预览并导出；若修改的是补充敏感词或白名单，应重新识别后再复核。</p></details>
          <details><summary>找不到导出的文件怎么办？</summary><p>桌面端导出完成后会显示完整保存路径。也可以在系统保存对话框中重新选择目标位置，或在导出历史中核对任务记录。</p></details>
        </div>
      </section>

      <section className="docs-section" id="support">
        <h2>联系支持</h2>
        <p>一般使用、授权和订单问题可发送邮件至 <a className="docs-inline-link" href="mailto:15340997323@189.cn">15340997323@189.cn</a>，也可以登录后使用 <Link href="/feedback">意见反馈</Link> 页面。</p>
        <h3>为了更快定位，请提供</h3>
        <ul>
          <li>客户端版本、macOS 版本和问题发生时间。</li>
          <li>文件格式、操作步骤、完整错误文本（意见反馈表单只支持文字，截图请发邮件）。</li>
          <li>授权或订单问题附订单号与激活码即可，不需要提供文档内容。</li>
          <li>识别问题请使用虚构示例说明期望与实际结果，不要直接发送真实敏感片段、映射文件或口令。</li>
        </ul>
      </section>
    </>
  );
}
