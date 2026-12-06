import type { Metadata } from "next";
import { HelpTabs } from "@/components/help-tabs";

export const metadata: Metadata = {
  title: "帮助中心",
  description:
    "遂新脱敏帮助中心：三档遮蔽强度怎么选、外发模式与内部版的区别、30 类敏感信息类别对照表与自定义词写法。",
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
    <div className="page-plain">
      <section className="help-hero">
        <div className="container">
          <h1>用得明白，才敢往外发</h1>
          <p>
            这里回答三类最常见的问题：该选哪一档遮蔽强度、外发模式到底改了什么、以及每个类别到底对应什么内容。
          </p>
        </div>
      </section>

      <section className="section-v2 help-main">
        <HelpTabs />
        <div className="container">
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

          <article className="help-article" id="support">
            <h2>支持与版本回滚</h2>
            <p className="help-lead">
              使用问题、授权问题或版本异常，都可以通过邮件联系；为加快定位，请尽量提供下方的最小必要信息。
            </p>
            <div className="table-wrap">
              <table className="doc-table">
                <thead>
                  <tr>
                    <th>问题类型</th>
                    <th>联系邮箱</th>
                    <th>响应目标</th>
                  </tr>
                </thead>
                <tbody>
                  <tr><td>一般使用问题</td><td><a href="mailto:15340997323@189.cn">15340997323@189.cn</a></td><td>1 个工作日</td></tr>
                  <tr><td>激活 / 授权</td><td>邮件标题加 <code>[License]</code></td><td>1 个工作日</td></tr>
                  <tr><td>邮箱登录 / 订单</td><td>邮件标题加 <code>[Order]</code></td><td>1 个工作日</td></tr>
                  <tr><td>隐私请求</td><td>邮件标题加 <code>[Privacy]</code></td><td>5 个工作日</td></tr>
                  <tr><td>安全漏洞</td><td>邮件标题加 <code>[SECURITY]</code></td><td>24 小时内确认</td></tr>
                </tbody>
              </table>
            </div>
            <h3>提问时请提供</h3>
            <ul>
              <li>应用版本、操作系统版本、CPU 架构。</li>
              <li>文件格式，以及是否包含表格、页眉页脚、批注。</li>
              <li>操作步骤、提示截图或错误文本。</li>
              <li>如有识别问题，请补充领域标签、期望结果和当前结果；不要直接发送真实敏感片段。</li>
            </ul>
            <h3>更新与回滚</h3>
            <p>
              每个版本发布前会记录版本号、发布说明、SHA-256、包大小、已知问题和回滚目标。客户端只下载更新清单中声明的安装包。
            </p>
            <ul>
              <li>安装包无法启动、签名校验失败、导出损坏或授权误判时，会触发版本回滚。</li>
              <li>回滚会先暂停新版清单，再把版本、下载地址和校验值切回上一个通过验证的版本。</li>
              <li>修复后会重新执行发布检查和端到端验证，再重新开放更新。</li>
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
          </article>
        </div>
      </section>
    </div>
  );
}
