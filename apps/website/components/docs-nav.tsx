"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { docGroups, docPages } from "@/lib/docs";

type SidebarPage = { href: string; label: string; sections?: { id: string; label: string }[] };
type SidebarGroup = { label: string; items: SidebarPage[] };
type SidebarProps = {
  pages?: SidebarPage[];
  groups?: SidebarGroup[];
  title?: string;
  currentLabel?: string;
  footerHref?: string;
  footerLabel?: string;
};

export function DocsSidebar({
  pages = docPages,
  groups = docGroups,
  title = "遂新脱敏 · 使用文档",
  currentLabel = "当前文档",
  footerHref = "/download",
  footerLabel = "下载客户端 ↗",
}: SidebarProps = {}) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [activeSection, setActiveSection] = useState({ path: "", id: "" });
  const current = pages.find((item) => item.href === pathname) ?? pages[0];
  const activeSectionId = activeSection.path === pathname ? activeSection.id : current.sections?.[0]?.id;

  useEffect(() => {
    if (!open) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [open]);

  useEffect(() => {
    const sections = current.sections ?? [];
    if (!sections.length) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const readingLine = window.innerWidth <= 980 ? 160 : 120;
      let nextId = sections[0].id;
      for (const section of sections) {
        const element = document.getElementById(section.id);
        if (element && element.getBoundingClientRect().top <= readingLine) nextId = section.id;
      }
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 8) {
        nextId = sections[sections.length - 1].id;
      }
      setActiveSection((previous) => (
        previous.path === pathname && previous.id === nextId ? previous : { path: pathname, id: nextId }
      ));
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(update);
    };
    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [current, pathname]);

  useEffect(() => {
    if (activeSection.path !== pathname || !activeSection.id) return;
    const sidebar = document.querySelector<HTMLElement>(".docs-sidebar");
    const activeItem = sidebar?.querySelector<HTMLElement>(`[data-section-id="${activeSection.id}"]`);
    if (!sidebar || !activeItem) return;
    const sidebarRect = sidebar.getBoundingClientRect();
    const itemRect = activeItem.getBoundingClientRect();
    if (itemRect.top < sidebarRect.top || itemRect.bottom > sidebarRect.bottom) {
      sidebar.scrollTop += itemRect.top - sidebarRect.top - sidebar.clientHeight / 2 + itemRect.height / 2;
    }
  }, [activeSection, pathname]);

  const navigation = (mobile = false) => (
    <nav className="docs-nav" aria-label={mobile ? "手机端文档目录" : "文档目录"}>
      {groups.map((group) => (
        <div className="docs-nav-group" key={group.label}>
          <span>{group.label}</span>
          {group.items.map((item) => {
            const active = pathname === item.href;
            return (
              <div className="docs-nav-item" key={item.href}>
                <Link
                  href={item.href}
                  className={active ? "active" : undefined}
                  aria-current={active ? "page" : undefined}
                  onClick={mobile ? () => setOpen(false) : undefined}
                >
                  {item.label}
                </Link>
                {active && item.sections?.length ? (
                  <div className="docs-nav-sections">
                    {item.sections.map((section) => (
                      <a
                        key={section.id}
                        href={`${item.href}#${section.id}`}
                        data-section-id={section.id}
                        className={activeSectionId === section.id ? "active" : undefined}
                        aria-current={activeSectionId === section.id ? "location" : undefined}
                        onClick={mobile ? () => setOpen(false) : undefined}
                      >
                        {section.label}
                      </a>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ))}
    </nav>
  );

  return (
    <>
      <button
        className="docs-mobile-trigger"
        type="button"
        aria-expanded={open}
        aria-controls="docs-mobile-dialog"
        onClick={() => setOpen(true)}
      >
        <span><small>{currentLabel}</small>{current.label}</span>
        <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 9 6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
      </button>
      <aside className="docs-sidebar">
        <div className="docs-sidebar-title">{title}</div>
        {navigation()}
        <Link className="docs-sidebar-download" href={footerHref}>{footerLabel}</Link>
      </aside>
      {open && (
        <div
          className="docs-mobile-modal"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setOpen(false);
          }}
        >
          <div className="docs-mobile-card" id="docs-mobile-dialog" role="dialog" aria-modal="true" aria-labelledby="docs-mobile-title">
            <div className="docs-mobile-head">
              <strong id="docs-mobile-title">文档目录</strong>
              <button type="button" aria-label="关闭文档目录" autoFocus onClick={() => setOpen(false)}>
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
              </button>
            </div>
            {navigation(true)}
          </div>
        </div>
      )}
    </>
  );
}

export function DocsPager({ pages = docPages }: { pages?: SidebarPage[] } = {}) {
  const pathname = usePathname();
  const index = pages.findIndex((item) => item.href === pathname);
  if (index < 0) return null;
  const previous = index > 0 ? pages[index - 1] : null;
  const next = index < pages.length - 1 ? pages[index + 1] : null;

  return (
    <nav className="docs-pager" aria-label="文档翻页">
      {previous ? (
        <Link className="docs-pager-link previous" href={previous.href}>
          <span>← 上一篇</span><b>{previous.label}</b>
        </Link>
      ) : <span className="docs-pager-spacer" />}
      {next ? (
        <Link className="docs-pager-link next" href={next.href}>
          <span>下一篇 →</span><b>{next.label}</b>
        </Link>
      ) : <span className="docs-pager-spacer" />}
    </nav>
  );
}
