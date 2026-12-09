import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "下载",
  description:
    "下载遂新脱敏 macOS 版（v1.0.18），查看安装包格式与试用说明；Windows 版筹备中。",
};

export default function DownloadPage() {
  return (
    <div className="page-plain">
      <section className="page-hero download-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <span className="hero-eyebrow">v1.0.18 · 2026-12</span>
          <h1>下载遂新脱敏</h1>
          <p>
            识别、遮蔽、还原全部在本机完成，安装后可直接断网使用。macOS 版已就绪；Windows 版安装包与分发链路筹备中。
          </p>
        </div>
      </section>

      <section className="section-v2">
        <div className="container platform-grid">
          <article className="platform-card ready">
            <span className="download-tag">macOS</span>
            <h2>遂新脱敏 for macOS</h2>
            <p>支持 Apple Silicon 与 Intel；注册账号后自动开通 3 天试用。</p>
            <dl className="platform-meta">
              <div><dt>版本</dt><dd>v1.0.18</dd></div>
              <div><dt>格式</dt><dd>.dmg 拖拽安装</dd></div>
              <div><dt>包体积</dt><dd>约 132 MB</dd></div>
              <div><dt>系统要求</dt><dd>macOS 12 及以上</dd></div>
            </dl>
            <div className="hero-actions">
              <a className="btn btn-accent" href="/download/BidRedact-1.0.18.dmg" download>
                下载 macOS 安装包
              </a>
              <span className="help-lead">未签名版本，首次打开需在「系统设置 - 隐私与安全性」允许。</span>
            </div>
            <p className="help-lead">
              公开分发包需完成 Apple Developer ID 签名与公证后开放，避免用户下载后被系统拦截。
            </p>
          </article>

          <article className="platform-card pending">
            <span className="download-tag">Windows</span>
            <h2>遂新脱敏 for Windows</h2>
            <p>安装包与分发链路筹备中，发布后在本页开放下载。</p>
            <ul className="check-list">
              <li>同一套本地识别与脱敏引擎</li>
              <li>支持 .docx / .txt / .md</li>
              <li>上线前会提前公告并给出校验值</li>
            </ul>
            <Link className="btn btn-outline-blue" href="/help#support">获取发布通知</Link>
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
              <h3>注册即送 3 天试用</h3>
              <p>用邮箱注册后自动开通 3 天客户端试用，识别、复核、导出等核心流程完整可用。</p>
            </article>
            <article className="step-card">
              <h3>试用期内不限导出次数</h3>
              <p>3 天试用期内不限制导出次数；到期后购买授权即可继续使用全部功能。</p>
            </article>
            <article className="step-card">
              <h3>订阅制授权</h3>
              <p>激活码绑定机器码，订阅期内可持续升级；到期后客户端会提示续费，续费时长自动叠加到原到期时间。</p>
            </article>
          </div>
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
              <p>双击下载的磁盘映像，把遂新脱敏图标拖进「应用程序」文件夹。</p>
            </article>
            <article className="step-card">
              <h3>首次启动</h3>
              <p>在「应用程序」中打开。若提示「无法验证开发者」，请确认包来自官方渠道后再放行。</p>
            </article>
            <article className="step-card">
              <h3>输入激活码</h3>
              <p>注册后凭自动发放的试用激活码即可使用；购买后输入正式激活码绑定本机。详见 <Link href="/activate">激活指引</Link>。</p>
            </article>
          </div>
        </div>
      </section>
    </div>
  );
}
