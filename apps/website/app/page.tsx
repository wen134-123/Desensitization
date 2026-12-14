import type { Metadata } from "next";
import Link from "next/link";
import { DownloadButton } from "@/components/download-button";
import { HeroBanner } from "@/components/hero-banner";
import { PricingCards } from "../components/pricing-cards";
import { ScenarioTabs } from "@/components/scenario-tabs";

const capabilityCards = [
  {
    icon: "/feature-recognition.png",
    title: "30 类敏感信息识别",
    copy: "公司、人名、证件、银行卡、票号、VIN、案号、地址……四层识别：词库 → 正则 → 语义模型 → 残差扫描兜底。",
  },
  {
    icon: "/feature-strategy.png",
    title: "4 种脱敏策略",
    copy: "假名替换（可还原）、星号遮盖、涂色遮罩、严格删除——按类别分别配置。",
  },
  {
    icon: "/feature-review.png",
    title: "预览复核",
    copy: "每处命中高亮列出，认错的删掉、漏的手动补，确认后才导出。",
  },
  {
    icon: "/feature-report.png",
    title: "处理报告留痕",
    copy: "每次导出自动生成报告：命中统计、遮蔽档位、残差扫描结果，存档备查。",
  },
];

const sideCards = [
  { title: "三档遮蔽强度", copy: "严格合规（所有敏感类别至少星号遮盖）· 平衡（默认，保留少量对账字符）· 可读对账（内部整理，保留更多）。" },
  { title: "外发模式", copy: "一键收紧：日期、银行支行等低敏信息在内部版保留、外发版自动遮蔽——一个开关切换两套口径。" },
  { title: "可逆还原", copy: "假名替换的类别写入加密映射，脱敏件 + 映射 + 口令三要素逐字还原；星号遮盖不可还原，导出前明确提示。" },
  { title: "词库定制", copy: "公司白名单、行业词库界面化管理，误报自己动手修。" },
];

const scenarios = [
  { label: "投标标书", copy: "报价、工期、保证金、项目代号、人员资质——标书泄漏点逐类覆盖。" },
  { label: "合同与卷宗", copy: "案号、当事人、证照编号、不动产证号、微信/QQ 记录——诉讼与合同文件同样适用。" },
  { label: "审计底稿", copy: "财务三表、流水对手方、贷款卡、发票号——金额遮蔽保留量纲，账期可按档位保留。" },
  { label: "通用商务文档", copy: "邮箱、电话、地址、内部代号——日常商务文件快速清理。" },
];

const faqs = [
  ["试用版有什么限制？", "注册邮箱账号后获得 3 天试用激活码，首次激活时开始计算有效期；试用期内核心功能完整可用。"],
  ["我的标书会被上传吗？", "不会。识别与遮蔽全程本机；反馈上传默认关闭，开启也由你逐条授权。"],
  ["星号遮盖和假名替换怎么选？", "要还原选假名；确定不回改选星号。复核页按类别单独切换。"],
  ["支持 PDF / 扫描件吗？", "暂不支持，当前支持 .docx / .txt / .md / .markdown；图片、印章需人工处理。"],
  ["识别错了怎么办？", "复核页可取消误标、补充漏标，导出前还会自动进行残差扫描。"],
];

export const metadata: Metadata = {
  title: "遂新脱敏 · 本地标书脱敏工具｜30 类敏感信息识别",
  description:
    "遂新脱敏是运行在本机的标书脱敏工具：30 类敏感信息识别、4 种脱敏策略、三档遮蔽强度，文档不上传。支持 .docx / .txt / .md，识别结果人工复核后导出。",
  alternates: { canonical: "/" },
};

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "Organization",
      "@id": "https://sxwork.top/#organization",
      name: "遂新脱敏",
      url: "https://sxwork.top",
      logo: "https://sxwork.top/icon-512.png",
      email: "15340997323@189.cn",
    },
    {
      "@type": "WebSite",
      "@id": "https://sxwork.top/#website",
      url: "https://sxwork.top",
      name: "遂新脱敏",
      inLanguage: "zh-CN",
      publisher: { "@id": "https://sxwork.top/#organization" },
    },
    {
      "@type": "SoftwareApplication",
      name: "遂新脱敏",
      applicationCategory: "BusinessApplication",
      operatingSystem: "macOS, Windows",
      description:
        "本地标书脱敏工作台，支持 30 类敏感信息识别、4 种脱敏策略与三档遮蔽强度，文档全程不上传。",
      url: "https://sxwork.top/download",
      offers: {
        "@type": "Offer",
        price: "199.00",
        priceCurrency: "CNY",
        availability: "https://schema.org/InStock",
        url: "https://sxwork.top/buy",
      },
    },
    {
      "@type": "FAQPage",
      mainEntity: [
        {
          "@type": "Question",
          name: "试用版有什么限制？",
          acceptedAnswer: { "@type": "Answer", text: "注册邮箱账号后获得 3 天试用激活码，首次激活时开始计算有效期；试用期内核心功能完整可用。" },
        },
        {
          "@type": "Question",
          name: "我的标书会被上传吗？",
          acceptedAnswer: { "@type": "Answer", text: "不会。识别与遮蔽全程在本机完成；反馈上传默认关闭，开启也需要逐条授权。" },
        },
        {
          "@type": "Question",
          name: "支持 PDF / 扫描件吗？",
          acceptedAnswer: { "@type": "Answer", text: "暂不支持。当前支持 .docx / .txt / .md / .markdown；PDF、扫描件、图片、印章与手写签名需要人工处理。" },
        },
      ],
    },
  ],
};

