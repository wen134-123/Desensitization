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
    description: "从了解产品到安装、脱敏、导出与还原，按实际使用任务查找说明。",
  },
  {
    href: "/docs/product",
    label: "产品简介",
    title: "产品简介",
    description: "产品是什么、解决什么问题、支持哪些格式，以及与在线脱敏方式的区别。",
  },
  {
    href: "/docs/industries",
    label: "适用领域",
    title: "适用领域",
    description: "招标代理、投标企业、律所法务、政府采购、造价咨询、金融与科研等典型行业。",
  },
  {
    href: "/docs/scenarios",
    label: "脱敏场景",
    title: "脱敏场景",
    description: "投标去标识、暗标评审、业绩外发、尽调材料、交给外部 AI 前预处理等场景的做法。",
  },
  {
    href: "/docs/advantages",
    label: "产品优势",
    title: "产品优势",
    description: "本机处理、可逆还原、逐条复核、按类别设置策略，以及与在线工具和通用工具的对比。",
  },
  {
    href: "/docs/pricing",
    label: "价格与性价比",
    title: "价格与性价比",
    description: "订阅计价方式、3 天试用，以及市面同类工具公开价格对比与选购建议。",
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
    href: "/docs/faq",
    label: "常见问题",
    title: "常见问题",
    description: "原帮助中心入口、安装激活、识别复核、导出还原、隐私与购买的高频问题。",
  },
  {
    href: "/docs/orders",
    label: "订单服务",
    title: "订单服务",
    description: "下单、支付、激活码发放、续费叠加、发票申请、退款条件与订单状态说明。",
  },
  {
    href: "/docs/install",
    label: "安装与故障排查",
    title: "安装与故障排查",
    description: "macOS 未签名提示、Windows SmartScreen 与 WebView2 依赖，以及激活与导出异常处理。",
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
  { label: "了解产品", items: docPages.slice(1, 6) },
  { label: "学习与使用", items: docPages.slice(6, 10) },
  { label: "服务与支持", items: docPages.slice(10) },
];
