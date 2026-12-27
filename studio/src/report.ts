/** The text and links of a problem report. Studio never posts anything: it opens
 * a filled-in GitHub form that the person reads and submits there. */

const REPOSITORY = "https://github.com/flowdrivenml/finthesis";
/** The private address already named in .github/ISSUE_TEMPLATE/bug.yml. */
export const SECURITY_ADDRESS = REPOSITORY + "/security/advisories/new";
/** GitHub refuses very long addresses. */
export const LINK_LIMIT = 6000;

export const kinds = {
  problem: ["Problem", "bug.yml"],
  idea: ["Idea", "feature.yml"],
  documentation: ["Documentation", "documentation.yml"],
} as const;
export type Kind = keyof typeof kinds;

export type Report = {
  kind: Kind;
  title: string;
  happened: string;
  expected: string;
  steps: string;
  /** Version, system, browser and page, as the person left it. */
  details: string;
};

const secrets: [RegExp, string][] = [
  [/[\w.+-]+@[\w-]+(\.[\w-]+)+/g, "<email>"],
  [/\b(Bearer)\s+\S+/gi, "$1 <key>"],
  [
    /\b(password|secret|token|api[_-]?key|authorization)\b(\s*[:=]\s*)\S+/gi,
    "$1$2<key>",
  ],
  [/\b(ghp_|gho_|ghu_|ghs_|github_pat_|sk-|AKIA)[\w-]+/g, "<key>"],
  // Paths: absolute, from home or a drive, or relative with folders.
  [/(?<![\w<])(file:\/\/|[A-Za-z]:\\|~\/|\.{1,2}\/|\/)[^\s'"`<>)]+/g, "<path>"],
  [/>\/[^\s'"`<>)]+/g, "><path>"],
  [/\b[\w.-]+(\/[\w.-]+){2,}/g, "<path>"],
  [/\b[\w.-]+\/[\w.-]+\.[A-Za-z]\w{0,7}\b/g, "<path>"],
  [
    /\b[\w.-]+\.(py|ipynb|csv|parquet|toml|sqlite3?|db|json|gz|zip|log|txt)\b/gi,
    "<file>",
  ],
  // Long unbroken strings are identifiers or keys.
  [/\b[A-Za-z0-9_+=-]{32,}\b/g, "<key>"],
];

/** Remove paths, file names, addresses and keys. */
export const clean = (text: string) =>
  secrets.reduce((out, [find, put]) => out.replace(find, put), text);

const escape = (word: string) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** An error message can also quote what it was about: names go too. */
export function cleanError(text: string, names: string[]) {
  let out = clean(text).replace(
    /(?<!\w)(["'`“‘])[^"'`”’\n]+(["'`”’])(?!\w)/g,
    "$1…$2",
  );
  for (const name of [...names].sort((a, b) => b.length - a.length))
    if (name.length > 2)
      out = out.replace(
        new RegExp("(?<![\\w-])" + escape(name) + "(?![\\w-])", "gi"),
        "<name>",
      );
  return out;
}

export function environment(version: string, agent: string, page: string) {
  const system = /Windows/.test(agent)
    ? "Windows"
    : /Android/.test(agent)
      ? "Android"
      : /iPhone|iPad/.test(agent)
        ? "iOS"
        : /Mac OS/.test(agent)
          ? "macOS"
          : /Linux/.test(agent)
            ? "Linux"
            : "Unknown system";
  const found =
    /(Edg|Firefox|Chrome)\/(\d+)/.exec(agent) ??
    /(Version)\/(\d+).*Safari/.exec(agent);
  const browser = found
    ? ({ Edg: "Edge", Version: "Safari" }[found[1]] ?? found[1])
    : "Unknown browser";
  return `FinThesis ${version} · ${system} · ${browser}${found ? " " + found[2] : ""} · ${page} page`;
}

const section = (heading: string, text: string) =>
  text.trim() ? `${heading}:\n${text.trim()}` : "";
const join = (...parts: string[]) => parts.filter(Boolean).join("\n\n");

/** The fields of the chosen form, by the ids in .github/ISSUE_TEMPLATE. */
export function fields(report: Report): Record<string, string> {
  const happened = clean(report.happened).trim();
  const expected = clean(report.expected).trim();
  const steps = clean(report.steps).trim();
  const details = clean(report.details).trim();
  if (report.kind === "problem")
    return {
      environment: details,
      steps,
      result: join(
        section("What happened", happened),
        section("What I expected", expected),
      ),
    };
  if (report.kind === "idea")
    return {
      problem: join(happened, section("Steps", steps)),
      outcome: join(expected, details),
    };
  return {
    page: details,
    problem: join(
      section("What happened", happened),
      section("What I expected", expected),
      section("Steps", steps),
    ),
  };
}

export function link(report: Report) {
  const [, template] = kinds[report.kind];
  const title = clean(report.title).trim();
  const empty = `${REPOSITORY}/issues/new?${new URLSearchParams({ template })}`;
  const filled = Object.entries(fields(report)).filter(([, value]) => value);
  const address = `${REPOSITORY}/issues/new?${new URLSearchParams([
    ["template", template],
    ...(title ? [["title", title]] : []),
    ...filled,
  ])}`;
  const long = address.length > LINK_LIMIT;
  return {
    long,
    address: long ? empty : address,
    text: join(title, ...filled.map(([key, value]) => `## ${key}\n${value}`)),
  };
}

export const OPEN = "finthesis:report";
export const openReport = () => dispatchEvent(new CustomEvent(OPEN));
