import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "下载",
  description:
    "下载 BidRedact macOS 版（v1.0.11），查看安装包格式、版本历史与试用说明；Windows 版筹备中。",
};

const versions = [
  {
    tag: "v1.0.11",
    date: "2026-12",
    items: [
      "严格合规档下，类别设为「不需脱敏」也会强制星号遮盖，避免漏遮",
      "处理报告新增「遮蔽强度」字段，导出留痕可核对档位",
      "识别新增 30 类细分（保证金、注册资本、套号、证照编号等）",
    ],
  },
  {
    tag: "v1.0.10",
    date: "2026-11",
    items: [
      "新增星号遮盖三档：严格合规 / 平衡 / 可读对账",
      "新增残差扫描：替换后二次兜底，长句拆段不再漏遮",
      "新增 19 条 golden 回归用例，覆盖金融与法务常见票证号",
    ],
  },
  {
    tag: "v1.0.9",
    date: "2026-11",
    items: [
      "外发模式：日期、银行支行、公共地名等低敏类别一键收紧",
      "表格单元格残差补丁，表格内重复敏感值自动补遮",
    ],
  },
];

export default function DownloadPage() {
  return (
    <>
      <section className="page-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <span className="hero-eyebrow">v1.0.11 · 2026-12</span>
          <h1>下载 BidRedact</h1>
          <p>
            识别、遮蔽、还原全部在本机完成，安装后可直接断网使用。macOS 版已就绪；Windows 版安装包与分发链路筹备中。
          </p>
        </div>
      </section>

      <section className="section-v2">
        <div className="container platform-grid">
          <article className="platform-card ready">
            <span className="download-tag">macOS</span>
            <h2>BidRedact for macOS</h2>
            <p>支持 Apple Silicon 与 Intel；试用无期限、无需注册。</p>
            <dl className="platform-meta">
              <div><dt>版本</dt><dd>v1.0.11</dd></div>
              <div><dt>格式</dt><dd>.dmg 拖拽安装</dd></div>
              <div><dt>包体积</dt><dd>约 125 MB</dd></div>
              <div><dt>系统要求</dt><dd>macOS 12 及以上</dd></div>
            </dl>
            <div className="sha-line">
              <b>SHA-256</b>
              <code>发版脚本写入真实校验值（当前为签名公证前占位）</code>
            </div>
            <div className="hero-actions">
              <button className="btn btn-accent" type="button" disabled>
                安装包签名公证中
              </button>
              <Link className="link-strong" href="/support">联系获取内测包 →</Link>
            </div>
            <p className="help-lead">
              公开分发包需完成 Apple Developer ID 签名与公证后开放，避免用户下载后被系统拦截。
            </p>
          </article>

          <article className="platform-card pending">
            <span className="download-tag">Windows</span>
            <h2>BidRedact for Windows</h2>
            <p>安装包与分发链路筹备中，发布后在本页开放下载。</p>
            <ul className="check-list">
              <li>同一套本地识别与脱敏引擎</li>
              <li>支持 .docx / .txt / .md</li>
              <li>上线前会提前公告并给出校验值</li>
            </ul>
            <Link className="btn btn-outline-blue" href="/support">获取发布通知</Link>
          </article>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>试用与授权</span>
            <h2>先验证，再决定买不买</h2>
          </div>
          <div className="steps-3">
            <article className="step-card">
              <h3>试用无期限</h3>
              <p>无需注册账号即可安装使用，核心流程（上传、识别、复核、导出）完整可用。</p>
            </article>
            <article className="step-card">
              <h3>当前不限制导出次数</h3>
              <p>Beta 阶段不限制导出次数。正式版如调整试用口径，会提前在本页公告，不会静默变更。</p>
            </article>
            <article className="step-card">
              <h3>买断制授权</h3>
              <p>激活码绑定机器码，更新期内可持续升级；到期后软件仍可继续使用，只是不再获得新版本。</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>版本历史</span>
            <h2>最近三个版本做了什么</h2>
          </div>
          <div>
            {versions.map((version) => (
              <div className="version-item" key={version.tag}>
                <div>
                  <b>{version.tag}</b>
                  <p>{version.date}</p>
                </div>
                <ul>
                  {version.items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
          <p className="scenario-note">
            更早版本与回滚策略见 <Link href="/support">支持与版本回滚</Link>。
          </p>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>安装说明</span>
            <h2>三步完成安装</h2>
          </div>
          <div className="steps-3">
            <article className="step-card">
              <h3>打开 .dmg</h3>
              <p>双击下载的磁盘映像，把 BidRedact 图标拖进「应用程序」文件夹。</p>
            </article>
            <article className="step-card">
              <h3>首次启动</h3>
              <p>在「应用程序」中打开。若提示「无法验证开发者」，请确认包来自官方渠道后再放行。</p>
            </article>
            <article className="step-card">
              <h3>输入激活码</h3>
              <p>试用可直接使用；购买后在激活页输入激活码即可绑定本机。详见 <Link href="/activate">激活指引</Link>。</p>
            </article>
          </div>
        </div>
      </section>
    </>
  );
}
