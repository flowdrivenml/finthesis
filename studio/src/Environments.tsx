import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Boxes,
  CheckCircle,
  Copy,
  Download,
  LockKeyhole,
  Plus,
  Trash2,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { InstalledPackages } from "./InstalledPackages";
import { PackageManager, addPending, type Pending } from "./PackageManager";
import { normalizeName, parseRequirements } from "./packages";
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
        packages: lock ? [] : parseRequirements(packages),
        lock,
        offline,
      }),
    onSuccess: async ({ id }) => {
      await client.invalidateQueries({ queryKey: key });
      finish(id);
    },
  });
  const progress = useProgress(create.isPending);
  const [reading, setReading] = useState(false);
  const latest = useRef(0);
  async function read(file?: File) {
    // Only the most recently chosen file may populate this draft.
    const token = ++latest.current;
    warn("");
    setLock(undefined);
    if (!file) return;
    setReading(true);
    try {
      if (file.size > 1024 * 1024) throw Error();
      const parsed: unknown = JSON.parse(await file.text());
      if (token !== latest.current) return;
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
      if (token === latest.current)
        warn("Choose a FinThesis environment lock up to 1 MiB.");
    } finally {
      if (token === latest.current) setReading(false);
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
                {
                  label: "Data analysis",
                  pkgs: "polars pandas pyarrow duckdb numpy",
                },
                { label: "Statistics", pkgs: "numpy scipy statsmodels arch" },
                {
                  label: "Machine learning",
                  pkgs: "scikit-learn xgboost lightgbm optuna",
                },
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
          <button className="primary" disabled={!!issue || reading}>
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
  const [confirm, setConfirm] = useState("");
  // A page may suggest one package; it still goes through the review below.
  const [pending, setPending] = useState<Pending[]>(() => {
    const url = new URLSearchParams(location.search);
    const add = url.get("add");
    return (add === "openbb" || add === "ccxt") &&
      url.get("environment") === item.id
      ? [{ name: add, requirement: add }]
      : [];
  });
  const detail = useQuery({
    queryKey: [...key, item.id],
    queryFn: ({ signal }) => api<Schema["EnvironmentDetails"]>(path, signal),
  });
  const data = detail.data;
  const updates = useMutation({
    mutationFn: () => post<Schema["Update"][]>(path + "/updates"),
  });
  const remove = useMutation({
    mutationFn: () => post(path + "/delete", { confirm }),
    onSuccess: async () => {
      removed();
      await client.invalidateQueries({ queryKey: key });
    },
  });
  const active = item.active ?? [];
  const editable = item.id !== standard && !!data;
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
      {active.length > 0 && (
        <p>
          Active sessions · {active.join(", ")}. You can browse and review
          packages; save your work and stop these sessions before applying.
        </p>
      )}
      <Bindings
        workspace={workspace}
        item={item}
        notebooks={data?.notebooks ?? []}
      />
      {editable && (
        <PackageManager
          environment={item.id}
          python={item.python}
          installed={
            new Map(
              data.packages.map((p) => [normalizeName(p.name), p.version]),
            )
          }
          managed={
            new Set(
              data.packages
                .filter((p) => p.protected)
                .map((p) => normalizeName(p.name)),
            )
          }
          requested={data.lock?.requested ?? []}
          pending={pending}
          setPending={setPending}
          inUse={active}
          disabled={remove.isPending}
        />
      )}
      {editable && !!data.lock?.requested.length && (
        <div className="row">
          <button disabled={updates.isPending} onClick={() => updates.mutate()}>
            {updates.isPending ? "Checking…" : "Check for updates"}
          </button>
          {updates.data && (
            <span role="status">
              {updates.data.length} available updates for added packages.
            </span>
          )}
        </div>
      )}
      {[detail.error, updates.error, remove.error].map(
        (e, i) =>
          e && (
            <p role="alert" key={i}>
              {e.message}
            </p>
          ),
      )}
      {data?.problem && <p role="alert">{data.problem}</p>}
      {detail.isPending && <p role="status">Inspecting dependencies…</p>}
      {data && (
        <InstalledPackages
          packages={data.packages}
          updates={updates.data ?? []}
          requested={data.lock?.requested ?? []}
          editable={editable}
          select={(next) => setPending((list) => addPending(list, next))}
        />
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
              disabled={
                remove.isPending || active.length > 0 || confirm !== item.name
              }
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
  const asked = new URLSearchParams(location.search).get("environment");
  const [selected, choose] = useState(asked || standard);
  const [draft, setDraft] = useState<Draft>();
  // Every opened draft gets a fresh form; nothing carries over between drafts.
  const [drafts, setDrafts] = useState(0);
  const open = (next: Draft) => {
    setDraft(next);
    setDrafts((n) => n + 1);
  };
  const item = query.data?.find((x) => x.id === selected) ?? query.data?.[0];
  return (
    <div className="stack env-page">
      <div className="between">
        <h1>Environments</h1>
        <button className="primary" onClick={() => open({})}>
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
            key={drafts}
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
              duplicate={open}
              removed={() => choose(standard)}
            />
          )
        )}
      </div>
    </div>
  );
}
