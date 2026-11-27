export default function SupportPage() {
  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>支持与版本回滚</h1>
        <p className="legal-updated">更新日期：2026-11-26</p>
        <section className="legal-section">
          <h2>1. 支持渠道</h2>
          <table>
            <thead><tr><th>类型</th><th>渠道</th><th>响应目标</th></tr></thead>
            <tbody>
              <tr><td>一般问题</td><td><a href="mailto:support@bidredact.example">support@bidredact.example</a></td><td>1 个工作日</td></tr>
              <tr><td>激活/授权</td><td><a href="mailto:license@bidredact.example">license@bidredact.example</a></td><td>1 个工作日</td></tr>
              <tr><td>邮箱登录/订单</td><td><a href="mailto:orders@bidredact.example">orders@bidredact.example</a></td><td>1 个工作日</td></tr>
              <tr><td>隐私请求</td><td><a href="mailto:privacy@bidredact.example">privacy@bidredact.example</a></td><td>5 个工作日</td></tr>
              <tr><td>紧急漏洞</td><td>邮件标题加 <code>[SECURITY]</code></td><td>24 小时内确认</td></tr>
            </tbody>
          </table>
        </section>
        <section className="legal-section"><h2>2. 提问时请提供</h2><ul><li>应用版本、操作系统版本、CPU 架构。</li><li>文件格式、是否包含表格/页眉页脚/批注。</li><li>操作步骤、提示截图或错误文本。</li><li>如有识别问题：领域标签、期望结果和当前结果；不要直接发送真实敏感片段。</li></ul></section>
        <section className="legal-section">
          <h2>3. 更新与回滚</h2>
          <p>每个版本发布前记录版本号、发布说明、SHA-256、包大小、已知问题、回滚目标版本。更新服务通过 HTTPS 清单分发；客户端只下载清单中声明的安装包。</p>
          <h3>回滚触发条件</h3>
          <ul><li>安装包无法启动或签名校验失败。</li><li>导出文档损坏、还原失败或映射加密异常。</li><li>授权误判导致付费用户无法使用。</li><li>出现安全漏洞或隐私边界破坏。</li></ul>
          <h3>回滚步骤</h3>
          <ol className="check-list"><li>暂停新版本清单发布，避免更多用户升级。</li><li>将 <code>manifest.json</code> 的 <code>version</code>、<code>url</code>、<code>sha256</code> 切回上一个通过验证的版本。</li><li>在支持页发布事故说明和临时绕过方法。</li><li>修复后重跑发布门槛和端到端验证，再重新发布。</li></ol>
        </section>
        <section className="legal-section"><h2>4. 当前支持范围</h2><p>当前为 Beta。支持 <code>.docx / .txt / .md</code>；PDF 和扫描件暂不支持。建议正式外发前始终保留原件、映射文件和口令。</p></section>
      </div>
    </div>
  );
}
