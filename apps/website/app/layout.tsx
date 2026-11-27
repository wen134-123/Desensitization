import type { Metadata } from "next";
import { SiteHeader } from "@/components/site-header";
import { SiteFooter } from "@/components/site-footer";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "BidRedact 标书脱敏 · 本地处理 · 强制复核 · Beta",
    template: "%s · BidRedact",
  },
  description:
    "BidRedact 是本地标书脱敏辅助工作台 Beta。识别结果必须人工复核后导出，文档不上传；当前首发 Windows Beta，覆盖招投标财税等主要场景。",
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
