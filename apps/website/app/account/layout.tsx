import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "登录 / 订单查询",
  description: "使用邮箱验证码登录，或用订单号 + 下单邮箱查询游客订单，办理换机申请、退款与开票。",
  robots: { index: false, follow: true },
};

export default function AccountLayout({ children }: { children: React.ReactNode }) {
  return children;
}
