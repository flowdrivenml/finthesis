import katex from "katex";
import "katex/dist/katex.min.css";

/** A card's formula. `trust` stays off, so no command can link, load or run. */
export function Formula({ tex, block }: { tex: string; block?: boolean }) {
  return (
    <span
      className={block ? "pr-formula" : undefined}
      dangerouslySetInnerHTML={{
        __html: katex.renderToString(tex, {
          displayMode: block,
          throwOnError: false,
          trust: false,
          strict: "ignore",
          maxSize: 20,
          maxExpand: 200,
        }),
      }}
    />
  );
}
