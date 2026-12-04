"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AuthModal } from "@/components/auth-modal";
import { clearSessionToken, fetchCurrentUser, hasSessionToken, logout, type CurrentUser } from "@/lib/api";

export function SiteHeader() {
  const pathname = usePathname();
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [authOpen, setAuthOpen] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const loadUser = async () => {
    if (!hasSessionToken()) {
      setUser(null);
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

  useEffect(() => {
    void loadUser();
  }, [pathname]);

  useEffect(() => {
    if (!menuOpen) return;
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, [menuOpen]);

  const handleLogout = async () => {
    setMenuOpen(false);
    try {
      await logout();
    } catch {
      clearSessionToken();
    } finally {
      clearSessionToken();
      setUser(null);
    }
  };

  return (
    <>
      <header className="site-header">
      <div className="container nav-wrap">
        <Link className="brand" href="/">
          <img src="/logo.png" alt="" />
          <span><b>遂新脱敏</b></span>
        </Link>
        <nav className="main-nav" aria-label="站点导航">
          <Link href="/#features">功能</Link>
          <Link href="/#features">档位</Link>
          <Link href="/#scenario">场景</Link>
          <Link href="/#pricing">价格</Link>
          <Link href="/download">下载</Link>
          <Link href="/help">帮助</Link>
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
                <span className="user-avatar">{user.email.slice(0, 1).toUpperCase()}</span>
                <span className="user-name">{user.email}</span>
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 9 6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
              </button>
              {menuOpen && (
                <div className="user-dropdown" role="menu">
                  <div className="user-dropdown-header">
                    <strong>当前登录</strong>
                    <span>{user.email}</span>
                  </div>
                  <Link href="/account" role="menuitem">个人中心</Link>
                  <button type="button" role="menuitem" onClick={handleLogout}>退出登录</button>
                </div>
              )}
            </div>
          ) : (
            <>
                <button className="nav-text-link" type="button" onClick={() => { setAuthMode("login"); setAuthOpen(true); }}>登录</button>
                <button className="nav-text-link" type="button" onClick={() => { setAuthMode("register"); setAuthOpen(true); }}>注册</button>
                <Link className="nav-text-link" href="/download">下载客户端</Link>
            </>
          )}
        </div>
      </div>
      </header>
      <AuthModal open={authOpen} mode={authMode} onClose={() => setAuthOpen(false)} onSuccess={(email) => setUser({ email })} />
    </>
  );
}
