import { readFileSync, readdirSync } from "node:fs";
import { posix } from "node:path";
import type { Node, Root } from "fumadocs-core/page-tree";
import navigation from "../navigation.json" with { type: "json" };

export function route(file: string) {
  return (
    file.replace(/\.mdx?$/, "").replace(/(^|\/)index$/, "") || "introduction"
  );
}

// Short navigation labels leave the full article title available to search.
const labels: Record<string, string> = {
  introduction: "Using FinThesis",
  releases: "Releases",
  "getting-started": "Choose a starting point",
  workflows: "Workflow guide",
  "workflows/inspection/runs": "Runs",
  "workflows/inspection/datasets": "Datasets",
  "workflows/acquisition": "Acquisition",
  "workflows/acquisition/forge": "Manual registration",
  "workflows/markets/instrument-discovery": "Instrument discovery",
  "workflows/markets/market-statistics": "Market statistics",
  "workflows/markets/rankings": "Rankings",
  "workflows/normalization": "Normalization",
  "workflows/normalization/author-profile": "Write a profile",
  "workflows/normalization/profile-troubleshooting": "Troubleshoot profiles",
  "workflows/merge": "Merge",
  "workflows/conversion": "Conversion",
  concepts: "Overview",
  "concepts/execution": "Execution and recovery",
  "concepts/data-model": "Data model",
  "concepts/evidence": "Data integrity",
  "concepts/time": "Time and coverage",
  "concepts/depth": "Trades and depth",
  "concepts/configuration": "Prepared work",
  research: "Research overview",
  "research/marimo": "marimo notebooks",
  "research/getting-started": "Python setup",
  "research/reviewed-selection": "Reviewed selections",
  "research/replay": "Local replay",
  reference: "Reference guide",
  "reference/cli": "Command index",
  "reference/registration": "Raw registration",
  "reference/configuration/profile-fields": "Profile fields",
  "reference/configuration/markets": "Market policies",
  "reference/configuration/normalization-runtime": "Normalization runtime",
  "reference/configuration/merge-runtime": "Merge runtime",
  "reference/cli/forge": "Workspace commands",
  "reference/cli/schema": "Canonical schema commands",
  "concepts/canonical-schemas": "Canonical event schemas",
  "workflows/custom-canonical": "Normalize a custom canonical schema",
  "reference/cli/registration": "Registration commands",
  "reference/cli/maintenance": "Maintenance commands",
  "reference/data-formats/prepared-forge": "Run evidence",
  examples: "Example gallery",
  "examples/bybit/manual-normalization": "Manual Bybit pipeline",
  "examples/bring-your-own-data": "Bring your own data",
  "examples/catalogue": "Synthetic recordings",
  "examples/catalogue/merge": "Merge synthetic trades",
  maintenance: "Troubleshooting",
  "maintenance/database": "SQLite backups",
  "development/studio": "Studio architecture",
  "development/sources": "Add data sources",
  "development/orchestration": "Extend orchestration",
  "development/compatibility": "Compatibility",
};

const descriptions: Record<string, string> = {
  examples:
    "Explore historical data recipes, register external recordings, and run a synthetic trade and depth example.",
  "concepts/glossary":
    "Look up FinThesis terminology for archives, jobs, runs, publications, registry records and market data.",
  "getting-started/installation":
    "Install FinThesis on Linux or macOS, check SQLite, initialize the market catalogue and set up inspection tools.",
  "research/inspection":
    "Inspect a publication’s schema, files and stream metadata in Python before reading market events.",
  "workflows/markets/instrument-discovery":
    "Synchronize a market catalogue and identify instruments by exchange, product and symbol.",
  "workflows/markets/market-statistics":
    "Refresh market statistics and interpret the units, timestamps and limits of each observation.",
  "reference/cli":
    "Browse Forge commands by task, from configuring a project to inspecting historical runs and Parquet datasets.",
  "workflows/inspection/runs":
    "Find a Bybit pipeline run, check execution, verification and registration, and trace the result to its Parquet files.",
};

// Use the introductory prose, skipping anchors, metadata and fenced examples.
function summary(text: string, title: string) {
  const paragraph = text
    .replace(/^```[^\n]*\n[^]*?^```/gm, "")
    .split(/\n\s*\n/)
    .find((block) => /^[A-Z\[`]/.test(block) && block.length > 45);
  const prose = paragraph
    ?.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/<[^>]+>|[*`]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!prose)
    return (
      title +
      " in FinThesis, a local toolkit for historical market data and quantitative research."
    );
  if (prose.length <= 180) return prose;
  const first = prose.slice(0, 180);
  const end = first.lastIndexOf(". ");
  return end >= 60
    ? first.slice(0, end + 1)
    : first.slice(0, first.lastIndexOf(" ")) + "…";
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
      description: descriptions[slug] ?? summary(text, title),
      url: "/" + slug,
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
    defaultOpen: [
      "Introduction",
      "Getting Started",
      "Workflows",
      "Inspection",
    ].includes(name),
    children: items.flatMap((item): Node[] => {
      if (typeof item !== "string") return folders(item);
      const page = pages.find((p) => p.slug === item);
      if (!page) throw Error("Missing page " + item);
      return [
        { type: "page", name: labels[item] ?? page.title, url: page.url },
      ];
    }),
  }));
}
export const tree: Root = { name: "FinThesis", children: folders(navigation) };
