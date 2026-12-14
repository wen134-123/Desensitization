import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "意见反馈",
  description: "提交使用问题、识别错误案例或功能建议，帮助遂新脱敏持续提升标书脱敏准确率。",
  alternates: { canonical: "/feedback" },
};

export default function FeedbackLayout({ children }: { children: React.ReactNode }) {
  return children;
}
