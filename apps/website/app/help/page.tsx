import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "帮助中心",
  description:
    "BidRedact 帮助中心：三档遮蔽强度怎么选、外发模式与内部版的区别、30 类敏感信息类别对照表与自定义词写法。",
};

const strengthRows = [
  {
    tier: "strict",
    name: "严格合规档",
    scene: "对外提交、监管报送、投标外发",
    rule: "全部类别完全遮蔽，低敏类别（日期、银行支行、公共地名）也遮",
    sample: "法定代表人：钱** · 身份证：320506********18 · 日期：********",
  },
  {
    tier: "balanced",
    name: "平衡档（默认）",
    scene: "日常外发、客户往来",
    rule: "按类别保留少量可对账字符；低敏类别保留原文",
    sample: "身份证：320506********18 · 手机：138****5678 · 日期：2026年12月1日",
  },
  {
    tier: "readable",
    name: "可读对账档",
    scene: "内部整理、底稿核对",
    rule: "保留更多原文字符：证件/卡号保前 6 后 4，手机保前 3 后 2，信用代码保前 4",
    sample: "银行卡：622848********5678 · 手机：138****78",
  },
];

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

export default function HelpPage() {
  return (
    <>
      <section className="page-hero">
        <div className="gradient-orb orb-page" aria-hidden="true" />
        <div className="container">
          <span className="hero-eyebrow">帮助中心</span>
          <h1>用得明白，才敢往外发</h1>
          <p>
            这里回答三类最常见的问题：该选哪一档遮蔽强度、外发模式到底改了什么、以及每个类别到底对应什么内容。
          </p>
        </div>
      </section>

      <section className="section-v2">
        <div className="container">
          <nav className="help-nav" aria-label="帮助目录">
            <a href="#strength">三档遮蔽强度</a>
            <a href="#external">外发模式与内部版</a>
            <a href="#categories">类别名对照表</a>
            <a href="#formats">格式支持</a>
            <a href="#faq">常见问题</a>
          </nav>

          <article className="help-article" id="strength">
            <h2>三档遮蔽强度怎么选</h2>
            <p className="help-lead">
              遮蔽强度决定「保留多少原文字符」，不影响识别结果，也不影响映射内容；切换后需要重新导出才会生效。
            </p>
            <div className="table-wrap">
              <table className="doc-table">
                <thead>
                  <tr>
                    <th>档位</th>
                    <th>适用场景</th>
                    <th>保留规则</th>
                    <th>示例</th>
                  </tr>
                </thead>
                <tbody>
                  {strengthRows.map((row) => (
                    <tr key={row.tier}>
                      <td>
                        <span className={`tier-chip ${row.tier}`}>{row.name}</span>
                      </td>
                      <td>{row.scene}</td>
                      <td>{row.rule}</td>
                      <td><code>{row.sample}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h3>几点容易踩坑的地方</h3>
            <ul>
              <li>人名、公司名、邮箱、金额四类在三档下的遮蔽规则一致，差别主要集中在证件、卡号、手机与低敏类别。</li>
              <li>严格合规档下，即使某个类别被设为「不需脱敏」，也会强制改为星号遮盖，防止误配置导致漏遮。</li>
              <li>切换档位只改变导出文本，已生成的映射文件不变；还原时仍按原映射逐字恢复。</li>
              <li>可读对账档保留字符最多，不适合直接对外提交，建议只在内部核对时使用。</li>
            </ul>
          </article>

          <article className="help-article" id="external">
            <h2>外发模式与内部版的区别</h2>
            <p className="help-lead">
              同一个文档，内部对账需要日期和开户行，对外提交则最好一并遮掉。外发模式就是为这个场景准备的一键切换。
            </p>
            <h3>哪些属于低敏类别</h3>
            <ul>
              <li><code>DATE</code> 日期：签约日期、开标日期、账期。</li>
              <li><code>BANK_BRANCH</code> 银行分支机构：开户行支行、分行。</li>
              <li><code>PUBLIC_PLACE</code> 路口 / 公共地名：路段、路口。</li>
            </ul>
            <p>这三类默认在平衡档下保留原文，因为内部对账时需要核对日期与开户行，但单独看它们通常不足以定位到具体主体。</p>
            <h3>勾选外发模式后发生什么</h3>
            <ul>
              <li>导出时按严格合规档处理，上述低敏类别一并遮蔽。</li>
              <li>识别命中列表不变，复核时勾选排除的条目依然生效。</li>
              <li>映射文件的 policy 字段仍记录每类原始策略，便于还原时判断。</li>
            </ul>
            <h3>建议用法</h3>
            <p>
              内部流转用平衡档或可读对账档，保留必要对账信息；确认要发给外部单位时，勾选外发模式重新导出一次，两份文件分开存放。
            </p>
          </article>

          <article className="help-article" id="categories">
            <h2>词库类别名对照表</h2>
            <p className="help-lead">
              当前版本共 30 类敏感信息。自定义词库支持中文类别名或英文类别 key，写错类别会按默认类别处理。
            </p>
            <h3>自定义词怎么写</h3>
            <p>
              在「补充敏感词」中按 <code>类别|词</code> 每行一条；不写类别时默认按公司名处理；写 <code>白名单|词</code> 表示该词永不脱敏。
            </p>
            <ul>
              <li><code>项目代号|星河二期</code> —— 指定类别</li>
              <li><code>人名|林知夏</code> —— 中文类别名同样有效</li>
              <li><code>白名单|中关村</code> —— 加入白名单，命中也不替换</li>
            </ul>
            <div className="table-wrap">
              <table className="doc-table">
                <thead>
                  <tr>
                    <th>类别 key</th>
                    <th>中文名</th>
                    <th>典型内容</th>
                  </tr>
                </thead>
                <tbody>
                  {categories.map(([key, name, desc]) => (
                    <tr key={key}>
                      <td><code>{key}</code></td>
                      <td>{name}</td>
                      <td>{desc}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>

          <article className="help-article" id="formats">
            <h2>格式支持与限制</h2>
            <ul>
              <li>支持 <code>.docx</code>、<code>.txt</code>、<code>.md</code>；表格、页眉页脚中的文本在覆盖范围内。</li>
              <li>PDF、Excel、扫描件 OCR 暂未接入；图片、印章、手写签名需要人工处理。</li>
              <li>导出前会自动做一次残差扫描，已知敏感值若仍残留在正文中会被强制补遮。</li>
              <li>单文件建议不超过 50 MB，超大文档请拆分后处理。</li>
            </ul>
          </article>

          <article className="help-article" id="faq">
            <h2>常见问题</h2>
            <ul>
              <li>识别错了怎么办：在复核页取消勾选对应条目，或把词加入白名单后重新识别。</li>
              <li>漏识别怎么办：在「补充敏感词」里按 <code>类别|词</code> 补一条，重新识别即可。</li>
              <li>还原需要什么：脱敏件 + 加密映射文件 + 口令，三者缺一不可。</li>
              <li>星号遮盖能还原吗：不能。需要还原请对该类别选择假名替换。</li>
            </ul>
            <p>
              其他问题见 <Link href="/support">支持与版本回滚</Link>，或直接邮件联系支持渠道。
            </p>
          </article>
        </div>
      </section>
    </>
  );
}
