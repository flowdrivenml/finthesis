/** Pure package-name, requirement and version helpers. uv remains the authority. */

export function normalizeName(value: string): string {
  return value.replace(/[-_.]+/g, "-").toLowerCase();
}

/**
 * Split typed requirements without breaking version ranges: a comma or space
 * separates packages only when a package name (a letter) follows it.
 */
export function parseRequirements(text: string): string[] {
  return text
    .split(/\n|\s*,\s*(?=[A-Za-z])|\s+(?=[A-Za-z])/)
    .map((item) => item.trim().replace(/,$/, ""))
    .filter(Boolean);
}

export function requirementName(requirement: string): string {
  return normalizeName(/^[A-Za-z0-9._-]+/.exec(requirement.trim())?.[0] ?? "");
}

export type Pinning = { exact: boolean; requirement: string };

/** The saved requirement for exactly this distribution, never a prefix of it. */
export function savedRequirement(
  requested: readonly string[],
  name: string,
): Pinning | null {
  const requirement = requested.find(
    (item) => requirementName(item) === normalizeName(name),
  );
  return requirement
    ? { exact: /(^|[^=!<>~])==[^=*]+$/.test(requirement), requirement }
    : null;
}

/** What is already true of a package, or null when it is new. */
export function packageStatus(
  name: string,
  installed: ReadonlyMap<string, string>,
  managed: ReadonlySet<string>,
): string | null {
  const key = normalizeName(name);
  const version = installed.get(key);
  if (managed.has(key))
    return `Managed by FinThesis${version ? ` · ${version}` : ""}`;
  return version ? `Already installed · ${version}` : null;
}

const FAILURES: [RegExp, string][] = [
  [
    /no space left|disk quota/i,
    "Not enough disk space. Free some space and review again.",
  ],
  [
    /network connectivity is disabled|--offline|not (available|found) in the cache/i,
    "Not in the offline cache. Turn off Offline, or choose a cached version.",
  ],
  [
    /error sending request|failed to fetch|could not connect|dns error|timed out/i,
    "The package index could not be reached. Check the network, or use Offline.",
  ],
  [
    /was not found in the package registry|no versions of/i,
    "A package or version was not found. Check the name and version.",
  ],
  [
    /no (usable )?wheels|no matching (distribution|wheel)/i,
    "No ready-built package fits this Python and platform. Choose another version.",
  ],
  [
    /requires-python|requires python|python version/i,
    "A version does not support this Python. Choose a compatible version.",
  ],
  [
    /no solution found|unsatisfiable|conflict/i,
    "These requirements conflict. Change a version and review again.",
  ],
];

/**
 * A short explanation of a failed package review. Messages FinThesis wrote are
 * already plain; only resolver output needs classifying and folding away.
 */
export function explainFailure(message: string): {
  summary: string;
  detail: string | null;
} {
  if (!/\buv\b/i.test(message)) return { summary: message, detail: null };
  const known = FAILURES.find(([pattern]) => pattern.test(message));
  return {
    summary:
      known?.[1] ??
      "The package operation failed unexpectedly. See the details.",
    detail: message,
  };
}

export const RECENT_LIMIT = 8;

/** Most recent first, without repeats. Holds distribution names and nothing else. */
export function recentNames(
  stored: string | null,
  add: string[] = [],
): string[] {
  let previous: unknown;
  try {
    previous = JSON.parse(stored ?? "[]");
  } catch {
    previous = [];
  }
  const all = [...add, ...(Array.isArray(previous) ? previous : [])]
    .filter(
      (name) =>
        typeof name === "string" && /^[A-Za-z0-9._-]{1,128}$/.test(name),
    )
    .map(normalizeName);
  return [...new Set(all)].slice(0, RECENT_LIMIT);
}

/** Import names that differ from their distribution names. Suggestions only. */
export const IMPORT_ALIASES: Record<string, string> = {
  sklearn: "scikit-learn",
  cv2: "opencv-python",
  pil: "pillow",
  yaml: "PyYAML",
  bs4: "beautifulsoup4",
};

const VERSION =
  /^v?(?:(\d+)!)?(\d+(?:\.\d+)*)(?:[-_.]?(a|b|c|rc|alpha|beta|pre|preview)[-_.]?(\d*))?(?:-(\d+)|[-_.]?(?:post|rev|r)[-_.]?(\d*))?(?:[-_.]?dev[-_.]?(\d*))?(?:\+(.*))?$/i;

function versionKey(value: string): [number[], string] | null {
  const match = VERSION.exec(value.trim());
  if (!match) return null;
  const [, epoch, release, pre, preN, postA, postB, dev, local] = match;
  const parts = release.split(".").map(Number);
  while (parts.length < 6) parts.push(0);
  const post = postA ?? postB;
  const stage = pre
    ? ({ a: 1, alpha: 1, b: 2, beta: 2 }[pre.toLowerCase()] ?? 3)
    : dev !== undefined && post === undefined
      ? 0
      : 4;
  return [
    [
      Number(epoch ?? 0),
      ...parts.slice(0, 6),
      stage,
      Number(preN || 0),
      post === undefined ? -1 : Number(post || 0),
      dev === undefined ? Number.MAX_SAFE_INTEGER : Number(dev || 0),
    ],
    local ?? "",
  ];
}

/** PEP 440 ordering; unparsable versions sort first, by text. */
export function compareVersions(a: string, b: string): number {
  const left = versionKey(a);
  const right = versionKey(b);
  if (!left || !right)
    return left ? 1 : right ? -1 : a.localeCompare(b, undefined);
  for (let i = 0; i < left[0].length; i++)
    if (left[0][i] !== right[0][i]) return left[0][i] < right[0][i] ? -1 : 1;
  return left[1].localeCompare(right[1], undefined, { numeric: true });
}

export function formatSize(bytes?: number | null): string {
  if (bytes == null || bytes <= 0) return "—";
  const units = ["B", "KiB", "MiB", "GiB"];
  const unit = Math.min(3, Math.floor(Math.log(bytes) / Math.log(1024)));
  return (bytes / 1024 ** unit).toFixed(unit ? 1 : 0) + " " + units[unit];
}
