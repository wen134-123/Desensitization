import type { Metadata } from "next";
import { SiteHeader } from "@/components/site-header";
import { SiteFooter } from "@/components/site-footer";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "BidRedact 标书脱敏 · 本地处理 · 三档遮蔽强度 · v1.0.11",
    template: "%s · BidRedact",
  },
  description:
    "BidRedact 是本地标书脱敏辅助工作台，支持 30 类敏感信息识别、4 种脱敏策略、三档遮蔽强度与外发模式。文档不上传，识别结果必须人工复核后导出。",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <a className="skip-link" href="#main">跳到主要内容</a>
        <SiteHeader />
        <main id="main">{children}</main>
        <SiteFooter />
      </body>
    </html>
  );
}
