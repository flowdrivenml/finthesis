import { readFileSync, readdirSync } from "node:fs";
import { posix } from "node:path";
import type { Node, Root } from "fumadocs-core/page-tree";
import navigation from "../navigation.json" with { type: "json" };

export function route(file: string) {
  return (
    file.replace(/\.mdx?$/, "").replace(/(^|\/)index$/, "") || "introduction"
  );
}

export const pages = readdirSync("content", {
  recursive: true,
  encoding: "utf8",
})
  .filter((f) => /\.mdx?$/.test(f))
  .map((file) => {
    const text = readFileSync("content/" + file, "utf8");
    const title = text.match(/^# (.+)$/m)?.[1].replaceAll("`", "");
    if (!title) throw Error("Missing title in " + file);
    const slug = route(file);
    return {
      slug,
      file,
      title,
      url: "/" + slug,
      archived: navigation.Archive.includes(slug),
    };
  });

export function resolveLink(file: string, href: string) {
  if (!href || /^[a-z]+:|^#|^\//i.test(href)) return href;
  const target = href.split(/[?#]/, 1)[0];
  const suffix = href.slice(target.length);
  const path = posix.join(posix.dirname(file), target);
  if (/\.mdx?$/.test(path)) return "/" + route(path) + "/" + suffix;
  return "/finthesis/" + path + suffix;
}

type Section = { [name: string]: (string | Section)[] };
function folders(groups: Section): Node[] {
  return Object.entries(groups).map(([name, items]) => ({
    type: "folder",
    name,
    defaultOpen: name === "Introduction" || name === "Getting Started",
    children: items.flatMap((item): Node[] => {
      if (typeof item !== "string") return folders(item);
      const page = pages.find((p) => p.slug === item);
      if (!page) throw Error("Missing page " + item);
      return [{ type: "page", name: page.title, url: page.url }];
    }),
  }));
}
export const tree: Root = { name: "FinThesis", children: folders(navigation) };
