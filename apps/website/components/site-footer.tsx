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
          <Link href="/help">帮助中心</Link>
          <Link href="/activate">激活指引</Link>
          <Link href="/account">登录 / 订单</Link>
          <Link href="/support">支持与回滚</Link>
        </nav>
        <nav aria-label="合规链接">
          <b>合规</b>
          <Link href="/privacy">隐私政策</Link>
          <Link href="/terms">用户协议</Link>
          <Link href="/release-checklist">发布清单</Link>
          <a href="mailto:support@bidredact.example">联系邮箱</a>
        </nav>
        <div className="footer-col-qr">
          <b>关注</b>
          <div className="qr-slot">公众号二维码<br />正式运营后开放</div>
          <span style={{ color: "#8ba3bd", fontSize: 12 }}>更新公告与使用技巧</span>
        </div>
      </div>
      <div className="container footer-badges"><span>数据不出本机</span><span>档位合规</span><span>一次买断</span></div>
      <div className="container footer-bottom">
        <span>© 2026 BidRedact · Mac 和 macOS 是 Apple Inc. 的商标 · Windows 是 Microsoft 的商标</span>
        <span className="footer-filing">
          <span>备案号：待接入</span>
          <span>ICP 备案办理中</span>
        </span>
      </div>
    </footer>
  );
}
