"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthModal } from "@/components/auth-modal";
import { fetchCurrentUser, hasSessionToken } from "@/lib/api";

export function SiteHeader() {
  const [authOpen, setAuthOpen] = useState(false);
  const [loggedIn, setLoggedIn] = useState(false);
  const pathname = usePathname();

  useEffect(() => {
    if (!hasSessionToken()) return;
    fetchCurrentUser()
      .then(() => setLoggedIn(true))
      .catch(() => setLoggedIn(false));
  }, []);

  const isHome = pathname === "/";

  return (
    <header className="site-header">
      <div className="container nav-wrap">
        <Link className="brand" href="/">
          <img src="/logo.png" alt="" />
          <span><b>BidRedact</b>标书脱敏</span>
        </Link>
        <nav className="main-nav" aria-label="站点导航">
          {isHome ? (
            <>
              <Link href="/#features">功能</Link>
              <Link href="/#scope">上线范围</Link>
              <Link href="/#pricing">价格</Link>
              <Link href="/#download">下载</Link>
              <Link href="/#faq">帮助</Link>
            </>
          ) : (
            <>
              <Link href="/">首页</Link>
              <Link href="/support">支持</Link>
              <Link href="/terms">用户协议</Link>
              <Link href="/privacy">隐私政策</Link>
            </>
          )}
        </nav>
        <div className="auth-actions">
          {loggedIn ? (
            <Link className="btn btn-outline btn-small" href="/account">我的订单</Link>
          ) : (
            <button className="btn btn-outline btn-small" type="button" onClick={() => setAuthOpen(true)}>
              注册 / 登录
            </button>
          )}
          <Link className="btn btn-primary btn-small" href="/checkout?plan=single">立即购买</Link>
        </div>
      </div>
      <AuthModal open={authOpen} onClose={() => setAuthOpen(false)} />
    </header>
  );
}
