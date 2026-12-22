import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Boxes,
  CheckCircle,
  Copy,
  Download,
  LockKeyhole,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./Environments.css";

type Schema = components["schemas"];
type Runtime = Schema["EnvironmentSummary"];
type Snapshot = NonNullable<Schema["EnvironmentDetails"]["lock"]>;
type Draft = { lock?: Snapshot; source?: string };
const root = "/environments";
const standard = "standard";
function count(items: number, label: string) {
  return items + " " + label + (items === 1 ? "" : "s");
}
const key = ["environments"];

export function useEnvironments() {
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api<Runtime[]>(root, signal),
    staleTime: 5000,
    refetchInterval: 10000,
  });
}

export function EnvironmentSelect({
  value,
  onChange,
  inherit = false,
  label = "Python environment",
}: {
  value: string;
  onChange: (id: string) => void;
  inherit?: boolean;
  label?: string;
}) {
  const { data, error } = useEnvironments();
  return (
    <label className="env-select">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {inherit && <option value="">Project default</option>}
        {!data && <option value={standard}>Standard research</option>}
        {value && data && !data.some((x) => x.id === value) && (
          <option value={value} disabled>
            Unavailable environment
          </option>
        )}
        {data?.map((x) => (
          <option key={x.id} value={x.id} disabled={x.available === false}>
            {x.name} · Python {x.python}
            {x.available === false ? " · unavailable" : ""}
          </option>
        ))}
      </select>
      {error && <span role="alert">{error.message}</span>}
    </label>
  );
}

function useProgress(busy: boolean) {
  return useQuery({
    queryKey: ["uv-stage"],
    queryFn: ({ signal }) => api<string | null>(root + "/progress", signal),
    refetchInterval: busy ? 500 : 5000,
  });
}

function parsePackages(text: string) {
  return text.split(/[\s,]+/).filter(Boolean);
}

