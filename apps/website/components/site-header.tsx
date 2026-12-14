"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AuthModal } from "@/components/auth-modal";
import {
  clearSessionToken,
  fetchCurrentUser,
  fetchNotifications,
  hasSessionToken,
  logout,
  type CurrentUser,
  type NotificationSummary,
} from "@/lib/api";

const navigation = [
  { href: "/#features", label: "核心能力" },
  { href: "/#scenario", label: "适用场景" },
  { href: "/buy", label: "购买" },
  { href: "/download", label: "下载" },
  { href: "/docs", label: "文档" },
];

export function SiteHeader() {
  const pathname = usePathname();
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [authOpen, setAuthOpen] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [menuOpen, setMenuOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationSummary | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const loadUser = async () => {
    if (!hasSessionToken()) {
      setUser(null);
      setNotifications(null);
      return;
    }
    try {
      const result = await fetchCurrentUser();
      setUser(result.user);
    } catch {
      clearSessionToken();
      setUser(null);
    }
  };

  const loadNotifications = async () => {
    if (!hasSessionToken()) {
      setNotifications(null);
      return;
    }
    try {
      setNotifications(await fetchNotifications());
    } catch {
      setNotifications(null);
    }
  };

  useEffect(() => {
    void loadUser();
    void loadNotifications();
  }, [pathname]);

  useEffect(() => {
    if (menuOpen) void loadNotifications();
  }, [menuOpen]);

  useEffect(() => {
    if (!menuOpen) return;
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, [menuOpen]);

  useEffect(() => {
    if (!navOpen) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNavOpen(false);
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [navOpen]);

  const handleLogout = async () => {
    setMenuOpen(false);
    try {
      await logout();
    } catch {
      clearSessionToken();
    } finally {
      clearSessionToken();
      setUser(null);
      setNotifications(null);
    }
  };

  const badgeText = (count: number) => (count > 99 ? "99+" : String(count));

  return (
    <>
      <header className="site-header">
      <div className="container nav-wrap">
        <Link className="brand" href="/">
          <img src="/logo.png" alt="" />
          <span><b>遂新脱敏</b></span>
        </Link>
        <nav className="main-nav" aria-label="站点导航">
          {navigation.map((item) => {
            const active = item.href === "/docs" && pathname.startsWith("/docs");
            return <Link key={item.href} href={item.href} className={active ? "active" : undefined} aria-current={active ? "page" : undefined}>{item.label}</Link>;
          })}
        </nav>
        <div className="auth-actions">
          {user ? (
            <div className="user-menu" ref={menuRef}>
              <button
                className="user-menu-trigger"
                type="button"
                aria-expanded={menuOpen}
                onClick={() => setMenuOpen((value) => !value)}
              >
                <span className="user-avatar-wrap">
                  <span className="user-avatar">{user.email.slice(0, 1).toUpperCase()}</span>
                  {notifications && notifications.total > 0 && (
                    <span className="notify-badge user-notify-badge" aria-label={`${notifications.total} 条未读通知`}>
                      {badgeText(notifications.total)}
                    </span>
                  )}
                </span>
                <span className="user-name">{user.email}</span>
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 9 6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
              </button>
              {menuOpen && (
                <div className="user-dropdown" role="menu">
                  <div className="user-dropdown-header">
                    <strong>当前登录</strong>
                    <span>{user.email}</span>
                  </div>
                  <Link href="/account" role="menuitem">
                    <span>个人中心</span>
                    {notifications && notifications.invoice_count > 0 && (
                      <span className="notify-badge">{badgeText(notifications.invoice_count)}</span>
                    )}
                  </Link>
                  <Link href="/feedback" role="menuitem">
                    <span>意见反馈</span>
                    {notifications && notifications.feedback_count > 0 && (
                      <span className="notify-badge">{badgeText(notifications.feedback_count)}</span>
                    )}
                  </Link>
                  <button type="button" role="menuitem" onClick={handleLogout}>退出登录</button>
                </div>
              )}
            </div>
          ) : (
            <>
                <Link className="nav-text-link" href="/account#guest-orders">订单查询</Link>
                <button className="nav-text-link" type="button" onClick={() => { setAuthMode("login"); setAuthOpen(true); }}>登录</button>
                <button className="nav-text-link" type="button" onClick={() => { setAuthMode("register"); setAuthOpen(true); }}>注册</button>
            </>
          )}
          <button
            className="mobile-nav-trigger"
            type="button"
            aria-label="打开功能导航"
            aria-expanded={navOpen}
            aria-controls="mobile-nav-dialog"
            onClick={() => setNavOpen(true)}
          >
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M4 7h16M4 12h16M4 17h16" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            </svg>
          </button>
        </div>
      </div>
      </header>
      {navOpen && (
        <div
          className="mobile-nav-modal"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setNavOpen(false);
          }}
        >
          <div className="mobile-nav-card" id="mobile-nav-dialog" role="dialog" aria-modal="true" aria-labelledby="mobile-nav-title">
            <div className="mobile-nav-head">
              <strong id="mobile-nav-title">功能导航</strong>
              <button type="button" aria-label="关闭功能导航" autoFocus onClick={() => setNavOpen(false)}>
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path d="m6 6 12 12M18 6 6 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                </svg>
              </button>
            </div>
            <nav className="mobile-nav-list" aria-label="折叠站点导航">
              {navigation.map((item) => (
                <Link key={item.href} href={item.href} onClick={() => setNavOpen(false)}>{item.label}</Link>
              ))}
              {!user && <Link href="/account#guest-orders" onClick={() => setNavOpen(false)}>订单查询</Link>}
            </nav>
          </div>
        </div>
      )}
      <button
        className="back-to-top"
        type="button"
        aria-label="返回顶部"
        title="返回顶部"
        onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
      >
        <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="m6 10 6-6 6 6M12 4v16" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      <AuthModal open={authOpen} mode={authMode} onClose={() => setAuthOpen(false)} onSuccess={(email) => { setUser({ email }); void loadNotifications(); }} />
    </>
  );
}
