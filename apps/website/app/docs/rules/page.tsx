import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "策略与规则",
  description: "遂新脱敏四种处理策略、三档遮蔽强度、外发模式、自定义敏感词与白名单使用说明。",
};

const strategies = [
  ["假名替换 · 占位符", "替换为【公司A】【电话A】等稳定标记", "可以"],
  ["假名替换 · 拟真伪装", "替换为虚构但可读的内容，保持文档阅读感", "可以"],
  ["星号遮盖", "用星号遮蔽全部或部分字符，便于核对格式", "不可以"],
  ["涂色遮罩", "替换为涂实色块，不显示原始文字", "不可以"],
  ["严格删除", "直接删除敏感内容，不保留占位", "不可以"],
];

const strengths = [
  ["strict", "严格合规档", "只收紧遮蔽幅度，不改你选的策略：凡选星号遮盖的类别一律整段遮蔽，手机、身份证、银行卡、信用代码、邮箱、地址、公司名都不保留任何原文字符；设为「不需脱敏」的类别仍保留原文，需要兜底请勾选外发模式。", "对外提交、监管报送"],
  ["balanced", "平衡档（默认）", "证件、卡号、手机等保留部分字符用于对账；低敏类别默认保留原文。", "日常处理、一般外发前复核"],
  ["readable", "可读对账档", "在可读性和核对需求下保留更多字符；外发前仍应按用途重新评估。", "内部整理、底稿核对"],
];

export default function RulesPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">策略与规则</span>
        <h1>脱敏策略与遮蔽规则</h1>
        <p>先决定每类内容是否需要还原，再选择遮蔽强度。策略决定“怎么替换”，强度决定“保留多少字符”。</p>
      </header>

      <section className="docs-section" id="strategies">
        <h2>四种处理策略</h2>
        <p>假名替换提供占位符和拟真伪装两种具体方式，因此下表共有五行，但仍属于四类处理策略。</p>
        <div className="table-wrap">
          <table className="doc-table">
            <thead><tr><th>策略</th><th>处理方式</th><th>可还原</th></tr></thead>
            <tbody>{strategies.map(([name, description, reversible]) => <tr key={name}><td>{name}</td><td>{description}</td><td>{reversible}</td></tr>)}</tbody>
          </table>
        </div>
        <div className="docs-note">
          <b>不可还原策略请谨慎选择</b>
          <p>星号遮盖、涂色遮罩和严格删除不会生成可逆映射。需要后续还原时，请对相应类别选择假名替换，并设置映射口令。</p>
        </div>
      </section>

      <section className="docs-section" id="strength">
        <h2>三档遮蔽强度</h2>
        <p>切换强度不会改变识别命中数量，主要改变导出时保留的字符与低敏类别处理方式；修改后需要重新导出。</p>
        <div className="table-wrap">
          <table className="doc-table strength-table">
            <thead><tr><th>档位</th><th>规则说明</th><th>建议场景</th></tr></thead>
            <tbody>{strengths.map(([tier, name, rule, scene]) => <tr key={tier}><td><span className={`tier-chip ${tier}`}>{name}</span></td><td>{rule}</td><td>{scene}</td></tr>)}</tbody>
          </table>
        </div>
        <p>严格合规档只调整「保留多少字符」，不改「用什么策略」：选星号遮盖的类别改为整段遮蔽，不再保留身份证前 6 后 4、手机前 3 后 4 这类前后缀；假名替换（占位符 / 拟真）、涂色遮罩、严格删除照你的选择执行，设为「不需脱敏」的类别也保持原文。需要连低敏类别一起兜底时，勾选「外发模式」。</p>
      </section>

      <section className="docs-section" id="external">
        <h2>外发模式</h2>
        <p>内部对账可能需要保留日期、开户支行或公共地名；勾选「外发模式」后，这些低敏类别在导出时也会遮蔽。</p>
        <ul>
          <li>勾选后遮蔽强度锁定为严格合规档（星号遮盖一律整段遮蔽），设为「不需脱敏」的类别在导出时按星号遮盖兜底。</li>
          <li>涉及低敏类别：<code>DATE</code> 日期、<code>BANK_BRANCH</code> 银行分支机构、<code>PUBLIC_PLACE</code> 路口 / 公共地名。</li>
          <li>识别命中列表和人工取消勾选结果保持有效，修改后重新导出即可。</li>
          <li>内部版与外发版建议分开命名、分开存放，避免误发。</li>
        </ul>
      </section>

      <section className="docs-section" id="custom-words">
        <h2>补充敏感词与白名单</h2>
        <p>在「补充敏感词 / 白名单」中每行填写一条，格式为 <code>类别|词</code>。不写类别时默认按公司名处理；「白名单」表示该词不参与脱敏。</p>
        <div className="docs-code-examples">
          <code>项目代号|星河二期</code>
          <code>人名|林知夏</code>
          <code>白名单|中关村</code>
        </div>
        <ul>
          <li>类别可以填写中文名或英文类别 key，完整对照见 <Link href="/docs/reference#categories">识别参考</Link>。</li>
          <li>补充词用于处理已知的内部代号、简称和漏标；白名单用于排除明确的误标。</li>
          <li>不要把整段原文或真实敏感材料提交到官网问题反馈中。</li>
        </ul>
      </section>
    </>
  );
}
