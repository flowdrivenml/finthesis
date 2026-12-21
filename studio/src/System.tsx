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
import "./System.css";

type Setting = { field: string; value: string; source: string };
type ArchivePage = {
  rows: Record<string, string>[];
  total: string;
  recorded_bytes: string;
  unknown_sizes: string;
  free_bytes: string;
  more: boolean;
};
type Review = {
  id: string;
  registry: string;
  action: string;
  target: string;
  effect: string;
};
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
  const [section, change] = useState("application");
  const [filter, search] = useState("");
  const query = useQuery({
    queryKey: ["settings", context.registry, section],
    queryFn: ({ signal }) =>
      api<Setting[]>("/configuration?section=" + section, signal),
  });
  const rows = query.data?.filter((s) =>
    [s.field, s.source, s.value].some((v) =>
      v.toLowerCase().includes(filter.toLowerCase()),
    ),
  );
  return (
    <>
      <div className="row">
        {["application", "normalize", "merge", "convert", "pipeline"].map(
          (s) => (
            <button
              key={s}
              aria-pressed={section === s}
              onClick={() => {
                change(s);
                search("");
              }}
            >
              {s[0].toUpperCase() + s.slice(1)}
            </button>
          ),
        )}
      </div>
      <div className="between">
        <input
          placeholder="Filter settings"
          aria-label="Filter settings"
          value={filter}
          onChange={(event) => search(event.target.value)}
        />
        <button onClick={() => void query.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      {query.isPending && <p role="status">Reading effective settings…</p>}
      {query.error && <p role="alert">{query.error.message}</p>}
      {rows && (
        <section className="panel table-wrap">
          <table>
            <thead>
              <tr>
                <th>Setting</th>
                <th>Effective value</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.field}>
                  <td className="mono">{s.field}</td>
                  <td className="mono system-value">{s.value}</td>
                  <td>{s.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.length && <p className="pad">No matching settings.</p>}
        </section>
      )}
      <p className="muted">
        {section === "application"
          ? "Application values are pinned at launch. Restart Studio to reload changes. Editor arguments and local paths stay private."
          : "Read-only values from the installed Engine. Pipeline overrides inherit omitted settings from Normalize and Merge."}
      </p>
    </>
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
      {query.data && (
        <section className="panel table-wrap">
          <table>
            <thead>
              <tr>
                <th>Component</th>
                <th>Observed state</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(query.data).map(([name, value]) => (
                <tr key={name}>
                  <td>{name}</td>
                  <td
                    className="mono"
                    style={{
                      color:
                        /missing|fail|unavailable|mismatch|invalid|false|repair|unsafe|unreadable|not_/i.test(
                          value,
                        )
                          ? "var(--orange)"
                          : "var(--text)",
                    }}
                  >
                    {value}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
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
    mutationFn: (action: string) =>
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
  function propose(action: string) {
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
