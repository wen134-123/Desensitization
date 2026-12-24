const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

/** 单个平台的安装包信息 */
export type ReleasePackage = {
  version: string;
  download_key: string;
  notes?: string;
  published_at?: string;
  size?: number;
  sha256?: string;
  download_url?: string;
};

export type ReleaseManifest = ReleasePackage & {
  /** 分平台安装包：macos / windows；老清单没有该字段时退回顶层字段 */
  platforms?: Record<string, ReleasePackage>;
};

function withUrl(pkg: ReleasePackage): ReleasePackage {
  return {
    ...pkg,
    download_url: pkg.download_url || `${API_BASE_URL}/download/${pkg.download_key}`,
  };
}

export async function fetchReleaseManifest(): Promise<ReleaseManifest | null> {
  try {
    const response = await fetch(`${API_BASE_URL}/manifest.json`, { cache: "no-store" });
    if (!response.ok) return null;
    const data = (await response.json()) as Partial<ReleaseManifest>;
    if (!data.version || !data.download_key) return null;
    return {
      version: data.version,
      download_key: data.download_key,
      notes: data.notes,
      published_at: data.published_at,
      size: typeof data.size === "number" ? data.size : undefined,
      sha256: data.sha256,
      download_url: data.download_url || `${API_BASE_URL}/download/${data.download_key}`,
      platforms: data.platforms,
    };
  } catch {
    return null;
  }
}

/** 取某个平台的安装包；没有该平台包时返回 null，页面按「暂未开放」展示。 */
export function platformPackage(
  manifest: ReleaseManifest | null,
  platform: "macos" | "windows",
): ReleasePackage | null {
  if (!manifest) return null;
  if (manifest.platforms) {
    const entry = manifest.platforms[platform];
    return entry?.download_key && entry.version ? withUrl(entry) : null;
  }
  // 老清单只有顶层字段，按 macOS 兼容
  if (platform === "macos" && manifest.download_key) return withUrl(manifest);
  return null;
}
