import type { Metadata } from "next";
import { DocsPager, DocsSidebar } from "@/components/docs-nav";
import { legalGroups, legalPages } from "@/lib/legal";

export const metadata: Metadata = {
  title: "用户协议",
  description: "遂新脱敏用户协议：软件授权范围、激活与换机规则、订阅与续费、退款与发票、使用限制与责任说明。",
  alternates: { canonical: "/terms" },
};

export default function TermsPage() {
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
            <h1>用户协议</h1>
            <p className="legal-updated">更新日期：2026年12月12日</p>
          </header>
          <div className="legal-summary">
            <b>请务必阅读：</b>遂新脱敏是本地辅助工具，不保证敏感信息识别结果 100% 完整或准确。导出前必须人工复核；不可还原策略一旦外发无法恢复。请保留原件、映射文件和口令。
          </div>

          <section id="terms-scope" className="legal-section">
            <h2>1. 协议范围</h2>
            <p>本协议是你与遂新脱敏开发者之间关于软件下载、安装、试用、购买、激活、更新和使用所订立的协议。你下载安装、登录、下单或使用软件，即表示已阅读并同意本协议。若你是为公司或其他组织使用，应确认已获得该组织的授权。</p>
          </section>

          <section id="terms-service" className="legal-section">
            <h2>2. 服务性质</h2>
            <p>软件在本机提供敏感信息候选识别、替换、预览、导出和还原辅助能力。识别结果是候选建议，不构成法律、财务、审计或合规意见。识别、遮蔽、还原的核心流程可本地完成，但账号、订单、更新、授权校验和明确同意后的质量反馈可能涉及网络服务。</p>
          </section>

          <section id="terms-account" className="legal-section">
            <h2>3. 账号、试用与授权</h2>
            <ul>
              <li>你可以通过邮箱验证码注册和登录，也可以不登录直接下单，并在下单时填写接收邮箱。</li>
              <li>登录账号用于订单查询、退款、开票、反馈和后续服务管理，不是本地文档处理功能的远程账号体系。</li>
              <li>符合条件的邮箱可获赠 3 天试用，试用期从首次激活时开始计算，同一邮箱不重复赠送。</li>
              <li>付费授权为按期订阅，授权期限和设备数量以订单及购买页展示为准；激活后授权绑定本机设备，到期后需续费才能继续使用。历史买断订单仍按原订单约定执行。</li>
              <li>未经授权不得复制、转售、批量分发安装包或激活码，不得绕过、破坏或干扰授权机制。</li>
              <li>你必须保证下单邮箱可接收邮件且由你或你的组织控制。</li>
            </ul>
          </section>

          <section id="terms-orders" className="legal-section">
            <h2>4. 购买、支付与发票</h2>
            <p>你在提交订单前应确认套餐、授权期限、设备数量、价格和邮箱。支付成功后，订单确认、激活信息和必要的使用指引会发送到你填写的邮箱。支付通过支付宝完成；发票按你提交的开票信息开具，你需要保证发票抬头、纳税人识别号、邮箱等信息真实、准确。</p>
            <p>退款与开票规则以购买页和个人中心的实际展示为准。未使用的激活码可在付款后 7 天内通过个人中心申请退款，超出申请期限不再受理退款。已使用的激活码不支持退款；申请退款期间，对应激活码不可激活，退款完成后按规则作废。已开票或存在发票红冲等情形，需按人工审核流程处理。</p>
            <p>如因邮箱填写错误、未及时接收邮件、设备变更或支付机构处理延迟导致无法及时使用，你可以通过联系邮箱申请协助。</p>
          </section>

          <section id="terms-review" className="legal-section">
            <h2>5. 强制复核与数据责任</h2>
            <p>你在导出对外版本前，应当逐条复核识别类别、实体边界和脱敏策略；对漏报和误报承担最终确认责任。选择星号遮盖或严格删除后，对应内容不可通过映射文件还原。你应仅处理有权处理的文件，并自行判断是否满足保密义务、监管要求和合同约定。</p>
            <p>占位符和拟真替换的可逆还原依赖脱敏件、映射文件及你设置的口令；缺少必要文件或口令可能无法还原。未设置口令时，映射文件以明文保存，任何获得该文件的人都可能查看其中的对应关系。</p>
          </section>

          <section id="terms-usage" className="legal-section">
            <h2>6. 禁止用途</h2>
            <ul>
              <li>处理你没有合法权利处理的文件，或用于规避保密义务、监管要求、合同约定。</li>
              <li>将未复核结果当作已合规脱敏版本对外提供。</li>
              <li>上传、传播违法信息，或侵害他人名誉权、隐私权、商业秘密、知识产权等权益。</li>
              <li>逆向工程、反编译、自动化攻击、爬取或破坏网站及服务稳定性，但法律允许的兼容性研究除外。</li>
            </ul>
          </section>

          <section id="terms-updates" className="legal-section">
            <h2>7. 更新、支持与版本回滚</h2>
            <p>开发者可能持续发布更新以修复缺陷、提升识别效果或增强安全。正式发布版本会保留版本号、发布说明和校验信息；发生安装失败、导出异常、授权误判或安全问题时，开发者可暂停新版更新并将用户引导至上一个通过验证的版本。支持请求可通过联系邮箱提交。</p>
          </section>

          <section id="terms-disclaimer" className="legal-section">
            <h2>8. Beta 与免责声明</h2>
            <p>Beta 或测试版本可能存在识别偏差、格式兼容问题或功能变更。开发者不承诺所有行业模板、页眉页脚、扫描件和复杂排版都能完整处理。在适用法律允许的最大范围内，开发者不对因未复核、误用、不可还原策略、第三方软件兼容性、网络中断或数据丢失造成的间接损失承担责任。</p>
          </section>

          <section id="terms-ip" className="legal-section">
            <h2>9. 知识产权</h2>
            <p>软件、界面、文档、网站内容、标识及相关技术的知识产权归开发者或权利人所有。购买或试用仅授予使用许可，不转移软件所有权或源代码权利。</p>
          </section>

          <section id="terms-contact" className="legal-section">
            <h2>10. 协议变更与联系</h2>
            <p>重大变更会在网站公示并更新日期。继续使用新版本表示接受更新后的协议。如需取消云端反馈、查询订单或申请协助，可通过邮箱联系。</p>
            <p>联系邮箱：<a href="mailto:15340997323@189.cn">15340997323@189.cn</a></p>
          </section>
          <DocsPager pages={legalPages} />
        </article>
      </div>
    </div>
  );
}
