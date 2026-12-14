import type { MetadataRoute } from "next";

export const dynamic = "force-static";

const routes = [
  "",
  "/download",
  "/buy",
  "/feedback",
  "/docs",
  "/docs/product",
  "/docs/industries",
  "/docs/scenarios",
  "/docs/advantages",
  "/docs/pricing",
  "/docs/quickstart",
  "/docs/guide",
  "/docs/rules",
  "/docs/reference",
  "/docs/faq",
  "/docs/orders",
  "/docs/install",
  "/docs/support",
  "/privacy",
  "/terms",
];

export default function sitemap(): MetadataRoute.Sitemap {
  return routes.map((route) => ({
    url: `https://sxwork.top${route || "/"}`,
    lastModified: "2026-12-12",
    changeFrequency: route === "" ? "weekly" : "monthly",
    priority: route === "" ? 1 : 0.8,
  }));
}
