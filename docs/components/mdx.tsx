import { Screenshot } from "./screenshot";
import { RunOutcomes } from "./run-outcomes";
import { FieldFinder } from "@/components/reference-guide";
import { headingId } from "@/lib/heading-id";
import { readFileSync } from "node:fs";
import { Children, isValidElement, type ReactNode } from "react";
import * as runtime from "react/jsx-runtime";
import { evaluate } from "@mdx-js/mdx";
import defaults from "fumadocs-ui/mdx";
import type { MDXComponents } from "mdx/types";
import type { TOCItemType } from "fumadocs-core/toc";
import type { Root } from "hast";
import { toString } from "hast-util-to-string";
import { visit } from "unist-util-visit";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import Link from "next/link";
import { resolveLink } from "@/lib/source";
import { diagrams } from "./diagrams/definitions";
import { Graph } from "./diagrams/graph";
import { Example } from "./example";
import { Callout } from "./callout";
import { CodeTabs, RegistryScope } from "./code-controls";
import { Specialized } from "./diagrams/specialized";
import { RealChoice, RealInside, RealSteps } from "./candle/real-pieces";
import { LayerStack, LayerSteps } from "./candle/layers";
import { MoonHistory, MoonOrbit, MoonSteps } from "./candle/moons";
import { StreamSorting, StreamSplit } from "./candle/stream";
import { ImbalanceExample } from "./candle/imbalance";

function Diagram({ name }: { name: string }) {
  if (name === "run-outcomes") return <RunOutcomes />;
  if (!Object.hasOwn(diagrams, name)) throw Error("Unknown diagram " + name);
  return <Graph diagram={diagrams[name as keyof typeof diagrams]} />;
}

function Pre({ children }: { children?: ReactNode }) {
  const child = Children.toArray(children)[0];
  if (
    isValidElement<{
      className?: string;
      children: string;
      "data-meta"?: string;
    }>(child)
  ) {
    const { className, children: text } = child.props;
    if (className === "language-flow") return <Diagram name={text.trim()} />;
    if (className === "language-mermaid")
      return (
        <Specialized definition={text} caption={child.props["data-meta"]} />
      );
    if (typeof text === "string")
      return (
        <Example
          language={className?.replace(/^language-/, "") ?? "text"}
          source={text.replace(/\n$/, "")}
          meta={child.props["data-meta"]}
        />
      );
  }
  return <defaults.pre>{children}</defaults.pre>;
}

// Compile trusted repository sources during static generation. Keep .md in
// CommonMark mode so literal braces and schema placeholders remain data.
export async function renderPage(file: string) {
  const toc: TOCItemType[] = [];
  const used = new Set<string>();
  function headings() {
    return (tree: Root) => {
      visit(tree, "raw", (node, index, parent) => {
        if (parent === undefined || index === undefined) return;
        // Markdown field anchors can occur inline in GFM cells or in blocks.
        const ids = [...node.value.matchAll(/<a id="([^"]+)">/g)];
        parent.children.splice(
          index,
          1,
          ...ids.map(([, id]) => ({
            type: "element" as const,
            tagName: "a",
            properties: { id },
            children: [],
          })),
        );
        if (
          !ids.length &&
          node.value !== "</a>" &&
          !node.value.startsWith("<!--")
        )
          parent.children.splice(index, 0, { type: "text", value: node.value });
        return index + ids.length;
      });
      visit(tree, "element", (node) => {
        // GitHub alert syntax keeps essential notes readable in plain Markdown.
        if (node.tagName === "blockquote") {
          const paragraph = node.children.find(
            (child) => child.type === "element" && child.tagName === "p",
          );
          const lead = paragraph?.type === "element" && paragraph.children[0];
          if (lead && lead.type === "text") {
            const marker = lead.value.match(
              /^\[!(NOTE|WARNING|TIP|IMPORTANT|CAUTION)\]\s*/,
            );
            if (marker) {
              node.properties["data-note"] = marker[1];
              lead.value = lead.value.slice(marker[0].length);
            }
          }
        }
        if (node.tagName === "code" && node.data?.meta)
          node.properties["data-meta"] = String(node.data.meta);
        if (!/^h[1-6]$/.test(node.tagName) || node.properties.id) return;
        const title = toString(node);
        const id = headingId(title, used);
        node.properties.id = id;
        // Preserve pre-rename CLI bookmarks without indexing old commands.
        if (file.startsWith("reference/cli/") && /(^|-)ft-/.test(id))
          node.children.unshift({
            type: "element",
            tagName: "span",
            properties: { id: id.replace(/(^|-)ft-/, "$1mf-") },
            children: [],
          });
        const depth = Number(node.tagName[1]);
        if (depth === 2 || depth === 3)
          toc.push({ title, url: "#" + id, depth });
      });
    };
  }
  const { default: Content } = await evaluate(
    readFileSync("content/" + file, "utf8"),
    {
      ...runtime,
      format: file.endsWith(".md") ? "md" : "mdx",
      remarkPlugins: [remarkGfm, remarkMath],
      rehypePlugins: [headings, rehypeKatex],
    },
  );
  const components: MDXComponents = {
    ...defaults,
    h1: (props) => (
      <>
        <defaults.h1 {...props} />
        {file.startsWith("reference/configuration/") && (
          <FieldFinder key={file} />
        )}
      </>
    ),
    blockquote: (props) => {
      const types = {
        NOTE: "info",
        WARNING: "warning",
        TIP: "tip",
        IMPORTANT: "important",
        CAUTION: "error",
      } as const;
      const key = (props as { "data-note"?: keyof typeof types })["data-note"];
      return key ? (
        <Callout type={types[key]}>{props.children}</Callout>
      ) : (
        <blockquote {...props} />
      );
    },
    Diagram,
    CodeTabs,
    Callout,
    RealSteps,
    RealChoice,
    RealInside,
    LayerSteps,
    LayerStack,
    MoonSteps,
    MoonOrbit,
    MoonHistory,
    StreamSorting,
    StreamSplit,
    ImbalanceExample,
    pre: Pre,
    img: ({ src, ...props }) =>
      String(src).includes("assets/screens/") ? (
        <Screenshot
          src={resolveLink(file, String(src))}
          alt={props.alt ?? ""}
        />
      ) : (
        <img {...props} src={resolveLink(file, String(src))} />
      ),
    a: ({ href, ...props }) => {
      const url = resolveLink(file, href ?? "");
      if (url.startsWith("/finthesis/"))
        return <a {...props} href={url} download />;
      if (url.startsWith("/"))
        return <Link {...props} href={url} prefetch={false} />;
      return <a {...props} href={href} />;
    },
  };
  return {
    toc,
    body: (
      <RegistryScope key={file}>
        <Content components={components} />
      </RegistryScope>
    ),
  };
}
