import { DocsPage, DocsBody } from "fumadocs-ui/layouts/docs/page";
import { Callout } from "fumadocs-ui/components/callout";
import { notFound } from "next/navigation";
import { pages } from "@/lib/source";
import { renderPage } from "@/components/mdx";

type Props = { params: Promise<{ slug: string[] }> };
export function generateStaticParams() {
  return pages.map((p) => ({ slug: p.slug.split("/") }));
}
async function selected({ params }: Props) {
  const slug = (await params).slug.join("/");
  return pages.find((p) => p.slug === slug) ?? notFound();
}
export async function generateMetadata(props: Props) {
  const page = await selected(props);
  return {
    title: page.title,
    robots: page.archived ? { index: false } : undefined,
  };
}
export default async function Page(props: Props) {
  const page = await selected(props);
  const { body, toc } = await renderPage(page.file);
  return (
    <DocsPage toc={toc} footer={{ enabled: !page.archived }}>
      {page.archived && (
        <Callout type="warn" title="Historical archive">
          These instructions describe the former MarketForge workspace at
          revision{" "}
          <a href="https://github.com/flowdrivenml/finthesis/tree/ddceaea9">
            ddceaea9
          </a>
          . They are retained for evidence only and do not describe the current
          FinThesis workflow.
        </Callout>
      )}
      <DocsBody>{body}</DocsBody>
    </DocsPage>
  );
}
