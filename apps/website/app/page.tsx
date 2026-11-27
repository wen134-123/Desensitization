import Link from "next/link";
import { DownloadButton } from "@/components/download-button";

export default function Home() {
  return (
    <>
      <section id="top" className="hero">
        <div className="container hero-grid">
          <div className="hero-copy">
            <span className="pill">Beta · 纯本地 · 强制复核</span>
            <h1>先把敏感信息收一遍，<br />再交给人工确认一遍</h1>
            <p>BidRedact 是标书脱敏辅助工作台，不是免审工具。它帮你在本机找出公司、人名、电话、证件、报价等候选信息；导出前必须逐条复核。</p>
            <div className="cta-group">
              <Link className="btn btn-primary" href="/checkout?plan=single">立即购买</Link>
              <a className="btn btn-ghost" href="#scope">查看支持范围</a>
            </div>
            <ul className="trust-line">
              <li>试用无期限</li><li>游客可下单</li><li>可断网使用</li><li>支持 .docx / .txt / .md</li>
            </ul>
          </div>
          <div className="hero-visual" aria-hidden="true">
            <div className="ui-window">
              <div className="ui-topbar"><i /><i /><i /><span>脱敏前后对比预览</span></div>
              <div className="ui-columns">
                <div className="ui-panel danger">
                  <b>脱敏前</b>
                  <p>本项目由<mark className="hl">华信科技有限公司</mark>承建，项目负责人为<mark className="hl">张伟</mark>。</p>
                  <p>联系电话：<mark className="hl">13812345678</mark>，报价 <mark className="hl">¥8,600,000</mark>。</p>
                </div>
                <div className="ui-panel safe">
                  <b>脱敏后</b>
                  <p>本项目由<mark className="mask">【公司A】</mark>承建，项目负责人为<mark className="mask">【张某某】</mark>。</p>
                  <p>联系电话：<mark className="mask">138****5678</mark>，报价 <mark className="mask">¥*,***,***</mark>。</p>
                </div>
              </div>
            </div>
            <div className="floating-chip">识别命中 <b>15</b></div>
            <div className="floating-chip chip-green">映射已加密</div>
          </div>
        </div>
      </section>

      <section className="metric-strip">
        <div className="container metric-grid">
          <div><b>10+</b><span>候选敏感类别</span></div>
          <div><b>3</b><span>类别级脱敏策略</span></div>
          <div><b>100%</b><span>处理与替换在本机</span></div>
          <div><b>0</b><span>文档上传次数</span></div>
          <div><b>3</b><span>还原三要素</span></div>
        </div>
      </section>

      <section className="section pain">
        <div className="container">
          <div className="section-head"><span className="eyebrow">常见痛点</span><h2>手工脱敏，为什么总是心惊胆战</h2><p>标书不只正文有敏感信息，页眉、表格、脚注和批注里也藏着风险。</p></div>
          <div className="card-grid three">
            <article className="card"><span className="icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M4 7h16M4 12h10M4 17h6"/><circle cx="18" cy="17" r="3.2"/></svg></span><h3>删不干净</h3><p>页眉页脚、表格深处，总有漏网的账号和名字。人工复查三遍也不敢说没有。</p></article>
            <article className="card"><span className="icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M12 5v14M5 12h14"/></svg></span><h3>删了回不来</h3><p>交出去的版本要改？没有底稿对照，谁也还原不回来。</p></article>
            <article className="card"><span className="icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M4 8l8 5 8-5"/><rect x="3" y="5" width="18" height="14" rx="3"/></svg></span><h3>在线工具不敢用</h3><p>标书上传到别人服务器？投标文件泄露一个字都是事故。</p></article>
          </div>
        </div>
      </section>

      <section id="features" className="section features">
        <div className="container">
          <div className="section-head"><span className="eyebrow">核心功能</span><h2>为标书场景做的四件事</h2></div>
          <div className="card-grid four">
            <article className="feature-card"><h3>10+ 类候选信息识别</h3><p>公司、人名、电话、证件、银行卡、邮箱、地址、报价、项目代号、信用代码。</p></article>
            <article className="feature-card"><h3>三种脱敏方式任选</h3><p>假名替换、星号遮盖、严格删除。可按类别分别配置，也可全部统一。</p></article>
            <article className="feature-card"><h3>强制预览复核</h3><p>每处命中高亮列出。认错的删掉，漏的手动补，确认后再导出。</p></article>
            <article className="feature-card"><h3>处理报告留痕</h3><p>自动统计命中类别与数量，执行防漏扫描，结果保存在本机。</p></article>
          </div>
        </div>
      </section>

      <section className="section reversible">
        <div className="container reversible-grid">
          <div className="reversible-copy">
            <span className="eyebrow">差异化能力</span>
            <h2>脱出去的标书，还能一字不差地找回来</h2>
            <p>假名替换会写入映射文件。映射文件可用口令加密，还原时必须同时具备三个条件。</p>
            <ol className="restore-steps"><li>脱敏后的文档</li><li>加密映射文件</li><li>映射口令</li></ol>
            <p className="muted">找回来是原件，删掉映射就永远无法还原。</p>
          </div>
          <div className="demo-cards" aria-label="脱敏与还原示例">
            <article className="demo-card"><header>脱敏件</header><p>本项目由【公司A】承建，项目负责人为【张某某】。</p><footer>+ 加密映射文件</footer></article>
            <div className="arrow"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M5 12h14M13 6l6 6-6 6"/></svg><span>口令 + 映射</span></div>
            <article className="demo-card original"><header>还原件</header><p>本项目由华信科技承建，项目负责人为张伟。</p><footer>逐字还原</footer></article>
          </div>
        </div>
      </section>

      <section className="section privacy">
        <div className="container privacy-grid">
          <div className="shield"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M24 5l16 6v13c0 10-7 17-16 19-9-2-16-9-16-19V11z"/><path d="m16 24 6 6 11-11"/></svg></div>
          <div>
            <span className="eyebrow">隐私边界</span>
            <h2>你的标书，一个字节都不会离开这台电脑</h2>
            <ul className="check-list"><li>所有识别与替换在本机完成，软件全程可断网使用。</li><li>唯一的联网行为是授权心跳，只发送机器码与版本号。</li><li>不上传、不缓存、不分析你的文档。</li><li>想验证？拔掉网线再跑一遍就知道。</li></ul>
          </div>
        </div>
      </section>

      <section id="scope" className="section scope">
        <div className="container">
          <div className="section-head"><span className="eyebrow">上线范围</span><h2>当前支持范围与复核要求</h2><p>我们按风险逐步开放。所有导出都要求进入复核页确认；软件不会声称自动识别 100%。</p></div>
          <div className="card-grid three">
            <article className="card"><span className="badge ready">正式支持</span><h3>招投标与财税凭证</h3><p>公司/单位、人名、电话、身份证、银行账号、邮箱、地址、报价金额、项目编号、信用代码等主要候选字段。</p></article>
            <article className="card"><span className="badge beta">Beta 覆盖</span><h3>法律 / 人事组织 / 政务信创</h3><p>已纳入模型与样本评测，但真实文档形态更多，仍必须人工复核后再外发。</p></article>
            <article className="card"><span className="badge experimental">实验支持</span><h3>金融审计 / 贸易跨境 / 医疗健康 / 知识产权</h3><p>可处理常见片段，但对专业格式和复杂表格的覆盖有限，建议先用于内测。</p></article>
          </div>
          <div className="notice-card"><b>上线原则</b><p>规则与词库处理结构化字段；本地模型提供候选；用户必须复核边界、类别和是否脱敏。星号遮盖、涂色遮罩与严格删除不可还原。</p></div>
        </div>
      </section>

      <section id="download" className="section download">
        <div className="container">
          <div className="section-head"><span className="eyebrow">下载安装</span><h2>下载 Beta 安装包，在本机使用</h2><p>Windows 是当前首发平台；macOS 提供技术验证包。安装后无需配置 Python 环境。试用版全功能，每次导出限 3 页。</p></div>
          <div className="download-grid">
            <article className="download-card">
              <div><span className="os">Windows</span><b>BidRedactSetup.exe</b><small>Beta 筹备中 · Win 10+</small></div>
              <DownloadButton />
              <p className="sha">安装包和 SHA-256 将在通过端到端验证后发布</p>
            </article>
            <article className="download-card">
              <div><span className="os">macOS</span><b>BidRedact.app</b><small>技术验证 · Apple Silicon</small></div>
              <a className="btn btn-ghost" href="mailto:support@bidredact.example?subject=BidRedact%20macOS%20%E6%8A%80%E6%9C%AF%E9%AA%8C%E8%AF%81%E7%89%88">邮件获取技术验证版</a>
              <p className="sha">正式分发前需完成签名与公证</p>
            </article>
          </div>
        </div>
      </section>

      <section id="pricing" className="section pricing">
        <div className="container">
          <div className="section-head"><span className="eyebrow">价格</span><h2>价格预告，Beta 阶段未开放支付</h2></div>
          <div className="price-grid">
            <article className="price-card"><h3>单设备版</h3><div className="amount"><em>¥</em>199</div><ul><li>1 台设备</li><li>永久使用</li><li>1 年免费更新</li></ul><Link className="btn btn-ghost" href="/checkout?plan=single">提交邮箱订单</Link></article>
            <article className="price-card featured"><span>推荐</span><h3>双设备版</h3><div className="amount"><em>¥</em>299</div><ul><li>2 台设备</li><li>永久使用</li><li>1 年免费更新</li></ul><Link className="btn btn-primary" href="/checkout?plan=dual">提交邮箱订单</Link></article>
          </div>
          <p className="pricing-note">Beta 阶段仅创建待确认订单，不假装支付成功；人工确认后再发送下载与激活指引。</p>
        </div>
      </section>

      <section id="faq" className="section faq">
        <div className="container">
          <div className="section-head"><span className="eyebrow">常见问题</span><h2>使用前，先看清楚边界</h2></div>
          <details open><summary>识别准确吗？</summary><p>BidRedact 不承诺自动识别 100%。它先给出候选结果，再要求你逐条确认后导出。</p></details>
          <details><summary>文档会上传吗？</summary><p>识别、替换、还原和导出都在本机完成；云端反馈默认关闭，只有明确勾选后才上传确认过的片段。</p></details>
          <details><summary>能还原吗？</summary><p>假名替换可还原，需要脱敏后的文档、加密映射文件和口令三者同时具备。星号遮盖、涂色遮罩和严格删除不可还原。</p></details>
          <details><summary>支持什么格式？</summary><p>当前支持 .docx / .txt / .md；PDF 和扫描件暂不支持。</p></details>
        </div>
      </section>

      <section className="final-cta">
        <div className="container">
          <h2>先把敏感信息收一遍，再交给人工确认一遍</h2>
          <div className="cta-group"><Link className="btn btn-primary" href="/checkout?plan=single">立即购买</Link><Link className="btn btn-light" href="/#scope">查看支持范围</Link></div>
        </div>
      </section>
    </>
  );
}
