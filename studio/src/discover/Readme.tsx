/**
 * Render GitHub's README HTML without ever injecting it. The markup is parsed
 * into an inert document and rebuilt from an allowlist of elements and
 * attributes, so scripts, handlers, frames, forms and remote images never load.
 */
import { createElement, useMemo, type ReactNode } from "react";

const ALLOWED = new Set(
  "h1 h2 h3 h4 h5 h6 p ul ol li pre code blockquote table thead tbody tfoot tr th td a strong em b i del s sup sub br hr span div dl dt dd kbd samp tt".split(
    " ",
  ),
);
const DROPPED = new Set(
  "script style iframe frame object embed form input button select textarea svg math video audio source link meta base template noscript portal".split(
    " ",
  ),
);
const STRUCTURE = new Set(["table", "thead", "tbody", "tfoot", "tr"]);
const LIMIT = 12_000;

export function safeLink(value: string | null, base: string): string | null {
  if (!value || value.startsWith("#")) return null;
  try {
    const url = new URL(value, base);
    return (url.protocol === "https:" || url.protocol === "http:") &&
      !url.username &&
      !url.password
      ? url.href
      : null;
  } catch {
    return null;
  }
}

function build(html: string, base: string): ReactNode[] {
  const parsed = new DOMParser().parseFromString(html, "text/html");
  let count = 0;
  function walk(node: Node, parent: string, depth: number): ReactNode {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.textContent ?? "";
      return STRUCTURE.has(parent) && !text.trim() ? null : text;
    }
    if (!(node instanceof Element) || depth > 40 || ++count > LIMIT)
      return null;
    const tag = node.localName;
    if (DROPPED.has(tag)) return null;
    const key = count;
    if (tag === "img") {
      // Remote images would tell their host who is reading; link to them instead.
      const href = safeLink(node.getAttribute("src"), base);
      const alt = node.getAttribute("alt")?.trim();
      if (!href || parent === "a") return alt ? `[${alt}]` : null;
      return (
        <a
          key={key}
          className="dc-image-link"
          href={href}
          target="_blank"
          rel="noreferrer"
        >
          Image: {alt || "open in a new tab"}
        </a>
      );
    }
    const children = [...node.childNodes].map((child) =>
      walk(child, tag, depth + 1),
    );
    if (!ALLOWED.has(tag)) return <span key={key}>{children}</span>;
    const props: Record<string, unknown> = { key };
    if (tag === "a") {
      const href = safeLink(node.getAttribute("href"), base);
      if (!href) return <span key={key}>{children}</span>;
      Object.assign(props, { href, target: "_blank", rel: "noreferrer" });
    }
    if (tag === "span" || tag === "div" || tag === "pre") {
      // Keep only GitHub's syntax-highlighting classes.
      const classes = [...node.classList].filter(
        (name) => /^pl-[a-z0-9]+$/.test(name) || name === "highlight",
      );
      if (classes.length) props.className = classes.join(" ");
    }
    if (tag === "td" || tag === "th")
      for (const name of ["colSpan", "rowSpan"]) {
        const value = Number(node.getAttribute(name));
        if (value > 1 && value < 100) props[name] = value;
      }
    if (tag === "br" || tag === "hr") return createElement(tag, props);
    return createElement(tag, props, ...children);
  }
  return [...parsed.body.childNodes].map((node) => walk(node, "body", 0));
}

export function Readme({ html, base }: { html: string; base: string }) {
  const content = useMemo(() => build(html, base), [html, base]);
  return <div className="dc-readme">{content}</div>;
}
