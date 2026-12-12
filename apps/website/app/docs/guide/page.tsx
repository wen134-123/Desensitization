import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "操作指南",
  description: "遂新脱敏客户端操作指南：上传与识别、人工复核、对比预览、导出、导出历史、文档还原和检查更新。",
};

export default function GuidePage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">操作指南</span>
        <h1>脱敏、导出与还原操作指南</h1>
        <p>客户端将主流程分为「上传标书、复核识别结果、预览与导出」三步。以下按实际操作顺序展开。</p>
      </header>

      <section className="docs-section" id="upload">
        <h2>上传与开始识别</h2>
        <ol className="docs-step-list">
          <li><b>选择文件</b><p>把文件拖入上传区域，或点击区域选择文件。格式、大小和空文件等错误会直接显示在上传区域内。</p></li>
          <li><b>设置处理策略</b><p>可以按类别逐项设置，也可以用「一键设置」统一选择假名替换、星号遮盖、涂色遮罩或严格删除。</p></li>
          <li><b>补充敏感词</b><p>已知项目代号、内部名称或需要保留的词，可在「补充敏感词 / 白名单」中每行填写一条。</p></li>
          <li><b>开始识别</b><p>点击「开始识别」。识别过程在本机执行，不会把原始文档上传到官网。</p></li>
        </ol>
        <Link className="docs-inline-link" href="/docs/rules">查看策略和补充词写法 →</Link>
      </section>

      <section className="docs-section" id="review">
        <h2>复核识别结果</h2>
        <ul>
          <li><b>取消误标：</b>取消对应条目的勾选，该内容导出时保留原文。</li>
          <li><b>查找命中：</b>使用搜索框筛选结果；鼠标悬停在脱敏片段上可查看命中附近的完整上下文。</li>
          <li><b>处理漏标：</b>回到上传步骤补充敏感词或白名单，然后重新识别。</li>
          <li><b>调整类别策略：</b>同一文档中，不同类别可以使用不同的处理方式。</li>
        </ul>
        <div className="docs-note">
          <b>复核不是可跳过形式</b>
          <p>自动识别可能漏报或误报。请重点检查公司、人名、报价、证件号、项目编号，以及表格、页眉页脚和文本框中的内容。</p>
        </div>
      </section>

      <section className="docs-section" id="preview-export">
        <h2>对比预览与导出</h2>
        <ol className="docs-step-list">
          <li><b>查看左右对比</b><p>左侧为原文，右侧为当前策略下的脱敏结果；可勾选「只看有变化的段落」集中核对。</p></li>
          <li><b>设置映射口令</b><p>需要还原时，在导出弹窗中设置口令。只有加密映射文件会作为还原所需文件提供，避免明文映射被误外发。</p></li>
          <li><b>主动导出</b><p>点击「生成并导出」后才会生成文件。桌面端通过系统保存对话框选择位置，完成后会显示保存路径。</p></li>
        </ol>
        <p>导出结果是脱敏文档；需要还原时，还会用到加密映射文件。处理报告仅归档在本机任务目录，不作为外发材料展示。</p>
      </section>

      <section className="docs-section" id="restore">
        <h2>还原文档</h2>
        <p>在左侧切换到「还原文档」，依次提供脱敏后的文档、加密映射文件和导出时设置的口令，然后点击「开始还原」。</p>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>材料</th><th>用途</th></tr></thead>
            <tbody>
              <tr><td>脱敏后的文档</td><td>包含占位符或拟真替换内容</td></tr>
              <tr><td>加密映射文件</td><td>保存替换前后的对应关系</td></tr>
              <tr><td>映射口令</td><td>解密映射文件，口令不正确无法还原</td></tr>
            </tbody>
          </table>
        </div>
        <p>仅「假名替换」生成的内容可以还原。星号遮盖、涂色遮罩、严格删除和没有映射的内容均不可恢复。映射文件与口令应分开保管，不要随脱敏件一起对外发送。</p>
      </section>

      <section className="docs-section" id="history-update">
        <h2>导出历史与客户端更新</h2>
        <h3>导出历史</h3>
        <p>左侧「导出历史」可查看本机导出记录，支持单条或批量删除。删除历史会清理对应任务的本地工作目录；你已经另存到其他位置的导出文件不受影响。任务源文件会在 24 小时后自动清理。</p>
        <h3>检查更新</h3>
        <p>点击左侧「更新」手动检查。发现新版本时按钮会显示红色圆点；下载完成后客户端会校验安装包，再由你确认打开安装。更新检查只获取版本和安装包信息，不上传文档。</p>
      </section>

      <section className="docs-section" id="feedback">
        <h2>识别质量反馈</h2>
        <p>复核页可以保存识别反馈：保持勾选表示确认敏感信息，取消勾选表示误识别。反馈默认只保存到本机；云端上传需要你额外勾选并逐条确认。</p>
        <p>高风险业务领域只上传实体哈希与判定结果，不上传上下文或原文片段。反馈不是导出文档的必要步骤，不影响当前文件处理。</p>
      </section>
    </>
  );
}
