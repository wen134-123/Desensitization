export default function ReleaseChecklistPage() {
  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>发布检查清单</h1>
        <p className="legal-updated">检查版本：1.0.4 · 模型 v4 · 过滤层 v2 · 更新日期：2026-11-26</p>
        <section className="legal-section">
          <h2>1. 识别质量门槛</h2>
          <ul className="check-list"><li><span className="status-ok">通过</span>：NER 保留集 2,347 条，每个领域 ≥ 100 条。</li><li><span className="status-ok">通过</span>：PERSON F1 0.999、COMPANY F1 1.000、ADDRESS F1 1.000。</li><li><span className="status-ok">通过</span>：结构化字段用例零误报、零漏报。</li><li><span className="status-ok">通过</span>：过滤层回归全部通过。</li><li><span className="status-ok">通过</span>：强制复核入口保留，低置信候选必须人工确认。</li></ul>
          <p>报告：<code>docs/RELEASE_GATE.md</code>；复测命令：<code>.venv-build/bin/python tools/release_gate.py</code>。</p>
        </section>
        <section className="legal-section">
          <h2>2. 功能与隐私</h2>
          <ul className="check-list"><li><span className="status-ok">通过</span>：上传、识别、复核、导出、映射、还原流程可用。</li><li><span className="status-ok">通过</span>：不需脱敏类别不在复核和预览中标注。</li><li><span className="status-ok">通过</span>：云端反馈默认关闭；上传前显示片段预览和明确勾选。</li><li><span className="status-ok">通过</span>：邮箱验证码登录、游客下单、订单确认和历史订单按邮箱关联接口已实现。</li><li><span className="status-wait">待办</span>：接入真实邮件服务域名与 API 密钥。</li><li><span className="status-wait">待办</span>：接入支付网关并完成退款/争议流程。</li><li><span className="status-wait">待办</span>：Windows 安装包端到端验证。</li><li><span className="status-wait">待办</span>：正式支持邮箱、授权服务域名和用户文档定稿。</li></ul>
        </section>
        <section className="legal-section">
          <h2>3. 发布物料</h2>
          <ul className="check-list"><li>安装包文件名、版本号、SHA-256、包大小已记录。</li><li>发布说明包含新增功能、修复项、已知问题、回滚目标。</li><li>更新清单 <code>manifest.json</code> 已通过 HTTPS 可访问。</li><li>隐私政策、用户协议、支持页、回滚方案已发布。</li></ul>
        </section>
        <section className="legal-section"><h2>4. 当前发布状态</h2><p><b>结论：</b>模型与识别链路满足 Beta 门槛；Windows 端尚未完成安装包和分发链路，因此暂不能标记为正式版。macOS 技术验证包可继续内测，公开分发前应完成签名公证。</p></section>
      </div>
    </div>
  );
}
