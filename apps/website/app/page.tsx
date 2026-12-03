import Link from "next/link";
import { DownloadButton } from "@/components/download-button";
import { ScenarioTabs } from "@/components/scenario-tabs";

const capabilityCards = [
  {
    icon: "M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z",
    title: "30 类敏感信息识别",
    copy: "公司、人名、证件、银行卡、票号、VIN、案号、地址……四层识别：词库 → 正则 → 语义模型 → 残差扫描兜底。",
  },
  {
    icon: "M4 6h16M4 12h10M4 18h6",
    title: "4 种脱敏策略",
    copy: "假名替换（可还原）、星号遮盖、涂色遮罩、严格删除——按类别分别配置。",
  },
  {
    icon: "M12 4v16M5 12h14",
    title: "预览复核",
    copy: "每处命中高亮列出，认错的删掉、漏的手动补，确认后才导出。",
  },
  {
    icon: "M8 5h8M8 19h8M5 8h14v8H5z",
    title: "处理报告留痕",
    copy: "每次导出自动生成报告：命中统计、遮蔽档位、残差扫描结果，存档备查。",
  },
];

const sideCards = [
  { tag: "档位", title: "三档遮蔽强度", copy: "严格合规（全遮，对外提交/监管报送）· 平衡（默认，保留少量对账字符）· 可读对账（内部整理，保留更多）。" },
  { tag: "外发", title: "外发模式", copy: "一键收紧：日期、银行支行等低敏信息在内部版保留、外发版自动遮蔽——一个开关切换两套口径。" },
  { tag: "还原", title: "可逆还原", copy: "假名替换的类别写入加密映射，脱敏件 + 映射 + 口令三要素逐字还原；星号遮盖不可还原，导出前明确提示。" },
  { tag: "词库", title: "词库定制", copy: "公司白名单、行业词库界面化管理，误报自己动手修。" },
];

const scenarios = [
  { label: "投标标书", copy: "报价、工期、保证金、项目代号、人员资质——标书泄漏点逐类覆盖。" },
  { label: "合同与卷宗", copy: "案号、当事人、证照编号、不动产证号、微信/QQ 记录——诉讼与合同文件同样适用。" },
  { label: "审计底稿", copy: "财务三表、流水对手方、贷款卡、发票号——金额遮蔽保留量纲，账期可按档位保留。" },
  { label: "通用商务文档", copy: "邮箱、电话、地址、内部代号——日常商务文件快速清理。" },
];

const faqs = [
  ["试用版有什么限制？", "试用无期限、无需注册；导出限制见下载页说明。"],
  ["我的标书会被上传吗？", "不会。识别与遮蔽全程本机；反馈上传默认关闭，开启也由你逐条授权。"],
  ["星号遮盖和假名替换怎么选？", "要还原选假名；确定不回改选星号。复核页按类别单独切换。"],
  ["「外发模式」是什么？", "内部版保留日期、支行名便于对账；勾选外发后这些也自动遮蔽——一套工具出两种口径的文件。"],
  ["支持 PDF / 扫描件吗？", "暂不支持，当前支持 .docx / .txt / .md；图片、印章需人工处理。"],
  ["识别错了怎么办？", "预览复核页手动修 + 导出前自动残差扫描二次兜底。"],
  ["换电脑怎么办？", "机器码绑定，「帮助-解绑」自助换绑，每年 2 次。"],
  ["发票怎么开？", "支付后凭订单号申请电子发票。"],
];

