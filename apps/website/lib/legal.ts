export const legalPages = [
  {
    href: "/terms",
    label: "用户协议",
    sections: [
      { id: "terms-scope", label: "1. 协议范围" },
      { id: "terms-service", label: "2. 服务性质" },
      { id: "terms-account", label: "3. 账号、试用与授权" },
      { id: "terms-orders", label: "4. 购买、支付与发票" },
      { id: "terms-review", label: "5. 强制复核与数据责任" },
      { id: "terms-usage", label: "6. 禁止用途" },
      { id: "terms-updates", label: "7. 更新、支持与版本回滚" },
      { id: "terms-disclaimer", label: "8. Beta 与免责声明" },
      { id: "terms-ip", label: "9. 知识产权" },
      { id: "terms-contact", label: "10. 协议变更与联系" },
    ],
  },
  {
    href: "/privacy",
    label: "隐私政策",
    sections: [
      { id: "privacy-data", label: "1. 我们处理的数据" },
      { id: "privacy-purpose", label: "2. 法律依据与处理目的" },
      { id: "privacy-third-parties", label: "3. 第三方服务" },
      { id: "privacy-commitments", label: "4. 我们不会做的事" },
      { id: "privacy-retention", label: "5. 存储与保留" },
      { id: "privacy-security", label: "6. 安全措施" },
      { id: "privacy-rights", label: "7. 你的权利" },
      { id: "privacy-storage", label: "8. Cookie 与本地存储" },
      { id: "privacy-minors", label: "9. 未成年人保护" },
      { id: "privacy-contact", label: "10. 政策变更与联系" },
    ],
  },
];

export const legalGroups = [{ label: "法律条款", items: legalPages }];
