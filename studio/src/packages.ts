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
