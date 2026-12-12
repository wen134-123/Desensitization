import { DocsPager, DocsSidebar } from "@/components/docs-nav";

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="page-plain docs-page">
      <div className="container docs-shell">
        <DocsSidebar />
        <article className="docs-main">
          {children}
          <DocsPager />
        </article>
      </div>
    </div>
  );
}
