import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "确认订单",
  description: "确认遂新脱敏订单信息并完成支付。",
  robots: { index: false, follow: false },
};

export default function CheckoutLayout({ children }: { children: React.ReactNode }) {
  return children;
}
