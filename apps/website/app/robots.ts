import type { MetadataRoute } from "next";

export const dynamic = "force-static";

const disallow = ["/account", "/checkout", "/activate", "/help", "/admin", "/api/"];

// 显式声明搜索引擎与 AI 检索爬虫，避免依赖通配规则带来的漏抓
const crawlers = [
  "Baiduspider",
  "bingbot",
  "Googlebot",
  "Sogou web spider",
  "360Spider",
  "Bytespider",
  "GPTBot",
  "OAI-SearchBot",
  "ChatGPT-User",
  "ClaudeBot",
  "Claude-SearchBot",
  "PerplexityBot",
];

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      { userAgent: "*", allow: "/", disallow },
      ...crawlers.map((userAgent) => ({ userAgent, allow: "/", disallow })),
    ],
    sitemap: "https://sxwork.top/sitemap.xml",
    host: "https://sxwork.top",
  };
}
