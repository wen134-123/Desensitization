export default function PrivacyPage() {
  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>隐私政策</h1>
        <p className="legal-updated">更新日期：2026-11-26 · 适用版本：1.0.4 及后续 Beta</p>
        <div className="legal-summary"><b>核心边界：</b>你的文档、映射文件和口令在本机处理；默认不上传文档内容。云端反馈默认关闭，只有你勾选并确认后才会上传选中的短片段。</div>
        <section className="legal-section">
          <h2>1. 我们处理的数据</h2>
          <h3>1.1 始终保留在本机</h3><p>上传的标书、生成的脱敏文档、映射文件、导出历史、词库、本地反馈数据集和口令保存在你的用户数据目录。脱敏、替换、还原和复核都在本机完成。</p>
          <h3>1.2 授权与更新</h3><p>激活或授权心跳会发送应用版本、机器码、授权码相关信息到授权服务，用于校验许可证和防止一码多用。检查更新只会请求版本清单，不发送文档内容。</p>
          <h3>1.3 可选反馈</h3><p>反馈默认只保存到本机。如果你在客户端明确勾选上传，应用只会发送你在反馈弹窗中逐条确认的复核内容，不会上传完整文档、映射文件或口令。你可以选择“判定与哈希”“判定与实体”“短上下文”或“完整片段”；高风险领域默认使用“判定与哈希”。云端反馈不是匿名数据；选择实体或上下文时片段中可能仍包含敏感信息，开发者仅将其用于识别质量优化。云端反馈默认保留 180 天，可通过支持渠道申请删除。</p>
          <h3>1.4 账号与订单</h3><p>邮箱验证码登录会处理邮箱、验证码哈希、验证码过期时间、失败尝试次数、创建/登录时间和 IP 哈希；不保存明文验证码，也不设置账号密码。下单会处理邮箱、产品版本、金额、订单号、订单状态和备注，用于发送订单确认、下载链接和激活指引。若你先游客下单后登录，历史订单会按邮箱自动关联到账号。</p>
        </section>
        <section className="legal-section">
          <h2>3. 我们不会做的事</h2>
          <ul><li>不会默认上传、转售或用于广告的文档内容。</li><li>不会上传完整文档、映射文件或口令。</li><li>不会保存账号密码或明文验证码。</li><li>不会在你未勾选同意时上传复核片段。</li><li>不会将文档内容用于训练云端模型。</li></ul>
        </section>
        <section className="legal-section">
          <h2>4. 存储与保留</h2><p>本机任务和导出历史会按应用设定的保留策略保存，你可以在导出历史中删除记录。云端反馈仅用于识别质量分析与后续本地模型改进；开发者应按最小必要周期保留，并可在收到删除请求后删除对应记录。授权记录按合同和法规要求保留。</p>
        </section>
        <section className="legal-section">
          <h2>5. 你的控制权</h2>
          <ul><li>可以断网使用核心脱敏功能。</li><li>可以在反馈弹窗取消云端上传。</li><li>可以在上传前预览并取消不需要的片段。</li><li>可以删除本机导出历史。</li><li>可以通过支持渠道申请查询、更正、删除云端反馈记录。</li></ul>
        </section>
        <section className="legal-section">
          <h2>6. 联系我们</h2>
          <p>隐私请求：<a href="mailto:privacy@bidredact.example">privacy@bidredact.example</a><br />一般支持：<a href="mailto:support@bidredact.example">support@bidredact.example</a></p>
        </section>
      </div>
    </div>
  );
}
