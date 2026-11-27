export default function TermsPage() {
  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>用户协议</h1>
        <p className="legal-updated">更新日期：2026-11-26 · 适用版本：1.0.4 及后续 Beta</p>
        <div className="legal-summary"><b>请务必阅读：</b>BidRedact 是本地辅助工具，不保证识别 100%。导出前必须人工复核；不可还原策略一旦外发无法恢复。</div>
        <section className="legal-section"><h2>1. 服务性质</h2><p>本软件在本机提供敏感信息候选识别、替换、预览、导出和还原辅助能力。识别结果仅为候选建议，不构成法律、财务、审计或合规意见。</p></section>
        <section className="legal-section"><h2>2. 强制复核</h2><p>你在导出对外版本前，应当逐条复核识别类别、实体边界和脱敏策略；对漏报和误报承担最终确认责任。选择星号遮盖、涂色遮罩或严格删除后，对应内容不可通过映射文件还原。</p></section>
        <section className="legal-section"><h2>3. 授权范围</h2><p>按已购买的许可证类型授权使用。许可证绑定机器码；试用版可全功能评估，但导出页数受限。未经授权不得复制、反编译、绕过授权、批量分发安装包或许可码。</p></section>
        <section className="legal-section"><h2>4. 邮箱账号与订单</h2><p>你可以通过邮箱验证码注册和登录；也可以不登录，在下单时填写邮箱接收订单确认、下载链接与激活指引。登录后，历史订单会按邮箱自动关联。你必须保证下单邮箱可接收邮件且由你控制。</p></section>
        <section className="legal-section"><h2>5. 禁止用途</h2><ul><li>处理你没有合法权利处理的文件。</li><li>利用软件规避保密义务、监管要求或合同约定。</li><li>将未复核结果当作已合规脱敏版本对外提供。</li><li>上传、传播违法信息或侵犯他人权益的信息。</li></ul></section>
        <section className="legal-section"><h2>6. Beta 免责声明</h2><p>Beta 版可能存在识别偏差、格式兼容问题或功能变更。我们在发布清单中列明已验证范围，但不承诺所有行业模板、页眉页脚、扫描件和复杂排版都能完整处理。</p></section>
        <section className="legal-section"><h2>7. 责任限制</h2><p>在适用法律允许的最大范围内，开发者不对因未复核、误用、不可还原策略、第三方软件兼容性、网络中断或数据丢失造成的间接损失承担责任。你应当在正式外发前保留原件、映射文件和复核记录。</p></section>
        <section className="legal-section"><h2>8. 协议变更</h2><p>重大变更会在网站公示并更新日期。继续使用新版本表示接受更新后的协议。</p></section>
      </div>
    </div>
  );
}
