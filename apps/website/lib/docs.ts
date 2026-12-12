export type DocPage = {
  href: string;
  label: string;
  title: string;
  description: string;
};

export const docPages: DocPage[] = [
  {
    href: "/docs",
    label: "文档首页",
    title: "遂新脱敏使用文档",
    description: "从安装激活到脱敏、导出与还原，按实际使用任务查找说明。",
  },
  {
    href: "/docs/quickstart",
    label: "快速开始",
    title: "从安装到第一份脱敏文档",
    description: "下载客户端，完成试用或正式授权激活，再按三个步骤处理第一份文档。",
  },
  {
    href: "/docs/guide",
    label: "操作指南",
    title: "脱敏、导出与还原操作指南",
    description: "介绍上传、复核、预览、导出、历史记录、还原和客户端更新的具体操作。",
  },
  {
    href: "/docs/rules",
    label: "策略与规则",
    title: "脱敏策略与遮蔽规则",
    description: "理解四种处理策略、三档遮蔽强度、外发模式，以及补充敏感词与白名单。",
  },
  {
    href: "/docs/reference",
    label: "识别参考",
    title: "识别范围与文件边界",
    description: "查看 30 类敏感信息、支持格式、文件限制、本地保存与隐私边界。",
  },
  {
    href: "/docs/support",
    label: "授权与支持",
    title: "授权、订单与问题排查",
    description: "处理试用、订阅、换机、退款、激活异常和常见使用问题。",
  },
];

export const articlePages = docPages.slice(1);

export const docGroups = [
  { label: "文档中心", items: [docPages[0]] },
  { label: "学习与使用", items: docPages.slice(1, 4) },
  { label: "参考与支持", items: docPages.slice(4) },
];
