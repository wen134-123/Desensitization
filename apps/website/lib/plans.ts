export type DeviceType = "single" | "dual";
export type DurationKey = "1m" | "3m" | "6m" | "12m";

// 测试价占位（单位：元），双设备单机价格更低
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
