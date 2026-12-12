import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "识别参考",
  description: "遂新脱敏 30 类敏感信息对照、导入导出格式、800MB 文件限制、本地任务清理与联网边界。",
};

const categories = [
  ["COMPANY", "公司 / 单位", "企业名、事务所、代理机构"],
  ["PERSON", "人名", "法定代表人、代理人、负责人"],
  ["PHONE", "电话", "手机、座机、联系方式"],
  ["IDCARD", "身份证", "身份证号、证件号"],
  ["BANK", "银行卡 / 账号", "银行账户、对公账号"],
  ["EMAIL", "邮箱", "个人与企业邮箱"],
  ["ADDRESS", "地址", "注册地址、办公地址、住所"],
  ["AMOUNT", "报价 / 金额", "投标报价、合同金额等通用金额"],
  ["CONTRACT", "合同额", "合同价款、结算金额"],
  ["RATIO_DERIVED", "报价派生比例", "下浮率、占控制价比例"],
  ["RATIO_COST", "构成占比", "成本构成、分项占比"],
  ["FINANCE_METRIC", "财务指标", "资产负债率、研发投入占比"],
  ["REG_CAPITAL", "注册资本", "注册资本金额"],
  ["AMOUNT_DEPOSIT", "保证金", "投标保证金、履约保证金"],
  ["MATERIAL_SPEC", "材料规格", "管径、材料牌号、型号"],
  ["GOV_UNIT", "机关单位", "支队、大队、委员会等机构名"],
  ["PUBLIC_PLACE", "路口 / 公共地名", "路段、路口等公共位置"],
  ["CODE", "项目代号", "招标编号、项目编号"],
  ["CREDITCODE", "信用代码", "统一社会信用代码"],
  ["IDENTITY", "护照 / 年龄", "护照号、年龄等身份信息"],
  ["CONTACT", "邮编 / 网址 / 社交", "邮编、网址、微信号、QQ"],
  ["ORGCODE", "机构编码", "组织机构代码、DUNS"],
  ["DOCNO", "文书 / 业务编号", "案号、发文字号、订单号、专利号"],
  ["PROJECTNAME", "项目名称", "工程名称、项目全称"],
  ["FINANCE", "证券 / 票据", "股票代码、票号、发票号、不动产证号"],
  ["CERT", "证照编号", "执业证号、贷款卡、审计文号"],
  ["VEHICLE", "车辆标识", "车牌号、VIN 车架号"],
  ["DATE", "日期", "签约日期、开标日期（低敏）"],
  ["BRAND", "产品 / 品牌", "设备品牌、产品型号名"],
  ["BANK_BRANCH", "银行分支机构", "开户行支行、分行名称（低敏）"],
];

export default function ReferencePage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">识别参考</span>
        <h1>识别范围与文件边界</h1>
        <p>这里列出当前客户端的实际能力范围。未列出的格式与图像能力，不应视为已经支持。</p>
      </header>

      <section className="docs-section" id="formats">
        <h2>文件格式与限制</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>格式</th><th>导入</th><th>脱敏导出</th><th>说明</th></tr></thead>
            <tbody>
              <tr><td><code>.docx</code></td><td>支持</td><td><code>.docx</code></td><td>覆盖正文、表格、页眉页脚与文本框</td></tr>
              <tr><td><code>.txt</code></td><td>支持</td><td><code>.txt</code></td><td>按纯文本处理</td></tr>
              <tr><td><code>.md / .markdown</code></td><td>支持</td><td>保持原扩展名</td><td>按文本结构处理</td></tr>
              <tr><td>PDF / Excel / 图片</td><td>暂不支持</td><td>—</td><td>扫描件 OCR 尚未接入</td></tr>
            </tbody>
          </table>
        </div>
        <ul>
          <li>单个上传文件最大 800 MB，超大文档建议拆分处理。</li>
          <li>图片、印章、人脸和手写签名需要人工检查，不在自动文本脱敏保证范围内。</li>
          <li>正式外发前必须人工通读导出文件，尤其检查图像、嵌入对象和特殊控件。</li>
        </ul>
      </section>

      <section className="docs-section" id="categories">
        <h2>30 类敏感信息对照</h2>
        <p>补充敏感词时，可以使用下表的中文类别名或英文类别 key。</p>
        <div className="table-wrap">
          <table className="doc-table category-table">
            <thead><tr><th>类别 key</th><th>中文名</th><th>典型内容</th></tr></thead>
            <tbody>{categories.map(([key, name, description]) => <tr key={key}><td><code>{key}</code></td><td>{name}</td><td>{description}</td></tr>)}</tbody>
          </table>
        </div>
      </section>

      <section className="docs-section" id="local-storage">
        <h2>本地文件与清理</h2>
        <ul>
          <li>上传、识别、预览、导出和还原本机完成，原始文档不经过官网服务器。</li>
          <li>本机任务目录保存处理所需文件，任务源文件在 24 小时后自动清理。</li>
          <li>处理报告属于敏感归档信息，仅保留在本机任务目录，不作为普通外发文件展示。</li>
          <li>删除导出历史会同步清理对应任务工作目录；请提前妥善保存仍需使用的导出件和加密映射。</li>
        </ul>
      </section>

      <section className="docs-section" id="privacy">
        <h2>联网与反馈边界</h2>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>行为</th><th>是否默认</th><th>数据边界</th></tr></thead>
            <tbody>
              <tr><td>激活与授权校验</td><td>按需联网</td><td>激活码、机器标识、版本与授权状态，不包含文档</td></tr>
              <tr><td>产品公告</td><td>启动时获取</td><td>版本信息，不包含文档</td></tr>
              <tr><td>检查更新</td><td>用户主动触发</td><td>获取更新清单并下载安装包，不包含文档</td></tr>
              <tr><td>识别质量反馈</td><td>默认不上传</td><td>仅上传用户明确确认的片段或哈希结果，不上传完整文档、映射和口令</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
