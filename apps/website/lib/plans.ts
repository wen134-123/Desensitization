export type DeviceType = "single" | "dual";
export type DurationKey = "1m" | "3m" | "6m" | "12m";

// 兜底价（单位：元），后台可改价时以接口返回为准
export const durations: { key: DurationKey; title: string; prices: Record<DeviceType, string> }[] = [
  { key: "1m", title: "1 个月", prices: { single: "0.01", dual: "0.02" } },
  { key: "3m", title: "3 个月", prices: { single: "0.03", dual: "0.05" } },
  { key: "6m", title: "半年", prices: { single: "0.05", dual: "0.09" } },
  { key: "12m", title: "1 年", prices: { single: "0.09", dual: "0.16" } },
];

export const deviceOptions: { key: DeviceType; label: string }[] = [
  { key: "single", label: "单设备" },
  { key: "dual", label: "双设备（更优惠）" },
];

export function planKey(device: DeviceType, duration: DurationKey): string {
  return `${device}_${duration}`;
}

export function parsePlanKey(value: string | null): { device: DeviceType; duration: DurationKey } | null {
  if (!value) return null;
  const match = /^(single|dual)_(1m|3m|6m|12m)$/.exec(value);
  if (!match) return null;
  return { device: match[1] as DeviceType, duration: match[2] as DurationKey };
}

export type SitePlan = {
  key: string;
  label: string;
  device: DeviceType;
  devices: number;
  days: number;
  original_cents: number;
  price_cents: number;
  sort_order?: number;
};

export type SiteBanner = {
  id: number;
  title: string;
  url: string;
  sort_order: number;
};

export type SiteConfig = {
  plans: SitePlan[];
  banners: SiteBanner[];
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

function resolveUrl(url: string): string {
  if (!url) return url;
  if (/^https?:\/\//i.test(url)) return url;
  return `${API_BASE_URL}${url}`;
}

export async function fetchSiteConfig(): Promise<SiteConfig | null> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/site/config`, { cache: "no-store" });
    if (!response.ok) return null;
    const data = (await response.json()) as Partial<SiteConfig>;
    return {
      plans: Array.isArray(data.plans) ? data.plans : [],
      banners: Array.isArray(data.banners)
        ? data.banners.map((banner) => ({ ...banner, url: resolveUrl(banner.url) }))
        : [],
    };
  } catch {
    return null;
  }
}

export type PlanPrice = {
  price: string;
  original: string | null;
  discount: string | null;
};

export function priceForPlan(
  config: SiteConfig | null,
  device: DeviceType,
  duration: DurationKey,
): PlanPrice {
  const key = planKey(device, duration);
  const configured = config?.plans.find((plan) => plan.key === key);
  if (configured) {
    const price = (configured.price_cents / 100).toFixed(2);
    const original = (configured.original_cents / 100).toFixed(2);
    const discount = ((configured.original_cents - configured.price_cents) / 100).toFixed(2);
    return {
      price,
      original: configured.original_cents > configured.price_cents ? original : null,
      discount: configured.original_cents > configured.price_cents ? discount : null,
    };
  }
  const fallback = durations.find((item) => item.key === duration);
  return { price: fallback ? fallback.prices[device] : "0.00", original: null, discount: null };
}
