"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export function SiteFooter() {
  const pathname = usePathname();
  if (pathname !== "/") return null;
  return (
    <footer className="site-footer">
      <div className="container footer-grid">
        <div>
          <Link className="brand" href="/">
            <img src="/logo.png" alt="" />
            <span><b>遂新脱敏</b></span>
          </Link>
          <p>本地标书脱敏工作台 · 识别、遮蔽、还原全部在本机完成。</p>
        </div>
        <nav aria-label="产品链接">
          <b>产品</b>
          <Link href="/#features">功能</Link>
          <Link href="/#scenario">适用场景</Link>
          <Link href="/download">下载</Link>
          <Link href="/buy">价格与购买</Link>
        </nav>
        <nav aria-label="支持链接">
          <b>支持</b>
          <Link href="/docs">使用文档</Link>
          <Link href="/docs/faq">常见问题</Link>
          <Link href="/docs/install">安装与故障排查</Link>
          <Link href="/docs/quickstart#activation">激活指引</Link>
          <Link href="/account">登录 / 订单</Link>
        </nav>
        <nav aria-label="合规链接">
          <b>合规</b>
          <Link href="/privacy">隐私政策</Link>
          <Link href="/terms">用户协议</Link>
          <a href="mailto:15340997323@189.cn">联系邮箱</a>
        </nav>
        {pathname === "/" && (
          <div className="footer-col-qr">
            <b>关注</b>
            <img className="qr-image" src="/wechat-official-account.jpg" alt="遂新脱敏微信公众号二维码" width="108" height="108" loading="lazy" />
            <span style={{ color: "#6b7280", fontSize: 12 }}>扫码关注，获取更新公告与使用技巧</span>
          </div>
        )}
      </div>
      <div className="container footer-mobile-accordion">
        <details>
          <summary>
            产品
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 9 6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </summary>
          <nav aria-label="手机端产品链接">
            <Link href="/#features">功能</Link>
            <Link href="/#scenario">适用场景</Link>
            <Link href="/download">下载</Link>
            <Link href="/buy">价格与购买</Link>
          </nav>
        </details>
        <details>
          <summary>
            支持
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 9 6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </summary>
          <nav aria-label="手机端支持链接">
            <Link href="/docs">使用文档</Link>
            <Link href="/docs/faq">常见问题</Link>
            <Link href="/docs/install">安装与故障排查</Link>
            <Link href="/docs/quickstart#activation">激活指引</Link>
            <Link href="/account">登录 / 订单</Link>
          </nav>
        </details>
        <details>
          <summary>
            合规
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 9 6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </summary>
          <nav aria-label="手机端合规链接">
            <Link href="/privacy">隐私政策</Link>
            <Link href="/terms">用户协议</Link>
            <a href="mailto:15340997323@189.cn">联系邮箱</a>
          </nav>
        </details>
      </div>
      <div className="container footer-bottom">
        <span>© 2026 遂新脱敏</span>
        <span className="footer-filing">
          <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">京ICP备2026087810号</a>
          <a className="footer-police" href="https://beian.mps.gov.cn/#/query/webSearch?code=11010602203893" target="_blank" rel="noreferrer">
            <img src="/beian-police.png" alt="" width="18" height="20" />
            京公网安备11010602203893号
          </a>
        </span>
      </div>
    </footer>
  );
}
