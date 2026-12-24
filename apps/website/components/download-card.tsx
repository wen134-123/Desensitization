"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  fetchReleaseManifest,
  platformPackage,
  type ReleaseManifest,
  type ReleasePackage,
} from "@/lib/manifest";

// 兜底值仅在线上发版清单请求失败时展示，正常情况下页面跟随最新发版自动更新
const FALLBACK: ReleaseManifest = {
  version: "1.0.24",
  download_key: "BidRedact-1.0.24.dmg",
  download_url: "/download/BidRedact-1.0.24.dmg",
};

type Platform = "macos" | "windows";

const PLATFORM_META: Record<Platform, {
  name: string;
  title: string;
  intro: string;
  format: string;
  requirement: string;
  button: string;
  unsigned: string;
}> = {
  macos: {
    name: "macOS",
    title: "遂新脱敏 for macOS",
    intro: "支持 Apple Silicon 与 Intel 芯片；注册账号后自动开通 3 天试用。",
    format: ".dmg 拖拽安装",
    requirement: "macOS 12 及以上",
    button: "下载 macOS 安装包",
    unsigned:
      "安装包未做代码签名。首次打开若提示「无法验证开发者」，到「系统设置 → 隐私与安全性」点「仍要打开」即可；提示「已损坏」时，右键应用选「打开」或执行一次去隔离命令。",
  },
  windows: {
    name: "Windows",
    title: "遂新脱敏 for Windows",
    intro: "支持 Windows 10 / 11 64 位；注册账号后自动开通 3 天试用。",
    format: ".exe 安装程序",
    requirement: "Windows 10 64 位及以上",
    button: "下载 Windows 安装包",
    unsigned:
      "安装包未做代码签名。安装时若提示「Windows 已保护你的电脑」，点「更多信息 → 仍要运行」；提示「未知发布者」时选择「是」。安装完成后从开始菜单启动，若窗口空白请先安装 Microsoft Edge WebView2 运行时。",
  },
};

function monthLabel(published?: string): string {
  return published && /^\d{4}-\d{2}/.test(published) ? published.slice(0, 7) : "最新发布";
}

function sizeLabel(size?: number): string {
  return size && size > 0 ? `约 ${Math.round(size / 1024 / 1024)} MB` : "—";
}

function versionTuple(value: string): number[] {
  return value.split(".").map((part) => Number.parseInt(part, 10) || 0);
}

function useReleaseManifest(): ReleaseManifest | null {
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
  return manifest;
}

/** 只用于默认选中当前系统，用户可随时切换。 */
function useDetectedPlatform(): Platform | null {
  const [platform, setPlatform] = useState<Platform | null>(null);
  useEffect(() => {
    const ua = navigator.userAgent;
    if (/Windows/i.test(ua)) setPlatform("windows");
    else if (/Macintosh|Mac OS X/i.test(ua)) setPlatform("macos");
  }, []);
  return platform;
}

function isNewer(candidate: ReleasePackage, current: ReleasePackage): boolean {
  const left = versionTuple(candidate.version);
  const right = versionTuple(current.version);
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const diff = (left[index] ?? 0) - (right[index] ?? 0);
    if (diff !== 0) return diff > 0;
  }
  return false;
}

export function DownloadPanel() {
  const manifest = useReleaseManifest();
  const detected = useDetectedPlatform();
  const [selected, setSelected] = useState<Platform>("macos");

  useEffect(() => {
    if (detected) setSelected(detected);
  }, [detected]);

  const source = manifest ?? FALLBACK;
  const macos = platformPackage(source, "macos");
  const windows = platformPackage(source, "windows");
  const release = selected === "windows" ? windows : macos;
  const meta = PLATFORM_META[selected];

  return (
    <article className="platform-card ready download-panel">
      <div className="download-switch" role="tablist" aria-label="选择安装包平台">
        {(["macos", "windows"] as Platform[]).map((platform) => (
          <button
            key={platform}
            type="button"
            role="tab"
            aria-selected={selected === platform}
            className={`download-switch-btn${selected === platform ? " active" : ""}`}
            onClick={() => setSelected(platform)}
          >
            {PLATFORM_META[platform].name}
            {detected === platform ? <span className="download-switch-hint">当前系统</span> : null}
          </button>
        ))}
      </div>

      <h2>{meta.title}</h2>
      <p>{meta.intro}</p>

      <dl className="platform-meta">
        <div><dt>版本</dt><dd>{release ? `v${release.version}` : "—"}</dd></div>
        <div><dt>格式</dt><dd>{meta.format}</dd></div>
        <div><dt>包体积</dt><dd>{sizeLabel(release?.size)}</dd></div>
        <div><dt>系统要求</dt><dd>{meta.requirement}</dd></div>
      </dl>

      <div className="hero-actions">
        {release ? (
          <a className="btn btn-accent" href={release.download_url} download>
            {meta.button}
          </a>
        ) : (
          <>
            <span className="btn btn-outline-blue" aria-disabled="true">
              {meta.name} 版即将开放
            </span>
            <Link className="help-lead" href="/docs/support#support">获取发布通知</Link>
          </>
        )}
      </div>

      <p className="help-lead">{meta.unsigned}</p>
      {release ? <p className="help-lead">当前版本 v{release.version}，更新日期 {monthLabel(release.published_at)}。</p> : null}
    </article>
  );
}

export function ReleaseBadge() {
  const manifest = useReleaseManifest();
  const macos = platformPackage(manifest ?? FALLBACK, "macos");
  const windows = platformPackage(manifest ?? FALLBACK, "windows");
  const latest: ReleasePackage | null =
    macos && windows ? (isNewer(windows, macos) ? windows : macos) : macos ?? windows;

  return (
    <span className="hero-eyebrow">
      v{latest?.version ?? FALLBACK.version} · {monthLabel(latest?.published_at)}
    </span>
  );
}
