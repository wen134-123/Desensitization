const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

export type ReleaseManifest = {
  version: string;
  download_key: string;
  notes?: string;
  published_at?: string;
  size?: number;
  download_url?: string;
};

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
      download_url:
        data.download_url || `${API_BASE_URL}/download/${data.download_key}`,
    };
  } catch {
    return null;
  }
}
