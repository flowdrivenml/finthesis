"use client";
import Script from "next/script";
import { useEffect, useId, useRef, useState } from "react";
import { useTheme } from "fumadocs-ui/provider/base";

declare global {
  interface Window {
    mermaid: typeof import("mermaid").default;
  }
}
export function Specialized({
  definition,
  caption,
}: {
  definition: string;
  caption?: string;
}) {
  const title =
    caption ??
    (definition.startsWith("sequenceDiagram")
      ? "Messages in time order"
      : "State transitions");
  const { resolvedTheme } = useTheme();
  const [ready, setReady] = useState(false);
  const [svg, setSvg] = useState("");
  const figure = useRef<HTMLElement>(null);
  const id = useId().replace(/\W/g, "");
  useEffect(() => {
    if (!ready) return;
    let active = true;
    window.mermaid.initialize({
      startOnLoad: false,
      theme: resolvedTheme === "dark" ? "dark" : "neutral",
      securityLevel: "strict",
    });
    window.mermaid.render("diagram" + id, definition).then((result) => {
      if (!active) return;
      const template = document.createElement("template");
      template.innerHTML = result.svg;
      const svg = template.content.querySelector("svg");
      if (!svg) throw Error("Missing rendered diagram");
      svg.setAttribute("aria-label", title);
      // Keep sequence labels legible, allowing horizontal scroll on narrow screens.
      const width = svg.getAttribute("viewBox")?.split(" ")[2];
      if (width) svg.setAttribute("width", width);
      setSvg(svg.outerHTML);
    });
    return () => {
      active = false;
    };
  }, [id, definition, ready, resolvedTheme, title]);
  return (
    <figure ref={figure} className="specialized not-prose" aria-label={title}>
      <figcaption>
        <strong>{title}</strong>
        <button
          type="button"
          onClick={() =>
            document.fullscreenElement
              ? document.exitFullscreen()
              : figure.current?.requestFullscreen?.()
          }
        >
          Full screen
        </button>
      </figcaption>
      <div tabIndex={0} role="region" aria-label="Scrollable diagram">
        <Script
          src="/finthesis/assets/mermaid.min.js"
          onReady={() => setReady(true)}
        />
        {svg ? (
          <div dangerouslySetInnerHTML={{ __html: svg }} />
        ) : (
          <pre tabIndex={0}>{definition}</pre>
        )}
      </div>
      {svg && (
        <details>
          <summary>Read diagram source</summary>
          <pre tabIndex={0}>{definition}</pre>
        </details>
      )}
    </figure>
  );
}
