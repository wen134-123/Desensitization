import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "产品优势",
  description: "遂新脱敏的产品优势：100% 本机处理、可逆还原、逐条复核、按类别设置策略、三档遮蔽强度、原文与脱敏结果对照预览。",
};

const compare = [
  ["文档是否上传", "不上传，本机处理", "必须上传到对方服务器", "不上传"],
  ["断网能否使用", "可以完成全流程", "不能", "可以"],
  ["能否还原真名", "假名替换 + 加密映射 + 口令", "通常不提供", "取决于工具"],
  ["是否可逐条复核", "支持，按高/中置信分组", "多数不支持", "少见"],
  ["策略粒度", "按 30 类分别设置 4 种策略", "通常全局一个开关", "一般按规则"],
  ["导出前对照预览", "左右分栏对照", "多为直接返回结果", "少见"],
  ["费用方式", "按月/季/半年/年订阅", "多为按次或包年", "多为买断"],
];

export default function AdvantagesPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">产品优势</span>
        <h1>为什么用本地工具做脱敏</h1>
        <p>脱敏的难点不是把字替换掉，而是「不漏、可核对、需要时能还原」。下面这些能力都是围绕这三点设计的。</p>
      </header>

      <section className="docs-section" id="local">
        <h2>一、文档不出本机</h2>
        <p>客户端内置的本地服务只监听 127.0.0.1，导入、识别、预览、导出都在本机完成，不调用云端接口，也不会上传文件。你可以断网后完整走一遍流程来验证。</p>
        <ul>
          <li>任务文件保存在本机任务目录，24 小时后自动清理。</li>
          <li>识别的敏感词、映射文件与口令都由你自己保管。</li>
          <li>授权只校验订单与机器码，不涉及文档内容。</li>
        </ul>
      </section>

      <section className="docs-section" id="reversible">
        <h2>二、可逆还原，而不是一次性破坏</h2>
        <p>假名替换会生成加密映射。需要核对或回填真名时，用同一份映射和口令在还原页恢复，还原过程同样在本机完成。</p>
        <div className="docs-note">
          <b>可逆和不可逆要分开用</b>
          <p>星号遮盖、涂色遮罩、严格删除不生成可逆映射，适合对外提交；需要留后路的类别请单独设为假名替换。详见 <Link href="/docs/rules">策略与规则</Link>。</p>
        </div>
      </section>

      <section className="docs-section" id="review">
        <h2>三、先复核再导出</h2>
        <ul>
          <li>识别结果按类别、置信度分组，可按敏感词搜索定位。</li>
          <li>误标可逐条或整类取消；漏标可补充敏感词后重新识别。</li>
          <li>白名单用于固定不脱敏的词（如公开机构名），避免每次都手工取消。</li>
          <li>导出前提供左右对照预览，原文与脱敏结果并排可读。</li>
        </ul>
      </section>

      <section className="docs-section" id="granularity">
        <h2>四、策略足够细，才敢直接外发</h2>
        <ul>
          <li>30 类敏感信息，可分别选择假名替换、星号遮盖、涂色遮罩、严格删除或不脱敏。</li>
          <li>三档遮蔽强度控制「保留多少字符」，兼顾合规与对账。</li>
          <li>外发模式会自动切到严格合规档：星号遮盖改为整段遮蔽，并把设为「不需脱敏」的低敏类别统一按星号兜底，避免漏脱。</li>
          <li>双设备套餐适合笔记本 + 台式机同时使用。</li>
        </ul>
      </section>

      <section className="docs-section" id="compare">
        <h2>和常见方案对比</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>维度</th><th>遂新脱敏</th><th>在线脱敏网站</th><th>通用桌面工具</th></tr></thead>
            <tbody>{compare.map(([dim, ours, online, generic]) => <tr key={dim}><td>{dim}</td><td>{ours}</td><td>{online}</td><td>{generic}</td></tr>)}</tbody>
          </table>
        </div>
        <h3>客观说明</h3>
        <ul>
          <li>同类法律脱敏软件在格式覆盖上更广（部分支持 PDF、Excel、图片与 OCR），遂新脱敏当前聚焦 Word、TXT 与 Markdown。</li>
          <li>对方多为买断制，适合长期多平台使用；我们采用订阅制，适合按项目周期使用，费用更灵活。</li>
          <li>选择时建议用同一份真实格式文档试用对比识别效果与导出格式，再决定采购方式。</li>
        </ul>
      </section>

      <section className="docs-section" id="next">
        <h2>下一步</h2>
        <ul>
          <li>关心费用：看 <Link href="/docs/pricing">价格与性价比</Link>。</li>
          <li>关心安装：看 <Link href="/docs/install">安装与故障排查</Link>。</li>
          <li>直接开始：<Link href="/download">下载客户端</Link> 后用邮箱注册领取 3 天试用。</li>
        </ul>
      </section>
    </>
  );
}
