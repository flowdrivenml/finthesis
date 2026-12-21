import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  CheckCircle,
  DatabaseBackup,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./System.css";

type Setting = components["schemas"]["Setting"];
type ArchivePage = components["schemas"]["ArchivePage"];
type Review = components["schemas"]["StorageReview"];
function size(value?: string) {
  if (!value) return "Unknown";
  const bytes = BigInt(value);
  for (const [suffix, unit] of [
    ["TiB", 2n ** 40n],
    ["GiB", 2n ** 30n],
    ["MiB", 2n ** 20n],
    ["KiB", 1024n],
  ] as const) {
    if (bytes >= unit)
      return bytes / unit + "." + (((bytes * 10n) / unit) % 10n) + " " + suffix;
  }
  return value + " B";
}

function Configuration({ context }: Workspace) {
  const client = useQueryClient();
  const [section, change] = useState("application");
  const [filter, search] = useState("");
  const [editing, edit] = useState<Setting>();
  const [input, type] = useState("");
  const query = useQuery({
    queryKey: ["settings", context.registry, section],
    queryFn: ({ signal }) =>
      api<Setting[]>("/configuration?section=" + section, signal),
  });
  const rows = query.data?.filter((s) =>
    [s.field, s.source, s.value, s.purpose].some((v) =>
      v.toLowerCase().includes(filter.toLowerCase()),
    ),
  );
  const proposal = useMutation({
    mutationFn: (value: string | null) =>
      post<components["schemas"]["SettingReview"]>("/configuration/preview", {
        section,
        field: editing?.field,
        version: editing?.version,
        value,
      }),
  });
  const save = useMutation({
    mutationFn: (id: string) =>
      post<{ message: string }>("/configuration/confirm", { id }),
    onSettled: async () => {
      await client.invalidateQueries({ queryKey: ["settings"] });
      proposal.reset();
      edit(undefined);
    },
  });
  const locked = proposal.isPending || save.isPending;
  const review = proposal.data;
  function select(field?: Setting) {
    proposal.reset();
    save.reset();
    edit(field);
    type(field && field.value !== "Unset" ? field.value : "");
  }
  return (
    <>
      <div className="row">
        {["application", "normalize", "merge", "convert", "pipeline"].map(
          (s) => (
            <button
              key={s}
              disabled={locked || !!editing}
              aria-pressed={section === s}
              onClick={() => {
                select();
                change(s);
                search("");
              }}
            >
              {s[0].toUpperCase() + s.slice(1)}
            </button>
          ),
        )}
      </div>
      <p className="muted">
        {section === "application"
          ? "Values reflect the selected file on disk. Restart Studio to use changes. Custom files, paths and editor commands are read-only."
          : "Validated by the installed Engine. Pipeline overrides inherit omitted values from Normalize and Merge. Use ft tui for linked or integrity-sensitive settings."}
      </p>
      <div className="between">
        <input
          placeholder="Filter settings"
          aria-label="Filter settings"
          value={filter}
          disabled={!!editing}
          onChange={(event) => search(event.target.value)}
        />
        <button
          disabled={query.isFetching || !!editing}
          onClick={() => void query.refetch()}
        >
          <RefreshCw />
          Refresh
        </button>
      </div>
      {query.isPending && <p role="status">Reading effective settings…</p>}
      {query.error && <p role="alert">{query.error.message}</p>}
      {save.error && <p role="alert">{save.error.message}</p>}
      {save.data && <p role="status">{save.data.message}</p>}
      {editing ? (
        <section className="panel stack pad system-review max-w-3xl items-start">
          <h2 className="mono">{editing.field}</h2>
          <p>{editing.purpose}</p>
          <p className="muted">
            Current · <code>{editing.value}</code> · {editing.source}
          </p>
          <span className="muted">
            {editing.kind} · {editing.risk}
          </span>
          {review ? (
            <>
              <p>Effective value</p>
              <p className="mono">
                {review.before} → <strong>{review.after}</strong> ·{" "}
                {review.source}
              </p>
              <p>
                Changes apply to this checkout across registries.{" "}
                {section === "application"
                  ? "Restart Studio after saving."
                  : "Existing runs keep their original settings."}
              </p>
              <button
                disabled={locked}
                className="primary"
                onClick={() => save.mutate(review.id)}
              >
                {save.isPending ? "Saving…" : "Apply change"}
              </button>
            </>
          ) : (
            <>
              <label>
                New value{" "}
                {editing.choices.length ? (
                  <select
                    disabled={locked}
                    value={input}
                    onChange={(e) => type(e.target.value)}
                  >
                    {!input && <option value="">Select…</option>}
                    {editing.choices.map((value) => (
                      <option key={value}>{value}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    disabled={locked}
                    className="mono"
                    value={input}
                    maxLength={80}
                    onChange={(e) => type(e.target.value)}
                  />
                )}
              </label>
              <div className="row">
                <button
                  disabled={locked || !input}
                  onClick={() => proposal.mutate(input)}
                >
                  Review change
                </button>
                {editing.reset && (
                  <button
                    disabled={locked}
                    onClick={() => proposal.mutate(null)}
                  >
                    Review reset
                  </button>
                )}
              </div>
            </>
          )}
          {proposal.error && <p role="alert">{proposal.error.message}</p>}
          <button disabled={locked} onClick={() => select()}>
            Cancel
          </button>
        </section>
      ) : (
        rows && (
          <section className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Setting</th>
                  <th>Effective value</th>
                  <th>Source</th>
                  <th>Change</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.field}>
                    <td className="mono" title={s.purpose}>
                      {s.field}
                    </td>
                    <td className="mono system-value">{s.value}</td>
                    <td>{s.source}</td>
                    <td>
                      {s.editable ? (
                        <button
                          aria-label={"Edit " + s.field}
                          disabled={!!editing || query.isFetching || locked}
                          onClick={() => select(s)}
                        >
                          Edit
                        </button>
                      ) : (
                        <span className="muted">Read-only</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length && <p className="pad">No matching settings.</p>}
          </section>
        )
      )}
    </>
  );
}

function EnvironmentReport({ checks }: { checks: Record<string, string> }) {
  const groups: Record<string, string[]> = {
    Workspace: [
      "profile",
      "environment",
      "registry",
      "finthesis",
      "python",
      "sqlite",
      "bundle",
      "fastapi",
      "uvicorn",
    ],
    "Research editors": [
      "marimo",
      "jupyterlab",
      "kernel",
      "theme",
      "formatter",
      "language server",
      "language_provider",
      "ruff executable",
      "ruff",
      "debugpy",
      "ipykernel",
      "jupyterlab-lsp",
      "jupyter-lsp",
      "jupyterlab-code-formatter",
      "python-lsp-server",
      "python-lsp-ruff",
    ],
    Engine: Object.keys(checks).filter((key) => key.startsWith("Engine · ")),
  };
  const named = new Set(Object.values(groups).flat());
  groups["Research libraries"] = Object.keys(checks).filter(
    (key) => !named.has(key),
  );
  function section(title: string) {
    const keys = groups[title].filter((key) => key in checks);
    if (!keys.length) return null;
    return (
      <section className="panel pad">
        <h2 className="mb-3">{title}</h2>
        <dl className="doctor-list">
          {keys.map((name) => {
            const value = checks[name];
            const unavailable =
              /missing|fail|unavailable|mismatch|invalid|false|repair|unsafe|unreadable|not_|stale/i.test(
                value,
              );
            return (
              <div key={name}>
                <dt>{name.replace(/^Engine · /, "").replaceAll("_", " ")}</dt>
                <dd
                  className="mono"
                  style={{
                    color: unavailable
                      ? "var(--orange)"
                      : value === "ready"
                        ? "var(--green)"
                        : "var(--cyan)",
                  }}
                >
                  {unavailable ? (
                    <ShieldAlert aria-hidden="true" />
                  ) : value === "ready" ? (
                    <CheckCircle aria-hidden="true" />
                  ) : null}
                  {value}
                </dd>
              </div>
            );
          })}
        </dl>
      </section>
    );
  }
  return (
    <div className="grid gap-4 xl:grid-cols-2 items-start">
      <div className="stack">
        {section("Workspace")}
        {section("Engine")}
      </div>
      <div className="stack">
        {section("Research editors")}
        {section("Research libraries")}
      </div>
    </div>
  );
}

function Diagnostics({ context }: Workspace) {
  const query = useQuery({
    queryKey: ["doctor", context.registry],
    queryFn: ({ signal }) =>
      api<Record<string, string>>("/diagnostics", signal),
  });
  return (
    <>
      <div className="between">
        <p>Local environment checks run without starting a kernel.</p>
        <button
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw />
          Check again
        </button>
      </div>
      {query.isPending && <p role="status">Checking dependencies…</p>}
      {query.error && <p role="alert">{query.error.message}</p>}
      {query.data && <EnvironmentReport checks={query.data} />}
      <p className="muted">
        Run <code>ft studio doctor --{context.environment}</code> locally for
        interpreter details. Rerun <code>./install.sh</code> from your checkout
        to repair missing components.
      </p>
    </>
  );
}

function Storage({ context }: Workspace) {
  const client = useQueryClient();
  const [grouped, group] = useState(false);
  const [search, filter] = useState("");
  const [origin, source] = useState("");
  const [offset, move] = useState(0);
  const [active, select] = useState("");
  const [typed, type] = useState("");
  const query = useQuery({
    queryKey: ["storage", context.registry, grouped, search, origin, offset],
    queryFn: ({ signal }) =>
      api<ArchivePage>(
        "/storage?" +
          new URLSearchParams({
            grouped: String(grouped),
            offset: String(offset),
            search,
            ...(origin ? { origin } : {}),
          }),
        signal,
      ),
  });
  const records = query.data;
  const row = records?.rows.find((r) => r.id === active);
  const proposal = useMutation({
    mutationFn: (action: Review["action"]) =>
      post<Review>("/storage/preview", {
        action,
        registry: context.registry,
        archive: action === "backup" ? null : active,
      }),
  });
  const confirm = useMutation({
    mutationFn: (id: string) =>
      post<{ message: string }>("/storage/confirm", {
        id,
        target: typed || null,
      }),
    onSettled: () => {
      proposal.reset();
      type("");
      void client.invalidateQueries({ queryKey: ["storage"] });
    },
  });
  const review = proposal.data;
  const locked = confirm.isPending || proposal.isPending;
  function reset() {
    proposal.reset();
    confirm.reset();
    type("");
    select("");
    move(0);
  }
  function propose(action: Review["action"]) {
    confirm.reset();
    type("");
    proposal.mutate(action);
  }
  const destructive = review?.action === "prune" || review?.action === "delete";
  return (
    <>
      <div className="between">
        <div className="row">
          <button
            disabled={locked}
            aria-pressed={!grouped}
            onClick={() => {
              reset();
              group(false);
            }}
          >
            Archives
          </button>
          <button
            disabled={locked}
            aria-pressed={grouped}
            onClick={() => {
              reset();
              group(true);
            }}
          >
            Nominal coverage
          </button>
        </div>
        {context.environment === "testing" ? (
          <button
            disabled={locked || !!review || !context.registry}
            onClick={() => propose("backup")}
          >
            <DatabaseBackup />
            Review backup
          </button>
        ) : (
          <span className="muted">Registry backups require Testing.</span>
        )}
      </div>
      <div className="row">
        <input
          aria-label="Search local archives"
          disabled={locked}
          type="search"
          placeholder="ID, venue or symbol"
          value={search}
          onChange={(e) => {
            reset();
            filter(e.target.value);
          }}
        />
        <select
          aria-label="Archive origin"
          disabled={locked}
          value={origin}
          onChange={(e) => {
            reset();
            source(e.target.value);
          }}
        >
          <option value="">All origins</option>
          <option value="remote">Remote</option>
          <option value="external">External</option>
        </select>
        <button disabled={locked} onClick={() => void query.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      {query.isPending && <p role="status">Reading registered archives…</p>}
      {query.error && <p role="alert">{query.error.message}</p>}
      {records && (
        <>
          <div className="system-capacity">
            <span>
              <Archive /> {records.total} {grouped ? "groups" : "archives"}
            </span>
            <span title={records.recorded_bytes + " bytes"}>
              {size(records.recorded_bytes)} recorded · {records.unknown_sizes}{" "}
              unknown sizes
            </span>
            <span title={records.free_bytes + " bytes"}>
              {size(records.free_bytes)} available on volume
            </span>
          </div>
          <p className="muted">
            {grouped
              ? "Complete registry entries grouped by stream. Gaps describe nominal archive intervals between the first and last bounds. Event coverage remains unverified."
              : "Browsing uses stored metadata. Select an archive to review its current verification or recovery options."}
          </p>
        </>
      )}
      {row && !review && (
        <section className="panel pad stack">
          <div className="between">
            <h2>
              local:{row.id} · {row.scope_identifier ?? "Unknown instrument"}
            </h2>
            <button disabled={locked} onClick={() => select("")}>
              Close
            </button>
          </div>
          <p className="muted">
            Last verification ·{" "}
            {row.last_verified_at ?? "No timestamp recorded"}
          </p>
          <div className="row">
            <button disabled={locked} onClick={() => propose("verify")}>
              <CheckCircle />
              Review verification
            </button>
            <button disabled={locked} onClick={() => propose("reconcile")}>
              Review recovery
            </button>
          </div>
          <details>
            <summary>Destructive maintenance</summary>
            <button
              className="mt-3"
              disabled={locked}
              onClick={() =>
                propose(row.status === "failed" ? "prune" : "delete")
              }
            >
              <ShieldAlert />
              {row.status === "failed"
                ? "Plan failed reservation cleanup"
                : "Plan archive deletion"}
            </button>
          </details>
        </section>
      )}
      {proposal.isPending && <p role="status">Preparing review…</p>}
      {review && (
        <section className="panel pad stack system-review">
          <h2>Review {review.action}</h2>
          <p className="mono">
            {context.environment} · {review.registry}
          </p>
          <strong>{review.target}</strong>
          <p>{review.effect}</p>
          {destructive && (
            <label>
              Type <code>{review.target}</code> to confirm{" "}
              <input
                autoComplete="off"
                disabled={locked}
                value={typed}
                onChange={(e) => type(e.target.value)}
              />
            </label>
          )}
          <div className="row">
            <button
              className="primary"
              disabled={locked || (destructive && typed !== review.target)}
              onClick={() => confirm.mutate(review.id)}
            >
              {confirm.isPending ? "Working…" : "Confirm " + review.action}
            </button>
            <button disabled={locked} onClick={() => proposal.reset()}>
              Cancel
            </button>
          </div>
        </section>
      )}
      {(proposal.error || confirm.error) && (
        <p role="alert">{(proposal.error || confirm.error)?.message}</p>
      )}
      {confirm.data && <p role="status">{confirm.data.message}</p>}
      {records && (
        <>
          <section className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{grouped ? "Files" : "Local ID"}</th>
                  <th>Market</th>
                  <th>Data</th>
                  <th>Nominal interval · UTC</th>
                  <th>{grouped ? "Gaps" : "State"}</th>
                  <th className="text-right">Size</th>
                </tr>
              </thead>
              <tbody>
                {records.rows.map((r, i) => (
                  <tr key={r.id ?? i}>
                    <td>
                      {grouped ? (
                        r.local_file_count
                      ) : (
                        <button
                          className="mono"
                          aria-pressed={r.id === active}
                          disabled={locked || !!review}
                          onClick={() => {
                            confirm.reset();
                            select(r.id);
                          }}
                        >
                          {r.id}
                        </button>
                      )}
                    </td>
                    <td>
                      <strong>{r.scope_identifier ?? "Unknown"}</strong>
                      <br />
                      <span className="muted">
                        {[r.exchange, r.market_category, r.instrument_type]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </td>
                    <td>
                      {r.data_type ?? "Unknown"}
                      <br />
                      <span className="muted">
                        {r.origin} {r.feed}
                      </span>
                    </td>
                    <td className="mono">
                      {r.start_at ?? r.earliest_start ?? "Unknown"}
                      <br />
                      {r.end_at ?? r.latest_end_exclusive ?? "Unknown"}
                    </td>
                    <td>{grouped ? (r.gap_count ?? "Unknown") : r.status}</td>
                    <td
                      className="text-right mono"
                      title={r.bytes_written ?? r.recorded_bytes}
                    >
                      {size(r.bytes_written ?? r.recorded_bytes)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!records.rows.length && (
              <p className="pad">No registered archives match this view.</p>
            )}
          </section>
          <div className="row">
            <button
              disabled={locked || offset === 0 || !!review}
              onClick={() => {
                reset();
                move(offset - 30);
              }}
            >
              Previous
            </button>
            <button
              disabled={locked || !records.more || !!review}
              onClick={() => {
                reset();
                move(offset + 30);
              }}
            >
              Next
            </button>
          </div>
        </>
      )}
    </>
  );
}

export default function System(props: Workspace) {
  return (
    <div className="stack system">
      <div>
        <h1>{props.page[0].toUpperCase() + props.page.slice(1)}</h1>
        <p className="muted mt-2">
          {props.context.environment} ·{" "}
          <span className="mono">
            {props.context.registry ?? "Registry unavailable"}
          </span>
        </p>
      </div>
      {props.page === "storage" ? (
        <Storage {...props} />
      ) : props.page === "configuration" ? (
        <Configuration {...props} />
      ) : (
        <Diagnostics {...props} />
      )}
    </div>
  );
}
