import Link from "next/link";

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="container footer-grid">
        <div>
          <Link className="brand" href="/">
            <img src="/logo.png" alt="" />
            <span><b>BidRedact</b>标书脱敏</span>
          </Link>
          <p>本地标书脱敏辅助工作台 · 强制复核 Beta。</p>
        </div>
        <nav aria-label="产品链接">
          <b>产品</b>
          <Link href="/#download">下载</Link>
          <Link href="/#pricing">价格</Link>
          <Link href="/#features">功能</Link>
        </nav>
        <nav aria-label="支持链接">
          <b>支持</b>
          <Link href="/account">登录/订单</Link>
          <Link href="/support">支持与回滚</Link>
          <Link href="mailto:support@bidredact.example">联系邮箱</Link>
        </nav>
        <nav aria-label="合规链接">
          <b>合规</b>
          <Link href="/privacy">隐私政策</Link>
          <Link href="/terms">用户协议</Link>
          <Link href="/release-checklist">发布清单</Link>
        </nav>
      </div>
      <div className="container footer-bottom">
        <span>数据不出本机 · 强制复核 · 一次买断</span>
        <span>© 2026 BidRedact · Mac 和 macOS 是 Apple Inc. 的商标 · Windows 是 Microsoft 的商标</span>
      </div>
    </footer>
  );
}