export default function Home() {
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData) }}
      />
      <section className="hero-v2" id="top">
        <HeroBanner />
        <div className="container hero-grid-v2">
          <div className="hero-copy-v2">
            <span className="hero-eyebrow">本地脱敏工作台</span>
            <h1>文档发出去之前，<br />先把敏感信息收干净</h1>
            <p>30 类敏感信息识别，星号遮盖或假名替换。三档遮蔽强度：对内对账留字符，对外提交一键收紧。全程本机运行，文档不上传。</p>
            <div className="hero-actions">
              <DownloadButton className="btn btn-accent" href="/download" label="下载客户端" />
              <Link className="link-strong" href="/#features">看看三档强度</Link>
            </div>
          </div>
        </div>
      </section>

      <section className="metric-zone"><div className="container metric-card-v2"><div className="metric-grid-v2"><div><b>30</b><span>敏感信息</span></div><div><b>4</b><span>脱敏策略</span></div><div><b>3</b><span>遮蔽强度</span></div><div><b>100</b><span>本机处理</span></div><div><b>0</b><span>默认上传</span></div></div></div></section>

      <section className="section-v2" id="features">
        <div className="container">
          <div className="section-head-v2"><span>核心能力</span><h2>从识别到导出，<em>一次闭环</em></h2></div>
          <div className="capability-matrix">
            <article className="matrix-main">
              <header><h3>识别 · 策略 · 复核 · 留痕</h3></header>
              <div className="matrix-subcards">
                {capabilityCards.map((card) => (
                  <article key={card.title}>
                    <div className="matrix-item-head">
                      <img src={card.icon} alt="" width={40} height={46} />
                      <h4>{card.title}</h4>
                    </div>
                    <p>{card.copy}</p>
                  </article>
                ))}
              </div>
            </article>
            <div className="matrix-side">
              <div className="matrix-side-inner">
                {sideCards.map((card) => (
                  <article key={card.title}><h4>{card.title}</h4><p>{card.copy}</p></article>
                ))}
              </div>
            </div>
          </div>
          <div className="matrix-link"><Link href="/docs">查看完整使用文档 ↗</Link></div>
        </div>
      </section>

      <section className="section-v2 dual-mode" id="modes">
        <div className="container">
          <div className="section-head-v2"><span>还原策略</span><h2>两种遮蔽，<em>两种找回方式</em></h2></div>
          <div className="mode-grid">
            <article className="mode-card"><header>星号遮盖（默认）</header><div><p>法定代表人：钱**</p><p>身份证：320506********18</p></div><footer>不可还原——适合确定不再回改的文件</footer></article>
            <article className="mode-card reversible"><header>假名替换（可选）</header><div><p>本项目由【公司A】承建，负责人为【张某某】</p></div><footer>脱敏件 + 映射 + 口令 = 逐字还原原件</footer></article>
          </div>
        </div>
      </section>

      <section className="section-v2 privacy-v2" id="privacy">
        <div className="container">
          <div className="section-head-v2"><span>隐私边界</span><h2>你的文档，一个字节都不会主动<em>离开</em><br />这台电脑</h2></div>
          <div className="privacy-panel">
            <div className="privacy-art"><img src="/privacy-shield.png" alt="" width={340} height={380} /></div>
            <ul className="privacy-points">
              <li>识别、遮蔽、还原全部在本机完成，软件可全程断网使用。</li>
              <li>反馈上传默认关闭；开启也只传片段，永不传完整文档、映射和口令。</li>
              <li>联网行为只有四种：每 7 天授权心跳（仅机器码 + 版本号）、启动时获取产品公告（仅版本号）、手动检查更新、逐条授权后的识别反馈片段。</li>
              <li>想验证？断网跑一遍 + 官网开源说明对照。以上承诺写入隐私政策，欢迎逐条核对。</li>
            </ul>
          </div>
        </div>
      </section>

      <section className="section-v2" id="scenario">
        <div className="container">
          <div className="section-head-v2"><span>适用场景</span><h2>四类高敏文档，同一套本地流程</h2></div>
          <ScenarioTabs />
        </div>
      </section>

      <section className="section-v2 price-section-v2" id="pricing">
        <div className="container">
          <div className="section-head-v2"><span>价格</span><h2>按<em>订阅时长</em>选择，到期可续费</h2></div>
          <PricingCards />
        </div>
      </section>

      <section className="section-v2" id="faq">
        <div className="container">
          <div className="section-head-v2"><span>常见问题</span><h2>下载前最常被问到的 5 件事</h2></div>
          <div className="faq-grid">{faqs.map(([question, answer]) => (<details key={question}><summary>{question}</summary><p>{answer}</p></details>))}</div>
        </div>
      </section>

      <section className="final-cta-v2">
        <div className="container"><h2>先把下一份标书，交给自己人审一遍</h2><div className="cta-group"><DownloadButton className="btn btn-accent" href="/download" label="免费下载" /><Link className="btn btn-outline-blue" href="/docs/support#support">联系我们</Link></div></div>
      </section>
    </>
  );
}
