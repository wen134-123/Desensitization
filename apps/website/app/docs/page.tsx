import Link from "next/link";
import type { Metadata } from "next";
import { articlePages } from "@/lib/docs";

export const metadata: Metadata = {
  title: "使用文档",
  description: "遂新脱敏客户端使用文档：安装激活、脱敏复核、预览导出、可逆还原、策略规则、识别范围与授权支持。",
};

export default function DocsHomePage() {
  return (
    <>
      <header className="docs-header">
        <span className="docs-eyebrow">文档中心</span>
        <h1>遂新脱敏使用文档</h1>
        <p>这里只讲客户端怎么用。从产品安装到文档外发，从策略选择到授权排查，都可以按任务找到对应说明。</p>
        <div className="docs-header-actions">
          <Link className="btn btn-accent" href="/docs/quickstart">开始阅读</Link>
          <Link className="btn btn-outline-blue" href="/download">下载客户端</Link>
        </div>
      </header>

      <div className="docs-card-grid">
        {articlePages.map((page, index) => (
          <Link className="docs-entry-card" href={page.href} key={page.href}>
            <span>{String(index + 1).padStart(2, "0")}</span>
            <h2>{page.label}</h2>
            <p>{page.description}</p>
            <b>查看文档 →</b>
          </Link>
        ))}
      </div>

      <section className="docs-section">
        <h2>推荐阅读顺序</h2>
        <p>第一次使用时，按下面的顺序阅读即可，不必先看完整个类别表。</p>
        <div className="docs-reading-path">
          <Link href="/docs/product"><span>1</span><b>产品简介</b><small>确认是否符合需求</small></Link>
          <Link href="/docs/quickstart"><span>2</span><b>快速开始</b><small>安装、激活、首次导出</small></Link>
          <Link href="/docs/guide"><span>3</span><b>操作指南</b><small>复核、导出与还原</small></Link>
          <Link href="/docs/install"><span>4</span><b>安装与故障排查</b><small>系统安全提示与报错</small></Link>
        </div>
      </section>

      <div className="docs-note">
        <b>需要购买或管理订单？</b>
        <p>文档中心不处理支付。前往 <Link href="/buy">购买授权</Link> 选择套餐，或进入 <Link href="/account">个人中心</Link> 管理激活码、退款和发票。</p>
      </div>
    </>
  );
}
