import { compile } from "@mdx-js/mdx";
import { readFileSync } from "node:fs";
import type { Node } from "fumadocs-core/page-tree";
import type { Root } from "hast";
import { toString } from "hast-util-to-string";
import { visit } from "unist-util-visit";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { headingId } from "@/lib/heading-id";
import { pages, tree } from "@/lib/source";
import type { Section } from "@/lib/search";

export const dynamic = "force-static";

// Index the same heading text and duplicate suffixes as the handbook,
// before syntax highlighters and math renderers add presentation markup.
export async function GET() {
  const index: Section[] = [];
  const trails = new Map<string, string[]>();
  function breadcrumbs(nodes: Node[], trail: string[]) {
    for (const node of nodes) {
      if (node.type === "folder")
        breadcrumbs(node.children, [...trail, String(node.name)]);
      if (node.type === "page") trails.set(node.url, trail);
    }
  }
  breadcrumbs(tree.children, []);

  for (const { title, url, file, archived } of pages) {
    if (archived) continue;
    const used = new Set<string>();
    function section(heading = "", anchor = ""): Section {
      const entry = {
        title,
        trail: trails.get(url) ?? [],
        url: url + "/" + anchor,
        heading,
        body: "",
        commands: [] as string[],
      };
      index.push(entry);
      return entry;
    }
    let current = section();
    function collect() {
      return (tree: Root) => {
        visit(tree, (node) => {
          if (
            node.type === "element" &&
            !node.properties.id &&
            /^h[1-6]$/.test(node.tagName)
          ) {
            const label = toString(node);
            const id = headingId(label, used);
            if (/^h[23]$/.test(node.tagName))
              current = section(label, "#" + id);
          }
          if (node.type === "element" && node.tagName === "code") {
            for (const [command] of toString(node).matchAll(
              /^(?:ft|finthesis) [\w-]+(?: [a-z][\w-]*)*/gm,
            ))
              current.commands.push(command);
          }
          if (node.type === "text") current.body += node.value + " ";
          if (node.type === "raw") {
            const field = node.value.match(/^<a id="setting-([^"]+)">/);
            if (field) current = section(field[1], "#setting-" + field[1]);
          }
        });
      };
    }
    await compile(readFileSync("content/" + file, "utf8"), {
      format: file.endsWith(".md") ? "md" : "mdx",
      remarkPlugins: [remarkGfm, remarkMath],
      rehypePlugins: [collect],
    });
  }
  return Response.json(
    index.map((entry) => ({
      ...entry,
      body: entry.body.replace(/\s+/g, " ").trim(),
    })),
  );
}
