import type { Metadata } from "next";
import { SiteHeader } from "@/components/site-header";
import { SiteFooter } from "@/components/site-footer";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://sxwork.top"),
  title: {
    default: "遂新脱敏 · 本地处理 · 三档遮蔽强度",
    template: "%s · 遂新脱敏",
  },
  description:
    "遂新脱敏是本地标书脱敏辅助工作台，支持 30 类敏感信息识别、4 种脱敏策略、三档遮蔽强度与外发模式。文档不上传，识别结果必须人工复核后导出。",
  keywords: [
    "标书脱敏",
    "文档脱敏",
    "Word 脱敏工具",
    "敏感信息识别",
    "本地脱敏",
    "投标文件脱敏",
    "合同脱敏",
    "数据脱敏软件",
  ],
  applicationName: "遂新脱敏",
  authors: [{ name: "遂新脱敏" }],
  openGraph: {
    type: "website",
    locale: "zh_CN",
    siteName: "遂新脱敏",
    url: "https://sxwork.top",
    title: "遂新脱敏 · 本地标书脱敏工作台",
    description: "30 类敏感信息识别，星号遮盖或假名替换，全程本机运行，文档不上传。",
  },
  twitter: {
    card: "summary",
    title: "遂新脱敏 · 本地标书脱敏工作台",
    description: "30 类敏感信息识别，全程本机运行，文档不上传。",
  },
  robots: {
    index: true,
    follow: true,
    googleBot: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
  },
  icons: {
    icon: [{ url: "/favicon.ico", sizes: "any" }, { url: "/icon-512.png", type: "image/png", sizes: "512x512" }],
    apple: "/apple-touch-icon.png",
  },
  verification: {
    other: {
      "baidu-site-verification": "codeva-mi8mjvXcOQ",
    },
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        {/* 字节跳动自动收录（ttzz） */}
        <script
          id="ttzz"
          src="https://lf1-cdn-tos.bytegoofy.com/goofy/ttzz/push.js?e2fd28a44a5f031fca89f7781841ac79d201b2139226608a58739987dd6e6bfe3871f0d6a9220c04b06cd03d5ba8e733fe66d20303562cd119c1d6f449af6378"
        />
        <a className="skip-link" href="#main">跳到主要内容</a>
        <SiteHeader />
        <main id="main">{children}</main>
        <SiteFooter />
      </body>
    </html>
  );
}
