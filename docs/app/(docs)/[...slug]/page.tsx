import { sharing } from "@/lib/metadata";
import { DocsPage, DocsBody } from "fumadocs-ui/layouts/docs/page";
import { Callout } from "@/components/callout";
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
  return sharing(
    page.archived ? "Archive · " + page.title : page.title,
    page.description,
    page.slug,
    page.archived,
  );
}
export default async function Page(props: Props) {
  const page = await selected(props);
  const { body, toc } = await renderPage(page.file);
  return (
    <DocsPage
      toc={toc}
      breadcrumb={{ includePage: true, className: "path" }}
      footer={{ enabled: !page.archived, className: "adjacent" }}
    >
      {page.archived && (
        <Callout type="warn" title="Historical archive">
          These instructions describe the former workspace at revision{" "}
          <a href="https://github.com/flowdrivenml/finthesis/tree/ddceaea9">
            ddceaea9
          </a>
          . Old product names and commands are preserved as historical evidence.
          Use <code>ft --help</code> for current FinThesis commands.
        </Callout>
      )}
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
