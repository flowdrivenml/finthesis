import { useState } from "react";
import { Search } from "lucide-react";
import type { components } from "./schema";
import {
  compareVersions,
  formatSize,
  normalizeName,
  savedRequirement,
} from "./packages";
import type { Pending } from "./PackageManager";

type Schema = components["schemas"];
type Item = Schema["Package"];
type Column = "name" | "version" | "size" | "management";

export function management(p: Item): "Protected" | "User" | "Dependency" {
  return p.protected ? "Protected" : p.direct ? "User" : "Dependency";
}

function compare(column: Column, a: Item, b: Item): number {
  if (column === "version") return compareVersions(a.version, b.version);
  if (column === "size") return (a.size ?? -1) - (b.size ?? -1);
  if (column === "management")
    return management(a).localeCompare(management(b));
  return 0;
}

export function InstalledPackages({
  packages,
  updates,
  requested,
  editable,
  select,
}: {
  packages: Item[];
  updates: Schema["Update"][];
  requested: string[];
  editable: boolean;
  select: (item: Pending) => void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [category, setCategory] = useState("all");
  const [sort, setSort] = useState<{ column: Column; up: boolean }>({
    column: "name",
    up: true,
  });
  const next = new Map(
    updates.map((u) => [normalizeName(u.name), u.latest_version]),
  );
  const categories = [...new Set(packages.map((p) => p.category))].sort();
  const total = packages.reduce((sum, p) => sum + (p.size ?? 0), 0);
  const matches = (p: Item) =>
    (category === "all" || p.category === category) &&
    p.name.toLowerCase().includes(query.trim().toLowerCase()) &&
    (filter === "all" ||
      (filter === "user" && management(p) === "User") ||
      (filter === "direct" && p.direct) ||
      (filter === "dependency" && management(p) === "Dependency") ||
      (filter === "protected" && p.protected) ||
      (filter === "updates" && next.has(normalizeName(p.name))));
  const rows = packages
    .filter(matches)
    .sort(
      (a, b) =>
        (sort.up ? 1 : -1) * compare(sort.column, a, b) ||
        (sort.column === "name" && !sort.up ? -1 : 1) *
          a.name.localeCompare(b.name),
    );
  const header = (column: Column, label: string) => (
    <th
      aria-sort={
        sort.column === column
          ? sort.up
            ? "ascending"
            : "descending"
          : undefined
      }
    >
      <button
        type="button"
        className="env-sort"
        onClick={() =>
          setSort({
            column,
            up: sort.column === column ? !sort.up : column !== "size",
          })
        }
      >
        {label} {sort.column === column ? (sort.up ? "▲" : "▼") : ""}
      </button>
    </th>
  );
  const link = (name: string, i: number) => (
    <span key={name}>
      {i > 0 && ", "}
      <button type="button" className="env-link" onClick={() => setQuery(name)}>
        {name}
      </button>
    </span>
  );
  const change = (p: Item, requirement: string, upgrade: boolean) =>
    select({ name: normalizeName(p.name), requirement, upgrade });
  return (
    <>
      <div className="row env-summary">
        <span>{packages.length} packages</span>
        <span>{formatSize(total)} installed</span>
        <span>
          {packages.filter((p) => management(p) === "User").length}{" "}
          user-installed
        </span>
        <span>{packages.filter((p) => p.protected).length} managed</span>
        <details>
          <summary>Largest packages and categories</summary>
          <ul>
            {[...packages]
              .sort((a, b) => (b.size ?? 0) - (a.size ?? 0))
              .slice(0, 5)
              .map((p) => (
                <li key={p.name}>
                  {p.name} · {formatSize(p.size)}
                </li>
              ))}
          </ul>
          <ul>
            {categories.map((name) => (
              <li key={name}>
                {name} ·{" "}
                {formatSize(
                  packages
                    .filter((p) => p.category === name)
                    .reduce((sum, p) => sum + (p.size ?? 0), 0),
                )}
              </li>
            ))}
          </ul>
        </details>
      </div>
      <div className="between">
        <h3>Installed packages</h3>
        <div className="row">
          <select
            aria-label="Management filter"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="all">All management</option>
            <option value="user">User-installed</option>
            <option value="direct">Direct requirements</option>
            <option value="dependency">Transitive dependencies</option>
            <option value="protected">Protected</option>
            <option value="updates">Updates available</option>
          </select>
          <select
            aria-label="Category filter"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="all">All categories</option>
            {categories.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
          <label className="row">
            <Search />
            <input
              aria-label="Search installed packages"
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find a package"
            />
          </label>
        </div>
      </div>
      <div className="table-wrap">
        {rows.length === 0 ? (
          <p className="muted">No matching packages.</p>
        ) : (
          <table>
            <thead>
              <tr>
                {header("name", "Package")}
                {header("version", "Version")}
                {header("size", "Installed size")}
                {header("management", "Management")}
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.name}>
                  <td>
                    <details>
                      <summary>
                        <strong>{p.name}</strong>{" "}
                        <span className="muted">{p.category}</span>
                      </summary>
                      <div className="stack env-expanded">
                        {p.summary && <p>{p.summary}</p>}
                        <p className="muted">
                          {p.managed_reason ?? p.explanation}
                        </p>
                        {p.homepage && /^https?:\/\//.test(p.homepage) && (
                          <a href={p.homepage} target="_blank" rel="noreferrer">
                            Project page ↗
                          </a>
                        )}
                        <p>
                          <strong>Dependencies:</strong>{" "}
                          {p.dependencies?.length
                            ? p.dependencies.map(link)
                            : "None"}
                        </p>
                        {!!p.dependents?.length && (
                          <p>
                            <strong>Required by:</strong>{" "}
                            {p.dependents.map(link)}
                          </p>
                        )}
                      </div>
                    </details>
                  </td>
                  <td className="mono">
                    {p.version}
                    {next.has(normalizeName(p.name)) && (
                      <span className="env-ready">
                        {" "}
                        → {next.get(normalizeName(p.name))}
                      </span>
                    )}
                  </td>
                  <td className="mono">{formatSize(p.size)}</td>
                  <td
                    className={management(p) === "User" ? "env-ready" : "muted"}
                  >
                    {management(p)}
                  </td>
                  <td>
                    {editable && management(p) === "User" ? (
                      <div className="row">
                        {savedRequirement(requested, p.name)?.exact ? (
                          <button
                            onClick={() =>
                              change(
                                p,
                                savedRequirement(requested, p.name)!
                                  .requirement,
                                false,
                              )
                            }
                          >
                            Change pin
                          </button>
                        ) : (
                          <>
                            <button
                              title="Newest version within the saved requirement"
                              onClick={() =>
                                change(
                                  p,
                                  savedRequirement(requested, p.name)
                                    ?.requirement ?? p.name,
                                  true,
                                )
                              }
                            >
                              Update
                            </button>
                            <button
                              onClick={() =>
                                change(p, `${p.name}==${p.version}`, false)
                              }
                            >
                              Pin
                            </button>
                          </>
                        )}
                        <button
                          className="danger"
                          onClick={() =>
                            select({
                              name: normalizeName(p.name),
                              requirement: p.name,
                              remove: true,
                            })
                          }
                        >
                          Remove
                        </button>
                      </div>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
