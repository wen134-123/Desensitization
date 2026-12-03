"use client";

import { useState } from "react";

const scenarios = [
  {
    key: "bid",
    label: "投标标书",
    icon: "M7 5h10v14l-5-3-5 3z",
    copy: "报价、工期、保证金、项目代号、人员资质——标书泄漏点逐类覆盖。",
    items: ["报价与工期", "保证金", "项目代号", "人员资质"],
  },
  {
    key: "legal",
    label: "合同与卷宗",
    icon: "M8 4h8v16H8zM8 8h8M8 12h8M8 16h5",
    copy: "案号、当事人、证照编号、不动产证号、微信/QQ 记录——诉讼与合同文件同样适用。",
    items: ["案号", "当事人", "证照编号", "聊天记录"],
  },
  {
    key: "audit",
    label: "审计底稿",
    icon: "M6 4h12v16H6zM9 8h6M9 12h6M9 16h4",
    copy: "财务三表、流水对手方、贷款卡、发票号——金额遮蔽保留量纲，账期可按档位保留。",
    items: ["财务三表", "流水对手方", "贷款卡", "发票号"],
  },
  {
    key: "general",
    label: "通用商务",
    icon: "M5 7h14M5 12h14M5 17h8",
    copy: "邮箱、电话、地址、内部代号——日常商务文件快速清理。",
    items: ["邮箱", "电话", "地址", "内部代号"],
  },
];

export function ScenarioTabs() {
  const [activeKey, setActiveKey] = useState("bid");
  const active = scenarios.find((item) => item.key === activeKey) || scenarios[0];

  return (
    <div className="scenario-tabs">
      <div className="scenario-tab-row" role="tablist" aria-label="适用场景">
        {scenarios.map((item) => (
          <button
            key={item.key}
            type="button"
            role="tab"
            aria-selected={item.key === activeKey}
            className={`scenario-tab ${item.key === activeKey ? "active" : ""}`}
            onClick={() => setActiveKey(item.key)}
          >
            <i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d={item.icon} /></svg></i>
            <span>{item.label}</span>
          </button>
        ))}
      </div>
      <article className="scenario-panel" role="tabpanel">
        <div>
          <b>{active.label}</b>
          <p>{active.copy}</p>
        </div>
        <ul>{active.items.map((item) => <li key={item}>{item}</li>)}</ul>
      </article>
    </div>
  );
}
