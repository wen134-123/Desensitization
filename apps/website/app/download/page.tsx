import Link from "next/link";
import type { Metadata } from "next";
import { DownloadCard, ReleaseBadge } from "@/components/download-card";

export const metadata: Metadata = {
  title: "下载",
  description:
    "下载遂新脱敏 macOS 最新版安装包，查看安装包格式与试用说明；Windows 版筹备中。",
};

export default function DownloadPage() {
  return (
    <div className="page-plain">
      <section className="page-hero download-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <ReleaseBadge />
          <h1>下载遂新脱敏</h1>
          <p>
            识别、遮蔽、还原全部在本机完成，安装后可直接断网使用。macOS 版已就绪；Windows 版安装包与分发链路筹备中。
          </p>
        </div>
      </section>

      <section className="section-v2">
        <div className="container platform-grid">
          <DownloadCard />

          <article className="platform-card pending">
            <span className="download-tag">Windows</span>
            <h2>遂新脱敏 for Windows</h2>
            <p>安装包与分发链路筹备中，发布后在本页开放下载。</p>
            <ul className="check-list">
              <li>同一套本地识别与脱敏引擎</li>
              <li>支持 .docx / .txt / .md</li>
              <li>上线前会提前公告并给出校验值</li>
            </ul>
            <Link className="btn btn-outline-blue" href="/docs/support#support">获取发布通知</Link>
          </article>
        </div>
      </section>

      <section className="section-v2" style={{ paddingTop: 0 }}>
        <div className="container">
          <div className="section-head-v2">
            <span>能力边界</span>
            <h2>能做什么，不能做什么</h2>
          </div>
          <div className="steps-3">
            <article className="step-card">
              <h3>支持的文件</h3>
              <p>Word 文档（.docx）以及纯文本 .txt / .md / .markdown，单个文件最大 800MB；脱敏导出为 .docx。</p>
            </article>
            <article className="step-card">
              <h3>暂不支持</h3>
              <p>PDF、Excel、扫描件、图片（含 OCR）、印章与手写签名。这类内容请在导出后人工检查，或提前转换为 .docx。</p>
            </article>
            <article className="step-card">
              <h3>识别边界</h3>
              <p>识别结果必须人工复核后再导出；表格、页眉页脚、批注等复杂版式请重点核对，避免漏改。</p>
            </article>
          </div>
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
              <p>用邮箱注册后获得 3 天试用激活码，首次激活时开始计算有效期，识别、复核、导出等核心流程完整可用。</p>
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
              <p>注册后凭自动发放的试用激活码即可使用；购买后输入正式激活码绑定本机。详见 <Link href="/docs/quickstart#activation">激活指引</Link>。</p>
            </article>
          </div>
        </div>
      </section>
    </div>
  );
}