export default function Home() {
  return (
    <>
      <section className="hero-v2" id="top">
        <div className="gradient-orb orb-hero" aria-hidden="true" />
        <div className="container hero-grid-v2">
          <div>
            <span className="hero-eyebrow">BidRedact · v1.0.11 · 本地脱敏工作台</span>
            <h1>文档发出去之前，<br />先把敏感信息收干净</h1>
            <p>30 类敏感信息识别，星号遮盖或假名替换。三档遮蔽强度：对内对账留字符，对外提交一键收紧。全程本机运行，文档不上传。</p>
            <div className="hero-actions">
              <DownloadButton className="btn btn-accent" href="/download" label="免费下载 macOS" />
              <Link className="link-strong" href="/#features">看看三档强度 →</Link>
            </div>
            <ul className="hero-trust"><li>试用无期限</li><li>无需注册</li><li>可断网使用</li></ul>
          </div>
          <div className="hero-stage" aria-hidden="true">
            <div className="product-window">
              <div className="window-bar"><i /><i /><i /><span>脱敏前后对比预览</span></div>
              <div className="window-body">
                <div className="doc-panel before"><b>脱敏前</b><p>本项目由<mark>华信科技有限公司</mark>承建，负责人为<mark>张伟</mark>。</p><p>联系电话：<mark>13812345678</mark>，报价 <mark>¥8,600,000</mark>。</p></div>
                <div className="doc-panel after"><b>脱敏后</b><p>本项目由<mark className="replaced">【公司A】</mark>承建，负责人为<mark className="masked">张**</mark>。</p><p>联系电话：<mark className="masked">138****5678</mark>，报价 <mark className="masked">¥*,***,***</mark>。</p></div>
              </div>
            </div>
            <span className="float-chip chip-blue">残余扫描：0 处</span>
            <span className="float-chip chip-green">映射已加密</span>
          </div>
        </div>
      </section>

      <section className="metric-zone"><div className="container metric-card-v2"><div className="metric-grid-v2"><div><b>30</b><span>类敏感信息</span></div><div><b>4</b><span>种脱敏策略</span></div><div><b>3</b><span>档遮蔽强度</span></div><div><b>100%</b><span>本机处理</span></div><div><b>0</b><span>条默认上传</span></div></div><small>数字来自 v11 引擎实现，欢迎断网验证。</small></div></section>

      <section className="section-v2" id="features">
        <div className="container">
          <div className="section-head-v2"><span>核心能力</span><h2>从识别到导出，一次闭环</h2></div>
          <div className="capability-matrix">
            <article className="matrix-main">
              <header><span className="matrix-badge">脱敏工作台</span><h3>识别 · 策略 · 复核 · 留痕</h3></header>
              <div className="matrix-subcards">
                {capabilityCards.map((card) => (
                  <article key={card.title}>
                    <i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d={card.icon} /></svg></i>
                    <h4>{card.title}</h4><p>{card.copy}</p>
                  </article>
                ))}
              </div>
            </article>
            <div className="matrix-side">
              {sideCards.map((card) => (
                <article key={card.title}><span>{card.tag}</span><h4>{card.title}</h4><p>{card.copy}</p></article>
              ))}
            </div>
          </div>
          <div className="matrix-link"><Link href="/help">查看 30 类清单与三档对照表 ↗</Link></div>
        </div>
      </section>

      <section className="section-v2 dual-mode" id="modes">
        <div className="container">
          <div className="section-head-v2"><span>还原策略</span><h2>两种遮蔽，两种找回方式</h2><p>选哪种你说了算。复核页每个类别都能单独切换。</p></div>
          <div className="mode-grid">
            <article className="mode-card"><header>星号遮盖（默认）</header><div><p>法定代表人：<b>钱**</b></p><p>身份证：<b>320506********18</b></p></div><footer>不可还原——适合确定不再回改的文件</footer></article>
            <article className="mode-card reversible"><header>假名替换（可选）</header><div><p>本项目由<b>【公司A】</b>承建，负责人为<b>【张某某】</b></p></div><footer>脱敏件 + 映射 + 口令 = 逐字还原原件</footer></article>
          </div>
          <p className="mode-note">映射文件用口令加密，存在你手里。星号省心，假名留后路。</p>
        </div>
      </section>

      <section className="section-v2 privacy-v2" id="privacy">
        <div className="container privacy-layout">
          <div className="shield-v2"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z" /></svg></div>
          <div>
            <span className="eyebrow-v2">隐私边界</span>
            <h2>你的文档，一个字节都不会主动离开这台电脑</h2>
            <ul><li>识别、遮蔽、还原全部在本机完成，软件可全程断网使用。</li><li>联网行为只有三种：每 7 天授权心跳（仅机器码 + 版本号）、手动检查更新、逐条授权后的识别反馈片段。</li><li>反馈上传默认关闭；开启也只传片段，永不传完整文档、映射和口令。</li><li>想验证？断网跑一遍 + 官网开源说明对照。</li></ul>
            <small>以上承诺写入隐私政策，欢迎逐条核对。</small>
          </div>
        </div>
      </section>

      <section className="section-v2" id="scenario">
        <div className="container">
          <div className="section-head-v2"><span>适用场景</span><h2>四类高敏文档，同一套本地流程</h2></div>
          <ScenarioTabs />
          <small className="scenario-note">以上场景均经过真实文档多轮复核实测，非能力宣称。</small>
        </div>
      </section>

      <section className="section-v2" id="download">
        <div className="container download-layout">
          <article className="download-main"><span className="download-tag">macOS</span><h3>BidRedact for macOS</h3><p>试用无期限 · 无需注册 · 支持 .docx / .txt / .md</p><DownloadButton className="btn btn-accent" href="/download" label="立即下载" /></article>
          <article className="download-main pending"><span className="download-tag">Windows</span><h3>BidRedact for Windows</h3><p>安装包筹备中，发布后开放下载。</p></article>
        </div>
      </section>

      <section className="section-v2" id="pricing">
        <div className="container">
          <div className="section-head-v2"><span>价格</span><h2>一次买断，按授权数选择</h2></div>
          <div className="price-grid-v2">
            <article><h3>单设备授权</h3><div className="amount-v2"><em>¥</em>199</div><ul><li>1 台设备</li><li>更新期内持续更新</li><li>电子发票</li></ul><Link className="btn btn-outline-blue" href="/checkout?plan=single">立即购买</Link></article>
            <article className="featured"><span>推荐</span><h3>双设备授权</h3><div className="amount-v2"><em>¥</em>299</div><ul><li>2 台设备</li><li>更新期内持续更新</li><li>优先支持</li></ul><Link className="btn btn-accent" href="/checkout?plan=dual">立即购买</Link></article>
          </div>
          <p className="price-note">更新到期后软件可继续使用 / 续更新 ¥99/年 / 试用限制见下载页说明。</p>
        </div>
      </section>

      <section className="section-v2" id="faq">
        <div className="container">
          <div className="section-head-v2"><span>常见问题</span><h2>上线前最常被问到的 8 件事</h2></div>
          <div className="faq-grid">{faqs.map(([question, answer]) => (<details key={question}><summary>{question}</summary><p>{answer}</p></details>))}</div>
        </div>
      </section>

      <section className="final-cta-v2">
        <div className="gradient-orb orb-cta" aria-hidden="true" />
        <div className="container"><h2>先把下一份标书，交给自己人审一遍</h2><div className="cta-group"><DownloadButton className="btn btn-accent" href="/download" label="免费下载" /><Link className="btn btn-transparent" href="/support">联系我们</Link></div></div>
      </section>
    </>
  );
}