function Create({
  draft,
  finish,
}: {
  draft: Draft;
  finish: (id?: string) => void;
}) {
  const [name, setName] = useState("");
  const [python, setPython] = useState("3.13");
  const [lock, setLock] = useState(draft.lock);
  const [packages, setPackages] = useState("");
  const [offline, setOffline] = useState(false);
  const [issue, warn] = useState("");
  const client = useQueryClient();
  const create = useMutation({
    mutationFn: () =>
      post<{ id: string }>(root + "/create", {
        name,
        python,
        packages: lock ? [] : parsePackages(packages),
        lock,
        offline,
      }),
    onSuccess: async ({ id }) => {
      await client.invalidateQueries({ queryKey: key });
      finish(id);
    },
  });
  const progress = useProgress(create.isPending);
  async function read(file?: File) {
    warn("");
    setLock(undefined);
    if (!file) return;
    try {
      if (file.size > 1024 * 1024) throw Error();
      const parsed: unknown = JSON.parse(await file.text());
      if (
        !parsed ||
        typeof parsed !== "object" ||
        !("python" in parsed) ||
        typeof parsed.python !== "string" ||
        !("packages" in parsed) ||
        !Array.isArray(parsed.packages) ||
        !("requested" in parsed) ||
        !Array.isArray(parsed.requested)
      )
        throw Error();
      setLock(parsed as Snapshot);
    } catch {
      warn("Choose a FinThesis environment lock up to 1 MiB.");
    }
  }
  return (
    <form
      className="panel pad stack env-create"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <h2>{draft.source ? "Duplicate " + draft.source : "New environment"}</h2>
      <p className="muted">
        Each environment includes FinThesis, marimo, JupyterLab, Polars and the
        managed language tools.
      </p>
      <fieldset disabled={create.isPending} className="stack">
        <div className="env-grid">
          <label>
            Environment name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={64}
              pattern="[A-Za-z0-9][A-Za-z0-9_\-]*"
              placeholder="signals"
            />
          </label>
          <label>
            Python version
            <select
              value={lock?.python ?? python}
              disabled={!!lock}
              onChange={(e) => setPython(e.target.value)}
            >
              {["3.12", "3.13", "3.14"].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
        </div>
        {!lock && (
          <div className="stack">
            <label>Research preset</label>
            <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
              {[
                { label: "Standard", pkgs: "" },
                { label: "Data analysis", pkgs: "polars pandas pyarrow duckdb numpy" },
                { label: "Statistics", pkgs: "numpy scipy statsmodels arch" },
                { label: "Machine learning", pkgs: "scikit-learn xgboost lightgbm optuna" },
                { label: "Deep learning", pkgs: "torch torchvision" },
              ].map((p) => (
                <button
                  key={p.label}
                  type="button"
                  onClick={() => setPackages(p.pkgs)}
                  style={{ fontSize: "12px", padding: "4px 8px" }}
                >
                  {p.label}
                </button>
              ))}
            </div>
            <label>
              Additional packages
              <input
                value={packages}
                onChange={(e) => setPackages(e.target.value)}
                placeholder="Package names or exact pins, separated by spaces"
              />
            </label>
          </div>
        )}
        {!draft.source && (
          <label>
            Restore from a lock (optional)
            <input
              type="file"
              accept=".json,.lock"
              onChange={(e) => void read(e.target.files?.[0])}
            />
          </label>
        )}
        {lock && (
          <p>
            {lock.packages.length} pinned packages · Python {lock.python}
          </p>
        )}
        <label className="row">
          <input
            type="checkbox"
            checked={offline}
            onChange={(e) => setOffline(e.target.checked)}
          />
          Use only cached packages and Python installations
        </label>
        <div className="row">
          <button className="primary" disabled={!!issue}>
            {draft.source
              ? "Duplicate environment"
              : lock
                ? "Restore environment"
                : "Create environment"}
          </button>
          <button type="button" onClick={() => finish()}>
            Cancel
          </button>
        </div>
      </fieldset>
      {create.isPending && (
        <p role="status">{progress.data || "Building environment…"}</p>
      )}
      {(create.error || issue) && (
        <p role="alert">{issue || create.error?.message}</p>
      )}
    </form>
  );
}

function exportLock(item: Runtime, lock: Snapshot) {
  const file = new Blob([JSON.stringify(lock, null, 2) + "\n"], {
    type: "application/json",
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = item.name + ".lock.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Bindings({
  workspace,
  item,
  notebooks,
}: {
  workspace: Workspace;
  item: Runtime;
  notebooks: string[];
}) {
  const [project, setProject] = useState(workspace.project);
  const [notebook, setNotebook] = useState("");
  const target = workspace.projects.find((p) => p.id === project);
  const client = useQueryClient();
  const assign = useMutation({
    mutationFn: () =>
      post(root + "/assign", {
        project,
        environment: item.id,
        notebook: notebook.replace(/^notebooks\//, "") || null,
      }),
    onSuccess: () => client.invalidateQueries(),
  });
  return (
    <details className="env-links">
      <summary>
        Assignments · {count(item.projects?.length ?? 0, "project")} ·{" "}
        {count(notebooks.length, "notebook")}
      </summary>
      <p>Project defaults · {item.projects?.join(", ") || "None"}</p>
      <p>Notebook overrides · {item.overrides?.join(", ") || "None"}</p>
      {notebooks.length > 0 && (
        <p>Uses this environment · {notebooks.join(", ")}</p>
      )}
      {workspace.projects.length > 0 ? (
        <div className="row">
          <label>
            Assign to project
            <select
              value={project}
              onChange={(e) => {
                setProject(e.target.value);
                setNotebook("");
                assign.reset();
              }}
            >
              <option value="">Select a project</option>
              {workspace.projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          {target && (
            <label>
              Scope
              <select
                value={notebook}
                onChange={(e) => {
                  setNotebook(e.target.value);
                  assign.reset();
                }}
              >
                <option value="">Project default</option>
                {target.notebooks.map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </label>
          )}
          <button
            disabled={!target || assign.isPending || item.available === false}
            onClick={() => assign.mutate()}
          >
            Assign environment
          </button>
        </div>
      ) : (
        <button onClick={() => workspace.navigate("/projects")}>
          Create a project
        </button>
      )}
      <p className="muted">
        An open session keeps its interpreter. Save your changes and restart to
        apply a new assignment.
      </p>
      {assign.error && <p role="alert">{assign.error.message}</p>}
      {assign.isSuccess && (
        <p role="status">Saved assignment to {item.name}.</p>
      )}
    </details>
  );
}

function Detail({
  workspace,
  item,
  duplicate,
  removed,
}: {
  workspace: Workspace;
  item: Runtime;
  duplicate: (draft: Draft) => void;
  removed: () => void;
}) {
  const path = root + "/" + item.id;
  const client = useQueryClient();
  const [query, filter] = useState("");
  const [packages, setPackages] = useState("");
  const [confirm, setConfirm] = useState("");
  const [offline, setOffline] = useState(false);
  const detail = useQuery({
    queryKey: [...key, item.id],
    queryFn: ({ signal }) => api<Schema["EnvironmentDetails"]>(path, signal),
  });
  const data = detail.data;
  const updates = useMutation({
    mutationFn: () => post<Schema["Update"][]>(path + "/updates"),
  });
  const change = useMutation({
    mutationFn: ({
      action,
      names,
    }: {
      action: "install" | "update" | "remove";
      names: string[];
    }) => post(path + "/packages/" + action, { packages: names, offline }),
    onSuccess: async () => {
      setPackages("");
      updates.reset();
      await client.invalidateQueries({ queryKey: key });
    },
  });
  const progress = useProgress(change.isPending);
  const remove = useMutation({
    mutationFn: () => post(path + "/delete", { confirm }),
    onSuccess: async () => {
      removed();
      await client.invalidateQueries({ queryKey: key });
    },
  });
  const busy = change.isPending || remove.isPending;
  const _parsedNames = parsePackages(packages);
  void _parsedNames;
  const blocked = busy || !!item.active?.length;
  const [sortBy, setSortBy] = useState<"name" | "version" | "size" | "management">("name");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [managementFilter, setManagementFilter] = useState<string>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  void setManagementFilter;
  void setCategoryFilter;

  function formatSize(bytes?: number | null) {
    if (bytes == null || bytes <= 0) return "—";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KiB";
    if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MiB";
    return (bytes / (1024 * 1024 * 1024)).toFixed(1) + " GiB";
  }

  const categories = Array.from(new Set(data?.packages.map((p) => p.category || "Other"))).sort();
  const _userCount = data?.packages.filter((p) => p.direct).length ?? 0;
  const _totalDiskUsage = data?.packages.reduce((acc, p) => acc + (p.size ?? 0), 0) ?? 0;
  const _largestPackages = [...(data?.packages || [])].sort((a, b) => (b.size ?? 0) - (a.size ?? 0)).slice(0, 3);
  const _categorySizes = categories.map((cat) => {
    const pkgs = data?.packages.filter((p) => (p.category || "Other") === cat) || [];
    const size = pkgs.reduce((acc, p) => acc + (p.size ?? 0), 0);
    return { category: cat, count: pkgs.length, size };
  });
  void _userCount;
  void _totalDiskUsage;
  void _largestPackages;
  void _categorySizes;

  const filtered = data?.packages.filter((p) => {
    const matchesQuery = p.name.toLowerCase().includes(query.trim().toLowerCase());
    if (!matchesQuery) return false;
    if (managementFilter === "user" && !p.direct) return false;
    if (managementFilter === "dependency" && p.direct) return false;
    if (managementFilter === "protected" && item.id !== standard) return false;
    if (managementFilter === "updates" && !updates.data?.some((u) => u.name === p.name)) return false;
    if (categoryFilter !== "all" && (p.category || "Other") !== categoryFilter) return false;
    return true;
  }) || [];

  const rows = [...filtered].sort((a, b) => {
    let cmp = 0;
    if (sortBy === "name") {
      cmp = a.name.localeCompare(b.name);
    } else if (sortBy === "version") {
      cmp = a.version.localeCompare(b.version, undefined, { numeric: true });
    } else if (sortBy === "size") {
      const sa = a.size ?? -1;
      const sb = b.size ?? -1;
      if (sa === -1 && sb === -1) cmp = a.name.localeCompare(b.name);
      else if (sa === -1) cmp = 1;
      else if (sb === -1) cmp = -1;
      else cmp = sa - sb;
    } else if (sortBy === "management") {
      const ma = a.direct ? "User" : (item.id === standard ? "Protected" : "Dependency");
      const mb = b.direct ? "User" : (item.id === standard ? "Protected" : "Dependency");
      cmp = ma.localeCompare(mb) || a.name.localeCompare(b.name);
    }
    return sortDir === "asc" ? cmp : -cmp;
  });

  function toggleSort(col: "name" | "version" | "size" | "management") {
    if (sortBy === col) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortBy(col);
      setSortDir(col === "size" ? "desc" : "asc");
    }
  }
  return (
    <section className="panel pad stack env-detail">
      <div className="between">
        <h2 className="row">
          {item.name}
          {item.id === standard && <LockKeyhole aria-label="Protected" />}
        </h2>
        {data?.lock && (
          <div className="row">
            <button
              onClick={() => duplicate({ lock: data.lock!, source: item.name })}
            >
              <Copy />
              Duplicate
            </button>
            <button onClick={() => exportLock(item, data.lock!)}>
              <Download />
              Export lock
            </button>
          </div>
        )}
      </div>
      <div className="row env-meta">
        <span>Python {item.python}</span>
        <span>{data?.packages.length ?? item.count} packages</span>
        {item.size > 0 && <span>{Math.ceil(item.size / 1048576)} MiB</span>}
        <span>
          Modified {new Date(item.modified * 1000).toLocaleDateString()}
        </span>
        {data && !data.problem && (
          <span className="row env-ready">
            <CheckCircle />
            Dependencies verified
          </span>
        )}
      </div>
      {item.id === standard && (
        <p className="muted">
          Protected installation. Create an isolated environment to install
          research packages.
        </p>
      )}
      {!!item.active?.length && (
        <p>
          Active sessions · {item.active.join(", ")}. Save your work and stop
          these sessions before changing packages.
        </p>
      )}
      <Bindings
        workspace={workspace}
        item={item}
        notebooks={data?.notebooks ?? []}
      />
      {item.id !== standard && data && (
        <form
          className="env-install stack"
          onSubmit={(e) => {
            e.preventDefault();
            change.mutate({
              action: "install",
              names: parsePackages(packages),
            });
          }}
        >
          <div className="row">
            <input
              aria-label="Package names"
              value={packages}
              onChange={(e) => setPackages(e.target.value)}
              placeholder="Name or package==version"
            />
            <button className="primary" disabled={blocked || !packages.trim()}>
              Install packages
            </button>
          </div>
          <div className="between">
            <label className="row">
              <input
                type="checkbox"
                checked={offline}
                onChange={(e) => setOffline(e.target.checked)}
              />
              Offline
            </label>
            {data.lock?.requested.length ? (
              <button
                type="button"
                disabled={offline || busy || updates.isPending}
                onClick={() => updates.mutate()}
              >
                {updates.isPending ? "Checking…" : "Check for updates"}
              </button>
            ) : null}
          </div>
          <small className="muted">
            Install trusted PyPI wheels only. The locked toolchain is protected.
            Updating an added package releases its exact pin.
          </small>
        </form>
      )}
      {change.isPending && (
        <p role="status">{progress.data || "Resolving dependencies…"}</p>
      )}
      {change.isSuccess && (
        <p role="status">
          Verified package changes · {change.variables.action}{" "}
          {change.variables.names.join(", ")}
        </p>
      )}
      {updates.isSuccess && (
        <p role="status">
          {updates.data.length} available updates for added packages.
        </p>
      )}
      {[detail.error, change.error, updates.error, remove.error].map(
        (e, i) =>
          e && (
            <p role="alert" key={i}>
              {e.message}
            </p>
          ),
      )}
      {data?.problem && <p role="alert">{data.problem}</p>}
      {detail.isPending && <p role="status">Inspecting dependencies…</p>}
      {rows && (
        <>
          <div className="between">
            <h3>Installed packages</h3>
            <label className="row">
              <Search />
              <input
                aria-label="Search installed packages"
                type="search"
                value={query}
                onChange={(e) => filter(e.target.value)}
                placeholder="Find a package"
              />
            </label>
          </div>
          <div className="table-wrap">
            {rows.length === 0 ? (
              <p className="muted">No matching packages.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th onClick={() => toggleSort("name")} style={{ cursor: "pointer" }}>
                      Package {sortBy === "name" ? (sortDir === "asc" ? "▲" : "▼") : ""}
                    </th>
                    <th onClick={() => toggleSort("version")} style={{ cursor: "pointer" }}>
                      Version {sortBy === "version" ? (sortDir === "asc" ? "▲" : "▼") : ""}
                    </th>
                    <th onClick={() => toggleSort("size")} style={{ cursor: "pointer" }}>
                      Installed size {sortBy === "size" ? (sortDir === "asc" ? "▲" : "▼") : ""}
                    </th>
                    <th onClick={() => toggleSort("management")} style={{ cursor: "pointer" }}>
                      Management {sortBy === "management" ? (sortDir === "asc" ? "▲" : "▼") : ""}
                    </th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => {
                    const next = updates.data?.find((x) => x.name === p.name);
                    return (
                      <tr key={p.name}>
                        <td>
                          <details>
                            <summary>
                              <strong>{p.name}</strong>{" "}
                              <span className="muted">({p.category})</span>
                            </summary>
                            <div className="stack" style={{ padding: "8px 0", fontSize: "13px" }}>
                              {p.summary && <p>{p.summary}</p>}
                              <p className="muted">{p.explanation}</p>
                              {p.homepage && (
                                <p>
                                  <a href={p.homepage} target="_blank" rel="noreferrer">
                                    Official documentation ↗
                                  </a>
                                </p>
                              )}
                              <p>
                                <strong>Dependencies:</strong>{" "}
                                {p.dependencies.length > 0 ? (
                                  p.dependencies.map((dep, idx) => (
                                    <span key={dep}>
                                      <button
                                        type="button"
                                        style={{ background: "none", border: "none", color: "var(--cyan)", cursor: "pointer", padding: 0, textDecoration: "underline" }}
                                        onClick={() => filter(dep)}
                                      >
                                        {dep}
                                      </button>
                                      {idx < p.dependencies.length - 1 ? ", " : ""}
                                    </span>
                                  ))
                                ) : (
                                  <span className="muted">None</span>
                                )}
                              </p>
                              {p.dependents.length > 0 && (
                                <p>
                                  <strong>Required by:</strong>{" "}
                                  {p.dependents.map((d, idx) => (
                                    <span key={d}>
                                      <button
                                        type="button"
                                        style={{ background: "none", border: "none", color: "var(--cyan)", cursor: "pointer", padding: 0, textDecoration: "underline" }}
                                        onClick={() => filter(d)}
                                      >
                                        {d}
                                      </button>
                                      {idx < p.dependents.length - 1 ? ", " : ""}
                                    </span>
                                  ))}
                                </p>
                              )}
                            </div>
                          </details>
                        </td>
                        <td className="mono">
                          {p.version}
                          {next && (
                            <span className="env-ready">
                              {" "}
                              → {next.latest_version}
                            </span>
                          )}
                        </td>
                        <td className="mono">
                          {formatSize(p.size)}
                        </td>
                        <td>
                          {p.direct ? (
                            <span className="env-ready">User</span>
                          ) : (
                            <span className="muted">
                              {item.id === standard
                                ? "Protected"
                                : "Dependency"}
                            </span>
                          )}
                        </td>
                        <td>
                          {p.direct ? (
                            <div className="row">
                              <button
                                disabled={blocked}
                                onClick={() =>
                                  change.mutate({
                                    action: "update",
                                    names: [p.name],
                                  })
                                }
                              >
                                Update
                              </button>
                              <button
                                className="danger"
                                disabled={blocked}
                                onClick={() =>
                                  change.mutate({
                                    action: "remove",
                                    names: [p.name],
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
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
      {item.id !== standard && (
        <details className="env-links">
          <summary className="danger">Delete environment</summary>
          <p>
            Reassign projects and notebooks first. Type{" "}
            <strong>{item.name}</strong> to remove this environment and its
            installed packages.
          </p>
          <div className="row">
            <input
              aria-label="Confirm environment name"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
            <button
              className="danger"
              disabled={blocked || confirm !== item.name}
              onClick={() => remove.mutate()}
            >
              <Trash2 />
              Delete {item.name}
            </button>
          </div>
        </details>
      )}
    </section>
  );
}

export default function Environments(workspace: Workspace) {
  const query = useEnvironments();
  const [selected, choose] = useState(standard);
  const [draft, setDraft] = useState<Draft>();
  const item = query.data?.find((x) => x.id === selected) ?? query.data?.[0];
  return (
    <div className="stack env-page">
      <div className="between">
        <h1>Environments</h1>
        <button className="primary" onClick={() => setDraft({})}>
          <Plus />
          New environment
        </button>
      </div>
      {query.error && <p role="alert">{query.error.message}</p>}
      {query.isPending && <p role="status">Finding interpreters…</p>}
      <div className="env-layout">
        <div role="group" className="env-list" aria-label="Python environments">
          {query.data?.map((x) => (
            <button
              key={x.id}
              aria-pressed={x.id === item?.id && !draft}
              onClick={() => {
                choose(x.id);
                setDraft(undefined);
              }}
            >
              <Boxes />
              <span>
                <strong>{x.name}</strong>
                <small>
                  Python {x.python} · {x.count} packages
                </small>
                <small>
                  {x.available === false
                    ? "Unavailable"
                    : x.id === standard
                      ? "Protected"
                      : count(x.projects?.length ?? 0, "project default")}
                  {x.active?.length ? " · In use" : ""}
                </small>
              </span>
            </button>
          ))}
        </div>
        {draft ? (
          <Create
            draft={draft}
            finish={(id) => {
              if (id) choose(id);
              setDraft(undefined);
            }}
          />
        ) : (
          item && (
            <Detail
              key={item.id}
              workspace={workspace}
              item={item}
              duplicate={setDraft}
              removed={() => choose(standard)}
            />
          )
        )}
      </div>
    </div>
  );
}
