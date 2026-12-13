import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "适用领域",
  description: "遂新脱敏适用领域：招标代理、投标企业、律所法务、政府采购与事业单位、工程造价咨询、医药器械、金融担保等需要对外提交标书与证明材料的场景。",
};

const industries = [
  ["招标代理 / 采购代理", "招标文件、评标办法、专家名单、代理合同", "对外发布前隐藏项目方与内部人员信息，避免评委与项目信息提前泄露"],
  ["投标企业", "技术标、商务标、业绩证明、人员证书", "多家单位联合投标或分包时，先对非本方材料做去标识"],
  ["律所 / 企业法务", "起诉状、答辩状、法律意见、尽调底稿", "把案件材料交给外部顾问、AI 或对方前，先隐去当事人信息"],
  ["政府采购 / 事业单位", "采购需求、预算文件、验收材料", "内部流转与对外公开之间，需要不同的脱敏口径"],
  ["工程造价 / 咨询", "控制价、报价明细、成本分析", "保留格式与可核对字符，同时隐去具体金额与供应商"],
  ["医药 / 医疗器械", "注册申报、临床试验、供应商名录", "申报材料对外提交时隐去受试者与供应商身份"],
  ["金融 / 担保 / 保理", "授信材料、担保合同、客户清单", "客户身份与账户信息在跨部门流转前统一脱敏"],
  ["科研院所 / 高校", "项目申报书、评审材料、联合申报协议", "送审前隐去申报单位与参与人姓名"],
];

export default function IndustriesPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">适用领域</span>
        <h1>哪些行业会用到</h1>
        <p>只要需要把含真实单位、人名、金额、证件的文档交给外部，就会用到脱敏。下面这些是本产品最常被使用的领域。</p>
      </header>

      <section className="docs-section" id="industries">
        <h2>典型行业与材料</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>领域</th><th>常见材料</th><th>典型诉求</th></tr></thead>
            <tbody>
              {industries.map(([name, docs, need]) => (
                <tr key={name}><td>{name}</td><td>{docs}</td><td>{need}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="docs-section" id="who-not">
        <h2>不太适合的情况</h2>
        <ul>
          <li><b>需要处理 PDF、扫描件、图片</b>：当前版本只支持 .docx、.txt、.md。可先用办公软件把内容转成 Word 文本再处理。</li>
          <li><b>需要程序自动批量跑几百份</b>：当前以桌面逐份处理为主，批量能力请先联系支持确认。</li>
          <li><b>需要印章、手写签名、二维码遮罩</b>：这些属于图像处理，需要人工检查或使用图像工具。</li>
          <li><b>需要把文档上传到云端协作</b>：本产品定位是本地处理，不提供云端存储与多人协作。</li>
        </ul>
        <div className="docs-note">
          <b>不确定是否适用？</b>
          <p>可以先用 3 天免费试用导入一份真实格式的样例文档（建议先删除最关键内容），确认识别效果与导出格式满足要求后再购买。具体场景处理方式见 <Link href="/docs/scenarios">脱敏场景</Link>。</p>
        </div>
      </section>
    </>
  );
}
