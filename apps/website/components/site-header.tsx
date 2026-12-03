import Link from "next/link";

export function SiteHeader() {
  return (
    <header className="site-header">
      <div className="container nav-wrap">
        <Link className="brand" href="/">
          <img src="/logo.png" alt="" />
          <span><b>BidRedact</b>标书脱敏</span>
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
          <Link className="btn btn-outline-blue btn-small" href="/#features">了解档位</Link>
          <Link className="btn btn-accent btn-small" href="/download">免费下载</Link>
        </div>
      </div>
    </header>
  );
}
