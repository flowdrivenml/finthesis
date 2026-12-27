/** Pure Discover helpers: URL state, labels and formatting. */
import type { components } from "../schema";

export type Schema = components["schemas"];
export type Card = Schema["Card"];
export type Filters = Schema["Filters"];
export type Overview = Schema["Overview"];
export type Category = Schema["CategorySummary"];
export type Sort = NonNullable<Filters["sort"]>;
export type Facet =
  | "specializations"
  | "categories"
  | "languages"
  | "types"
  | "ecosystems"
  | "licenses"
  | "status"
  | "packages";

export const emptyFilters = (): Required<Filters> => ({
  q: "",
  emerging: false,
  learn: false,
  specializations: [],
  categories: [],
  category_mode: "any",
  languages: [],
  types: [],
  ecosystems: [],
  licenses: [],
  status: [],
  packages: [],
  min_stars: 0,
  updated_within: 0,
  sort: null,
});

const LISTS: Record<Facet, string> = {
  specializations: "for",
  categories: "category",
  languages: "language",
  types: "type",
  ecosystems: "ecosystem",
  licenses: "license",
  status: "status",
  packages: "package",
};

export function toParams(filters: Filters, page = 1): string {
  const params = new URLSearchParams();
  if (filters.q) params.set("q", filters.q);
  for (const [field, key] of Object.entries(LISTS))
    for (const value of filters[field as Facet] ?? [])
      params.append(key, value);
  if (filters.category_mode === "all") params.set("match", "all");
  if (filters.min_stars) params.set("stars", String(filters.min_stars));
  if (filters.updated_within)
    params.set("updated", String(filters.updated_within));
  if (filters.sort) params.set("sort", filters.sort);
  if (page > 1) params.set("page", String(page));
  const text = params.toString();
  return text ? "?" + text : "";
}

const count = (value: string | null, limit: number) =>
  Math.min(limit, Math.max(0, Math.trunc(Number(value) || 0)));

export function fromParams(search: string): {
  filters: Required<Filters>;
  page: number;
} {
  const params = new URLSearchParams(search);
  const filters = emptyFilters();
  filters.q = (params.get("q") ?? "").slice(0, 200);
  for (const [field, key] of Object.entries(LISTS)) {
    const values = params.getAll(key).filter((v) => {
      const allowed = VALUES[field as Facet];
      return !allowed || v in allowed;
    });
    (filters as unknown as Record<string, string[]>)[field] = values;
  }
  filters.category_mode = params.get("match") === "all" ? "all" : "any";
  filters.min_stars = count(params.get("stars"), 10_000_000);
  filters.updated_within = count(params.get("updated"), 3650);
  const sort = params.get("sort");
  filters.sort = sort && sort in SORTS ? (sort as Sort) : null;
  return { filters, page: count(params.get("page"), 10_000) || 1 };
}

export const SORTS: Record<Sort, string> = {
  relevance: "Search relevance",
  fit: "Best fit",
  stars: "Most stars",
  forks: "Most forks",
  updated: "Recently updated",
  created: "Recently created",
  discovered: "Recently discovered",
  release: "Latest release",
  name: "Alphabetical",
  trending7: "Trending · 7 days",
  trending30: "Trending · 30 days",
  growth: "Fastest growing",
};

export const PACKAGE_STATES = {
  installed: "Installed",
  update: "Update available",
  managed: "Managed by FinThesis",
  available: "Available to install",
  incompatible: "Incompatible",
  unknown: "Compatibility unknown",
  repository: "GitHub only",
  unchecked: "Package not checked",
} as const;

export const TYPES = {
  library: "Library",
  framework: "Framework",
  application: "Application",
  dataset: "Dataset",
  notebook: "Notebook",
  educational: "Educational",
  research: "Research implementation",
  "curated-list": "Curated list",
  unknown: "Unknown",
} as const;

export const STATUSES = {
  recent: "Updated in 90 days",
  new: "Created this year",
  active: "Not archived",
  archived: "Archived",
  original: "Original repository",
  fork: "Fork",
} as const;

const VALUES: Partial<Record<Facet, Record<string, string>>> = {
  packages: PACKAGE_STATES,
  types: TYPES,
  status: STATUSES,
};

export function facetLabel(
  facet: Facet,
  value: string,
  categories: ReadonlyMap<string, string>,
  specializations: ReadonlyMap<string, string> = new Map(),
): string {
  if (facet === "categories") return categories.get(value) ?? value;
  if (facet === "specializations") return specializations.get(value) ?? value;
  return VALUES[facet]?.[value] ?? value;
}

