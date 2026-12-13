import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "脱敏场景",
  description: "遂新脱敏的典型脱敏场景：投标材料去标识、暗标评审、业绩证明外发、合同与尽调材料共享、交给外部 AI 前预处理、归档与公开。",
};

const scenarios = [
  {
    id: "bid",
    title: "投标材料去标识",
    goal: "把含其他单位名称、联系人、报价的材料改成可对外流转的版本，同时保留文档结构与可读性。",
    advice: "公司、人名、电话、邮箱用假名替换；金额按用途选星号或涂色；导出前用对照预览确认没有遗漏。",
  },
  {
    id: "blind-review",
    title: "暗标 / 盲评材料",
    goal: "让评审只看内容，不看投标人身份，避免出现单位名称、logo 文案、人员姓名等识别线索。",
    advice: "使用严格合规档，公司与人名用星号或涂色；导出后人工翻看页眉页脚、图表标题等易漏位置。",
  },
  {
    id: "performance",
    title: "业绩证明与合同外发",
    goal: "向合作方或客户提供业绩清单、合同关键页，但不想暴露其他客户名称与金额。",
    advice: "客户名称、联系人与金额分别设置策略；需要后续核对时对客户名称使用假名替换并保留映射。",
  },
  {
    id: "due-diligence",
    title: "尽调底稿与案件材料",
    goal: "把底稿交给外部律师、顾问或评估机构时，隐去当事人与第三方身份信息。",
    advice: "身份证、银行卡、地址、案号建议涂色或删除；保留案号格式时可用星号部分保留。",
  },
  {
    id: "ai",
    title: "交给外部 AI 前预处理",
    goal: "想让 AI 帮忙总结或审查，但不希望真实主体信息离开本机。",
    advice: "统一使用假名替换，保证同一主体在同一份文档内假名一致；AI 返回结果后可用映射在本机还原。",
  },
  {
    id: "archive",
    title: "归档、公示与内部共享",
    goal: "同一份材料对不同对象使用不同口径：内部保留原文，对外公开使用脱敏版。",
    advice: "原文单独归档；对外版本按外发模式处理低敏类别，导出的映射文件与成品分开保管。",
  },
];

export default function ScenariosPage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">脱敏场景</span>
        <h1>按用途选择脱敏口径</h1>
        <p>同一份文档，交给评审、客户、顾问和 AI 时的脱敏要求并不相同。先确定「给谁看」，再决定每类内容用哪种策略。</p>
      </header>

      {scenarios.map((item) => (
        <section className="docs-section" id={item.id} key={item.id}>
          <h2>{item.title}</h2>
          <p><b>目标：</b>{item.goal}</p>
          <p><b>建议做法：</b>{item.advice}</p>
        </section>
      ))}

      <section className="docs-section" id="how-to-choose">
        <h2>不知道怎么选策略？</h2>
        <ul>
          <li>需要以后还原真名 → 选「假名替换」。</li>
          <li>只要格式对得上、不需要还原 → 选「星号遮盖」并调整遮蔽强度。</li>
          <li>完全不想让人看到长度和字符 → 选「涂色遮罩」或「严格删除」。</li>
          <li>拿不准时 → 先用默认的平衡档导出，再人工翻看一遍成品。</li>
        </ul>
        <div className="docs-note">
          <b>策略细节在另一页</b>
          <p>四种策略、三档强度与外发模式的完整说明见 <Link href="/docs/rules">策略与规则</Link>；类别与识别边界见 <Link href="/docs/reference">识别参考</Link>。</p>
        </div>
      </section>
    </>
  );
}
