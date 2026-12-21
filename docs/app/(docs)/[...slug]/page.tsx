import { sharing } from "@/lib/metadata";
import { DocsPage, DocsBody } from "fumadocs-ui/layouts/docs/page";
import { notFound } from "next/navigation";
import { pages } from "@/lib/source";
import { renderPage } from "@/components/mdx";

type Props = { params: Promise<{ slug: string[] }> };
export function generateStaticParams() {
  return pages
    .filter((p) => p.slug !== "workflows/explorer")
    .map((p) => ({ slug: p.slug.split("/") }));
}
async function selected({ params }: Props) {
  const slug = (await params).slug.join("/");
  return pages.find((p) => p.slug === slug) ?? notFound();
}
export async function generateMetadata(props: Props) {
  const page = await selected(props);
  return sharing(page.title, page.description, page.slug);
}
export default async function Page(props: Props) {
  const page = await selected(props);
  const { body, toc } = await renderPage(page.file);
  return (
    <DocsPage
      toc={toc}
      breadcrumb={{ includePage: true, className: "path" }}
      footer={{ enabled: true, className: "adjacent" }}
    >
      <DocsBody>
        {page.slug.startsWith("reference/") ? (
          <div className="reference-guide">{body}</div>
        ) : (
          body
        )}
      </DocsBody>
    </DocsPage>
  );
}
