"use client";

import { useEffect, useRef, useState } from "react";

const tabs = [
  { id: "strength", label: "三档遮蔽强度" },
  { id: "external", label: "外发模式与内部版" },
  { id: "categories", label: "类别名对照表" },
  { id: "formats", label: "格式支持" },
  { id: "support", label: "支持与回滚" },
  { id: "faq", label: "常见问题" },
];

function stickyOffset() {
  return Number.parseFloat(
    getComputedStyle(document.documentElement).getPropertyValue("--help-sticky-top"),
  ) || 64;
}

export function HelpTabs() {
  const [active, setActive] = useState(tabs[0].id);
  const [pinned, setPinned] = useState(false);
  const barRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const header = document.querySelector<HTMLElement>(".site-header");
    const syncOffset = () => {
      document.documentElement.style.setProperty("--help-sticky-top", `${header?.offsetHeight ?? 64}px`);
    };
    syncOffset();
    window.addEventListener("resize", syncOffset);
    return () => window.removeEventListener("resize", syncOffset);
  }, []);

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const bar = barRef.current;
      if (!bar) return;
      const offset = stickyOffset();
      setPinned(bar.getBoundingClientRect().top <= offset + 1);
      const edge = offset + bar.offsetHeight + 24;
      let current = tabs[0].id;
      for (const tab of tabs) {
        const section = document.getElementById(tab.id);
        if (section && section.getBoundingClientRect().top <= edge) current = tab.id;
      }
      setActive(current);
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  return (
    <div className={`help-tabbar${pinned ? " is-pinned" : ""}`} ref={barRef}>
      <div className="container">
        <nav className="help-nav" aria-label="帮助目录">
          {tabs.map((tab) => (
            <a
              key={tab.id}
              href={`#${tab.id}`}
              className={active === tab.id ? "active" : undefined}
              aria-current={active === tab.id ? "true" : undefined}
            >
              {tab.label}
            </a>
          ))}
        </nav>
      </div>
    </div>
  );
}
