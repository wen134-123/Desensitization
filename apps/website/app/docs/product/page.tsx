import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "产品简介",
  description: "遂新脱敏是什么：本地离线运行的标书文档脱敏工具，支持 Word、TXT、Markdown，识别、复核、预览、导出与可逆还原全流程在本机完成。",
};

const flow = [
  ["1 上传", "导入 .docx / .txt / .md 文件，选择假名替换的样式与识别选项。", "文件只写入本机任务目录"],
  ["2 复核", "按类别查看命中结果，逐条取消误标，补充敏感词或白名单后重新识别。", "识别在本机完成"],
  ["3 预览导出", "左右对照预览脱敏前后效果，选择每类策略与遮蔽强度后导出成品与映射文件。", "导出文件保存在本机"],
];

export default function ProductPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">产品简介</span>
        <h1>遂新脱敏是什么</h1>
        <p>一款在你自己电脑上完成识别的标书文档脱敏工具。文档不上传、不联网识别，导出成品的同时生成可选的加密映射，需要时可逐字还原。</p>
        <div className="docs-header-actions">
          <Link className="btn btn-accent" href="/download">下载客户端</Link>
          <Link className="btn btn-outline-blue" href="/docs/quickstart">查看快速开始</Link>
        </div>
      </header>

      <section className="docs-section" id="what">
        <h2>一句话说明</h2>
        <p>遂新脱敏把「找出敏感信息 → 人工复核 → 替换脱敏 → 导出与还原」这条链路放在本机完成，适合标书、投标文件、合同与业绩材料在对外发送前的去标识处理。</p>
        <ul>
          <li>形态：macOS / Windows 桌面客户端，内置本地服务只监听 127.0.0.1。</li>
          <li>范围：当前支持 .docx、.txt、.md、.markdown，单个文件最大 800MB。</li>
          <li>边界：不处理 PDF、扫描件、图片、印章与手写签名，这些需要人工检查。</li>
          <li>还原：只有「假名替换」生成的内容可以依靠加密映射与口令还原；星号、涂色、删除不可还原。</li>
        </ul>
      </section>

      <section className="docs-section" id="flow">
        <h2>三步完成一份文档</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>步骤</th><th>你要做的事</th><th>数据去哪了</th></tr></thead>
            <tbody>{flow.map(([step, action, where]) => <tr key={step}><td>{step}</td><td>{action}</td><td>{where}</td></tr>)}</tbody>
          </table>
        </div>
      </section>

      <section className="docs-section" id="capability">
        <h2>核心能力</h2>
        <ul>
          <li><b>多类敏感信息识别</b>：公司、人名、电话、身份证、银行卡、邮箱、地址、金额、案号、信用代码等，按类别分组展示。</li>
          <li><b>人工复核</b>：高置信与中置信分开列出，可逐条取消、补录与按上下文核对。</li>
          <li><b>四种处理策略</b>：假名替换（可还原）、星号遮盖、涂色遮罩、严格删除，可按类别分别设置。</li>
          <li><b>三档遮蔽强度</b>：严格合规档整段遮蔽、平衡档保留少量对账字符、可读对账档保留更多，另有外发模式兜底低敏类别。</li>
          <li><b>对照预览</b>：左右分栏查看原文与脱敏结果，导出前即可确认效果。</li>
          <li><b>可逆还原</b>：导出的加密映射配合口令，可在还原页把成品恢复为原文。</li>
          <li><b>本地词性识别与补充词</b>：内置词库之外的人名、公司可自动补充，也可手动按「类别|词」添加敏感词或白名单。</li>
        </ul>
        <div className="docs-note">
          <b>和在线脱敏网站的区别</b>
          <p>在线工具需要先把文档上传到对方服务器，再由对方返回结果。遂新脱敏没有上传环节，识别与导出都在本机执行，断网也能完成全流程。</p>
        </div>
      </section>

      <section className="docs-section" id="next">
        <h2>接下来看什么</h2>
        <ul>
          <li>想知道是否适合自己的行业：看 <Link href="/docs/industries">适用领域</Link> 与 <Link href="/docs/scenarios">脱敏场景</Link>。</li>
          <li>想比较功能和价格：看 <Link href="/docs/advantages">产品优势</Link> 与 <Link href="/docs/pricing">价格与性价比</Link>。</li>
          <li>准备开始使用：直接进入 <Link href="/docs/quickstart">快速开始</Link>。</li>
        </ul>
      </section>
    </>
  );
}