export type Chip = { key: string; label: string; remove: Required<Filters> };

/** Every active condition, each with the filters that remain without it. */
export function chips(
  filters: Required<Filters>,
  categories: ReadonlyMap<string, string>,
  specializations: ReadonlyMap<string, string> = new Map(),
): Chip[] {
  const result: Chip[] = [];
  if (filters.q)
    result.push({
      key: "q",
      label: `“${filters.q}”`,
      remove: { ...filters, q: "" },
    });
  for (const facet of Object.keys(LISTS) as Facet[])
    for (const value of filters[facet] as string[])
      result.push({
        key: facet + value,
        label: facetLabel(facet, value, categories, specializations),
        remove: {
          ...filters,
          [facet]: (filters[facet] as string[]).filter((v) => v !== value),
        },
      });
  if (filters.min_stars)
    result.push({
      key: "stars",
      label: `${compact(filters.min_stars)}+ stars`,
      remove: { ...filters, min_stars: 0 },
    });
  if (filters.updated_within)
    result.push({
      key: "updated",
      label: `Updated within ${filters.updated_within} days`,
      remove: { ...filters, updated_within: 0 },
    });
  return result;
}

export function toggle<T>(values: readonly T[] | undefined, value: T): T[] {
  const list = values ?? [];
  return list.includes(value)
    ? list.filter((item) => item !== value)
    : [...list, value];
}

export function compact(value: number): string {
  return new Intl.NumberFormat("en", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

export const precise = (value: number) =>
  new Intl.NumberFormat("en").format(value);

export function ago(
  value: string | number | null | undefined,
  now = Date.now(),
): string {
  if (value == null) return "Unknown";
  const then =
    typeof value === "number" ? value * 1000 : new Date(value).getTime();
  if (Number.isNaN(then)) return "Unknown";
  const seconds = Math.max(0, (now - then) / 1000);
  if (seconds < 60) return "just now";
  const units: [number, string][] = [
    [31_536_000, "y"],
    [2_592_000, "mo"],
    [86_400, "d"],
    [3_600, "h"],
    [60, "min"],
  ];
  const [size, label] = units.find(([size]) => seconds >= size)!;
  return Math.floor(seconds / size) + label + " ago";
}

/** Unknown growth is not zero growth. */
export function growth(value: number | null | undefined): string {
  if (value == null) return "—";
  return (value > 0 ? "+" : value < 0 ? "−" : "±") + compact(Math.abs(value));
}

export const LANGUAGE_COLORS: Record<string, string> = {
  Python: "#4f8fd1",
  Rust: "#d98b5f",
  "C++": "#f06292",
  C: "#8a93a6",
  Julia: "#a67ad6",
  R: "#4aa3df",
  Java: "#c8873a",
  JavaScript: "#e8cf4f",
  TypeScript: "#4d9de0",
  "Jupyter Notebook": "#f08a3c",
  "C#": "#5fb36a",
  Go: "#3fc1d6",
};

export const describeError = (error: unknown) =>
  error instanceof Error ? error.message : String(error);

/** Conditions a page owns: sent with every query, never shown or cleared. */
export type Fixed = {
  specializations?: string[];
  categories?: string[];
  emerging?: boolean;
  learn?: boolean;
};

/** No category has this id, so asking for it finds nothing. */
const NOTHING = "none-of-these";

/** The reader's filters inside the page's conditions. It never broadens. */
export function within(
  filters: Required<Filters>,
  fixed: Fixed | undefined,
): Required<Filters> {
  if (!fixed) return filters;
  const next = {
    ...filters,
    emerging: fixed.emerging ?? filters.emerging,
    learn: fixed.learn ?? filters.learn,
    specializations: fixed.specializations ?? filters.specializations,
  };
  const own = fixed.categories;
  if (!own) return next;
  const chosen = filters.categories;
  if (!chosen.length) return { ...next, categories: own, category_mode: "any" };
  const shared = chosen.filter((id) => own.includes(id));
  const impossible =
    !shared.length ||
    (filters.category_mode === "all" && shared.length < chosen.length);
  return { ...next, categories: impossible ? [NOTHING] : shared };
}

export const slug = (name: string) =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");

export const specializationPath = (id: string) => "/discover/for/" + id;

/** Items under their group, both in the order they arrive. */
export function grouped<T extends { group: string }>(
  items: readonly T[],
): [string, T[]][] {
  const found = new Map<string, T[]>();
  for (const item of items)
    found.set(item.group, [...(found.get(item.group) ?? []), item]);
  return [...found];
}
