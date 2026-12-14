import type { Metadata } from "next";
import { DocsPager, DocsSidebar } from "@/components/docs-nav";
import { legalGroups, legalPages } from "@/lib/legal";

export const metadata: Metadata = {
  title: "隐私政策",
  description: "遂新脱敏隐私政策：文档识别与脱敏全程在本机完成，不上传文档；官网账号、订单、支付与开票数据的处理方式与用户权利说明。",
  alternates: { canonical: "/privacy" },
};

export default function PrivacyPage() {
  return (
    <div className="legal-document page-plain docs-page">
      <div className="container docs-shell">
        <DocsSidebar
          pages={legalPages}
          groups={legalGroups}
          title="遂新脱敏 · 法律条款"
          currentLabel="当前页面"
          footerHref="/docs"
          footerLabel="返回文档中心 ↗"
        />
        <article className="docs-main legal-article">
          <header className="docs-header legal-header">
            <div className="docs-eyebrow">法律条款</div>
            <h1>隐私政策</h1>
            <p className="legal-updated">更新日期：2026年12月12日</p>
          </header>
          <div className="legal-summary">
            <b>核心边界：</b>文档识别、复核、遮蔽、导出和还原均在本机完成，完成激活后核心文档处理可断网使用。客户端联网仅用于首次激活与授权校验、产品公告与手动检查更新，以及你逐条确认并同意上传的识别反馈。官网的账号、订单、支付、退款和开票数据按本政策另行处理；完整文档、映射文件与还原口令不会主动上传。
          </div>

          <section id="privacy-data" className="legal-section">
            <h2>1. 我们处理的数据</h2>
            <h3>1.1 始终保留在本机</h3>
            <p>导入的文档、生成的脱敏文档、映射文件、导出历史、补充敏感词、白名单和本地反馈数据集保存在本机任务目录或你选择的保存位置。还原口令仅用于本机加密和解密，不上传，也不写入映射文件或处理报告。未设置口令时，映射文件会以明文保存，请你自行妥善保管。</p>
            <h3>1.2 首次激活与授权校验</h3>
            <p>首次激活和周期性授权校验会发送激活码、机器标识、应用版本号等授权所需信息，用于签发和校验许可证、绑定设备及计算有效期。不发送文档内容、文件名或识别结果。</p>
            <h3>1.3 产品公告与手动检查更新</h3>
            <p>客户端启动时会获取产品公告，用于展示维护或版本通知；只有你主动点击检查更新时，才会请求版本清单，并在你选择后下载安装包。相关请求可能包含当前版本号与操作系统类型，不包含文档数据。</p>
            <h3>1.4 识别反馈片段（默认关闭）</h3>
            <p>反馈默认只保存到本机。如果你在反馈弹窗中明确勾选上传，应用只会发送你在弹窗中逐条确认的复核内容，不会上传完整文档、映射文件或口令。你可以选择“判定与哈希”“判定与实体”“短上下文”或“完整片段”；高风险领域强制使用“判定与哈希”。云端反馈仅用于识别质量分析与后续本地模型改进，云端反馈默认保留 180 天，可通过支持邮箱申请删除。</p>
            <h3>1.5 账号与订单</h3>
            <p>邮箱验证码登录会处理邮箱、验证码哈希、验证码过期时间、失败尝试次数、创建/登录时间和 IP 哈希；不保存明文验证码，也不设置账号密码。下单会处理邮箱、套餐、金额、订单号和订单状态，用于订单交付、查询和售后；支付成功后会发送订单确认、激活码及必要的使用指引。若你先游客下单后登录，历史订单会按邮箱自动关联到账号。</p>
            <h3>1.6 支付与开票</h3>
            <p>支付过程中，支付机构可能处理支付流水、订单号和支付状态。开具发票时，我们会处理你主动提交的发票抬头、纳税人识别号、接收邮箱等开票信息。我们不会要求你在软件内上传完整合同、证件原件或银行密码。</p>
          </section>

          <section id="privacy-purpose" className="legal-section">
            <h2>2. 法律依据与处理目的</h2>
            <p>我们依据以下目的处理信息：提供软件下载、识别、脱敏和还原功能；创建和验证账号；生成、查询和交付订单；发送交易与支持邮件；校验授权；防范滥用和安全风险；在你明确同意后收集识别质量反馈；依法履行开票、记录保存和监管义务。</p>
          </section>

          <section id="privacy-third-parties" className="legal-section">
            <h2>3. 第三方服务</h2>
            <ul>
              <li><b>阿里云计算服务：</b>用于运行官网、API、数据库、客户端安装包和更新清单。</li>
              <li><b>Resend 邮件服务：</b>用于发送验证码、支付成功通知、激活信息和发票状态通知。</li>
              <li><b>支付宝：</b>用于完成收款、退款和支付状态确认。</li>
              <li><b>开票所需服务：</b>用于根据你提交的信息开具和交付发票。</li>
            </ul>
            <p>我们仅向上述服务提供完成对应功能所必需的信息，并要求其按约定和适用法律处理数据。</p>
          </section>

          <section id="privacy-commitments" className="legal-section">
            <h2>4. 我们不会做的事</h2>
            <ul>
              <li>不会默认上传、转售或用于广告的文档内容。</li>
              <li>不会上传完整文档、映射文件或口令。</li>
              <li>不会保存账号密码或明文验证码。</li>
              <li>不会在你未勾选同意时上传复核片段。</li>
              <li>不会将你的完整文档用于云端模型训练。</li>
            </ul>
          </section>

          <section id="privacy-retention" className="legal-section">
            <h2>5. 存储与保留</h2>
            <p>本机任务目录内的导入文档、处理文件、映射文件和导出文件默认在 24 小时后自动清理，你主动另存到其他位置的文件不受该清理影响；需要长期保留的脱敏件和映射文件请及时另存。你可以在导出历史中删除记录。验证码在过期或验证完成后失效；访问和安全日志按最小必要周期保留；云端反馈默认保留 180 天；订单和发票相关记录按法律、税务和审计要求保存；授权记录按合同和法规要求保留。</p>
          </section>

          <section id="privacy-security" className="legal-section">
            <h2>6. 安全措施</h2>
            <p>我们采用 HTTPS 传输、访问控制、令牌校验、哈希存储、最小化收集和日志审计等措施保护数据。但没有任何系统能够保证绝对安全。如发生影响你权益的安全事件，我们会按适用法律告知并采取补救措施。</p>
          </section>

          <section id="privacy-rights" className="legal-section">
            <h2>7. 你的权利</h2>
            <ul>
              <li>查询、更正或删除你的账号信息、订单信息和云端反馈记录。</li>
              <li>取消云端反馈上传，或在反馈弹窗取消不需要上传的片段。</li>
              <li>删除本机导出历史，或申请协助清理云端可识别记录。</li>
              <li>在法律允许范围内撤回同意；撤回后对应联网功能可能无法继续使用。</li>
              <li>投诉或询问本政策的执行情况。</li>
            </ul>
            <p>你可通过联系邮箱提出请求。为保护账号和数据安全，我们可能需要通过订单邮箱或购买记录核实身份。</p>
          </section>

          <section id="privacy-storage" className="legal-section">
            <h2>8. Cookie 与本地存储</h2>
            <p>官网使用浏览器本地存储保存登录会话等必要状态，不用于第三方广告追踪；当前未接入第三方广告或行为统计 SDK。你可以通过浏览器设置清除这些数据，清除后可能需要重新登录。</p>
          </section>

          <section id="privacy-minors" className="legal-section">
            <h2>9. 未成年人保护</h2>
            <p>本产品面向企业和专业用户，不面向儿童设计。如发现儿童在未获得监护人同意的情况下提供了个人信息，可通过联系邮箱申请删除。</p>
          </section>

          <section id="privacy-contact" className="legal-section">
            <h2>10. 政策变更与联系</h2>
            <p>我们可能因产品功能、法律要求或服务结构调整更新本政策，并在本页公示更新日期。重大变更会通过官网或服务内提示告知。</p>
            <p>联系邮箱：<a href="mailto:15340997323@189.cn">15340997323@189.cn</a></p>
          </section>
          <DocsPager pages={legalPages} />
        </article>
      </div>
    </div>
  );
}
