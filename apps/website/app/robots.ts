import type { MetadataRoute } from "next";

export const dynamic = "force-static";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/account", "/checkout", "/activate", "/help", "/admin", "/api/"],
    },
    sitemap: "https://sxwork.top/sitemap.xml",
  };
}
