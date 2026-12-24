import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "快速开始",
  description: "遂新脱敏快速开始：下载安装、注册试用、激活客户端，并完成第一份文档的识别、复核与导出。",
};

export default function QuickstartPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">快速开始</span>
        <h1>从安装到第一份脱敏文档</h1>
        <p>先完成安装和激活，再按照客户端顶部的三个步骤操作。识别和文档处理都在你的电脑本机完成。</p>
      </header>

      <section className="docs-section" id="install">
        <h2>1. 下载并安装</h2>
        <ol className="docs-step-list">
          <li><b>下载安装包</b><p>前往 <Link href="/download">下载页</Link> 选择 macOS 或 Windows 安装包，版本号与包体积以页面显示为准。</p></li>
          <li><b>安装客户端</b><p>macOS：双击 <code>.dmg</code>，把遂新脱敏图标拖进「应用程序」。Windows：运行下载的 <code>.exe</code> 安装包，按向导完成安装。</p></li>
          <li><b>首次打开</b><p>macOS 若提示无法验证开发者，在「隐私与安全性」里允许打开；Windows 若提示「已保护你的电脑」，点「更多信息 → 仍要运行」。</p></li>
        </ol>
      </section>

      <section className="docs-section" id="activation">
        <h2>2. 注册、试用与激活</h2>
        <ol className="docs-step-list">
          <li><b>获取试用激活码</b><p>在官网注册邮箱账号后，系统会发放 3 天试用激活码。登录 <Link href="/account">个人中心</Link> 可以查看。</p></li>
          <li><b>在客户端输入激活码</b><p>点击客户端左侧下方的「激活」，粘贴激活码并确认。激活码不区分大小写，首尾空格会自动忽略。</p></li>
          <li><b>确认本机绑定</b><p>首次激活会把激活码绑定到当前设备。正式授权激活前请确认设备；已使用的激活码不支持自助退款。</p></li>
        </ol>
        <div className="docs-note">
          <b>试用期从首次激活开始</b>
          <p>注册后只是获得试用码，未激活不会提前消耗试用期。正式订阅到期后需要续费才能继续使用，没有额外宽限期。</p>
        </div>
      </section>

      <section className="docs-section" id="first-document">
        <h2>3. 完成第一份脱敏文档</h2>
        <div className="steps-3 docs-quick-steps">
          <article className="step-card"><h3>上传与识别</h3><p>拖入文档或点击选择文件，按需设置类别策略，然后点击「开始识别」。</p></article>
          <article className="step-card"><h3>人工复核</h3><p>逐项检查识别结果，取消误标条目；发现漏标时补充敏感词并重新识别。</p></article>
          <article className="step-card"><h3>预览与导出</h3><p>核对左右对比结果，确认无误后主动点击「导出脱敏文档」。</p></article>
        </div>
        <p>需要还原的类别请选择「假名替换」，并在导出时设置映射口令。星号遮盖、涂色遮罩和严格删除不能还原。</p>
        <Link className="docs-inline-link" href="/docs/guide">查看完整操作指南 →</Link>
      </section>

      <section className="docs-section">
        <h2>开始前请确认</h2>
        <ul>
          <li>当前导入格式为 <code>.docx</code>、<code>.txt</code>、<code>.md</code>、<code>.markdown</code>，PDF、Excel、扫描件和图片不能直接导入。</li>
          <li>图片、印章、手写签名等图像内容仍需人工检查，不要只依赖文本识别结果。</li>
          <li>正式外发前必须通读导出文件；识别工具用于辅助人工复核，不代替最终审查。</li>
        </ul>
      </section>
    </>
  );
}
