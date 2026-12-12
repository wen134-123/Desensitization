"use client";

import { useEffect, useState } from "react";
import { fetchReleaseManifest, type ReleaseManifest } from "@/lib/manifest";

// 兜底值仅在线上发版清单请求失败时展示，正常情况下页面跟随最新发版自动更新
const FALLBACK: ReleaseManifest = {
  version: "1.0.24",
  download_key: "BidRedact-1.0.24.dmg",
  download_url: "/download/BidRedact-1.0.24.dmg",
};

function monthLabel(published?: string): string {
  return published && /^\d{4}-\d{2}/.test(published) ? published.slice(0, 7) : "最新发布";
}

function sizeLabel(size?: number): string {
  return size && size > 0 ? `约 ${Math.round(size / 1024 / 1024)} MB` : "—";
}

export function DownloadCard() {
  const [manifest, setManifest] = useState<ReleaseManifest | null>(null);

  useEffect(() => {
    let alive = true;
    fetchReleaseManifest().then((data) => {
      if (alive) setManifest(data);
    });
    return () => {
      alive = false;
    };
  }, []);

  const release = manifest ?? FALLBACK;

  return (
    <article className="platform-card ready">
      <span className="download-tag">macOS</span>
      <h2>遂新脱敏 for macOS</h2>
      <p>支持 Apple Silicon 与 Intel；注册账号后自动开通 3 天试用。</p>
      <dl className="platform-meta">
        <div><dt>版本</dt><dd>v{release.version}</dd></div>
        <div><dt>格式</dt><dd>.dmg 拖拽安装</dd></div>
        <div><dt>包体积</dt><dd>{sizeLabel(release.size)}</dd></div>
        <div><dt>系统要求</dt><dd>macOS 12 及以上</dd></div>
      </dl>
      <div className="hero-actions">
        <a className="btn btn-accent" href={release.download_url || `/download/${release.download_key}`} download>
          下载 macOS 安装包
        </a>
        <span className="help-lead">未签名版本，首次打开需在「系统设置 - 隐私与安全性」允许。</span>
      </div>
      <p className="help-lead">
        公开分发包需完成 Apple Developer ID 签名与公证后开放，避免用户下载后被系统拦截。
      </p>
    </article>
  );
}

export function ReleaseBadge() {
  const [manifest, setManifest] = useState<ReleaseManifest | null>(null);

  useEffect(() => {
    let alive = true;
    fetchReleaseManifest().then((data) => {
      if (alive) setManifest(data);
    });
    return () => {
      alive = false;
    };
  }, []);

  const release = manifest ?? FALLBACK;
  return <span className="hero-eyebrow">v{release.version} · {monthLabel(release.published_at)}</span>;
}
