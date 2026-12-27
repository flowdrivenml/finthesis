import { useState, type ReactNode } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, Database, Hammer } from "lucide-react";
import { api, post } from "./api";
import type { components } from "./schema";
import { RetainedEvidence } from "./RunEvidence";
import RestartStudio from "./RestartStudio";
import "./System.css";

type Review = components["schemas"]["AdminReview"];
export type Result = components["schemas"]["AdminResult"];
type DatabaseInfo = components["schemas"]["DatabaseInfo"];
type Values = Record<string, string>;

function Records({
  rows,
  onRun,
}: {
  rows: Values[];
  onRun?: (run: string) => void;
}) {
  if (!rows.length)
    return <p className="muted">No matching records on this page.</p>;
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return (
    <div className="table-wrap max-h-96">
      <table>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => (
                <td className="mono" key={column}>
                  {column === "Run" && onRun ? (
                    <button type="button" onClick={() => onRun(row[column])}>
                      {row[column]}
                    </button>
                  ) : (
                    row[column]
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Reviewed({
  done,
  name,
  label,
  body,
  children,
  onRun,
}: {
  name: string;
  label: string;
  body?: (values: Values) => object;
  children?: ReactNode;
  onRun?: (run: string) => void;
  done?: (result: Result) => void;
}) {
  const [typed, set] = useState("");
  const client = useQueryClient();
  const review = useMutation({
    mutationFn: (payload: object) =>
      post<Review>("/admin/" + name + "/preview", payload),
  });
  const apply = useMutation({
    mutationFn: (id: string) =>
      post<Result>(
        name === "migrate" ? "/admin/migrate/confirm" : "/admin/confirm",
        { id, target: typed },
      ),
    onSuccess: (result) => done?.(result),
    onSettled: () => {
      review.reset();
      set("");
      void client.invalidateQueries();
    },
  });
  const result = review.data;
  return (
    <div className="stack">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          apply.reset();
          set("");
          const values = Object.fromEntries(
            Array.from(new FormData(event.currentTarget).entries()).map(
              ([key, value]) => [key, String(value).trim()],
            ),
          );
          review.mutate(body ? body(values) : values);
        }}
      >
        <fieldset
          disabled={apply.isPending || review.isPending || !!result}
          className="row"
        >
          {children}
          <button type="submit">
            <ShieldCheck />
            {review.isPending ? "Reviewing…" : label}
          </button>
        </fieldset>
      </form>
      {result && (
        <div className="system-review stack pad">
          <p>{result.effect}</p>
          <p className="muted">
            Registry · <code>{result.registry}</code>
          </p>
          {result.plan && (
            <p>
              Saved plan · <code>{result.plan}</code>
            </p>
          )}
          <Records rows={result.rows} onRun={onRun} />
          <div className="row">
            {result.target && (
              <>
                <label>
                  Type <code>{result.target}</code> to confirm{" "}
                  <input
                    autoComplete="off"
                    disabled={apply.isPending}
                    value={typed}
                    onChange={(event) => set(event.target.value)}
                  />
                </label>
                <button
                  className="primary"
                  disabled={
                    apply.isPending || typed !== result.target || !result.id
                  }
                  onClick={() => result.id && apply.mutate(result.id)}
                >
                  {apply.isPending ? "Applying…" : "Confirm review"}
                </button>
              </>
            )}
            <button disabled={apply.isPending} onClick={() => review.reset()}>
              Close review
            </button>
          </div>
        </div>
      )}
      {(apply.error || review.error) && (
        <p role="alert">{(apply.error || review.error)?.message}</p>
      )}
      {apply.data && (
        <>
          <p role="status">{apply.data.message}</p>
          {!!apply.data.rows?.length && (
            <Records rows={apply.data.rows} onRun={onRun} />
          )}
        </>
      )}
    </div>
  );
}

export function DatabaseAdmin({ instance }: { instance: string }) {
  const query = useQuery({
    queryKey: ["database"],
    queryFn: ({ signal }) => api<DatabaseInfo>("/admin/database", signal),
  });
  const state = query.data;
  return (
    <section className="panel pad stack administration">
      <h2 className="row">
        <Database /> SQLite registry
      </h2>
      {query.error && <p role="alert">{query.error.message}</p>}
      {state && (
        <>
          <p className="mono">{state.registry}</p>
          <p>
            {state.applied.length} migrations applied · {state.pending.length}{" "}
            pending
          </p>
          {!!state.missing.length && (
            <p>Missing schemas · {state.missing.join(", ")}</p>
          )}
          {!!state.pending.length &&
            (state.testing || !!state.applied.length) && (
              <Reviewed name="migrate" label="Review migration" />
            )}
          {state.testing && !state.pending.length && (
            <details>
              <summary>Restore a Testing backup</summary>
              <div className="stack mt-3">
                <p>
                  Use the ID after <code>data/backups/</code> from a backup
                  created in Storage.
                </p>
                <Reviewed name="restore" label="Review restore">
                  <label>
                    Backup ID
                    <input name="backup_id" required pattern="[0-9a-f]{32}" />
                  </label>
                </Reviewed>
              </div>
            </details>
          )}
        </>
      )}
      <RestartStudio instance={instance} />
    </section>
  );
}

export function EngineAdmin() {
  return (
    <details className="panel pad administration">
      <summary>
        <Hammer className="inline" /> Build a managed Engine
      </summary>
      <div className="stack mt-3">
        <Reviewed
          name="build"
          label="Review build"
          body={(v) => ({
            target: v.target,
            offline: !!v.offline,
            jobs: v.jobs ? Number(v.jobs) : null,
          })}
        >
          <label>
            Build target
            <select name="target">
              {["normalize", "merge", "convert", "spectra", "paper"].map(
                (name) => (
                  <option key={name}>{name}</option>
                ),
              )}
            </select>
          </label>
          <label>
            Cargo jobs
            <input
              name="jobs"
              type="number"
              min={1}
              max={128}
              placeholder="Automatic"
            />
          </label>
          <label className="row">
            <input type="checkbox" name="offline" />
            Offline
          </label>
        </Reviewed>
      </div>
    </details>
  );
}

const words = (value: string) => value.split(/[,\s]+/).filter(Boolean);

export function RunMaintenance() {
  const [mode, choose] = useState("index");
  const [run, select] = useState("");
  return (
    <details className="panel pad administration">
      <summary>Retained evidence and run maintenance</summary>
      <div className="stack mt-3">
        <div className="row">
          <label>
            Maintenance action
            <select
              value={mode}
              onChange={(event) => choose(event.target.value)}
            >
              <option value="index">Index retained evidence</option>
              <option value="reconcile">Reconcile attempts</option>
              <option value="retire">Delete Testing runs</option>
              <option value="saved">Reopen run deletion plan</option>
            </select>
          </label>
        </div>
        {mode === "retire" ? (
          <Reviewed
            key={mode}
            name="retire"
            label="Plan run deletion"
            body={(v) => ({
              runs: words(v.runs),
              children: !!v.children,
              history_only: !!v.history,
            })}
          >
            <label>
              Run IDs
              <input name="runs" required placeholder="Comma separated" />
            </label>
            <label className="row">
              <input type="checkbox" name="children" />
              Include descendants
            </label>
            <label className="row">
              <input type="checkbox" name="history" defaultChecked />
              Preserve physical evidence
            </label>
          </Reviewed>
        ) : mode === "saved" ? (
          <Reviewed key={mode} name="retire" label="Review saved run plan">
            <label>
              Run deletion plan ID
              <input name="plan" required pattern="[0-9a-f]{32}" />
            </label>
          </Reviewed>
        ) : (
          <Reviewed
            key={mode}
            name="repair"
            label="Inspect 50 candidates"
            body={(v) => ({
              action: mode,
              offset: Number(v.offset),
              run: v.run || null,
            })}
            onRun={select}
          >
            <label>
              Scan offset
              <input
                type="number"
                min={0}
                max={100000}
                name="offset"
                defaultValue="0"
                required
              />
            </label>
            {mode === "reconcile" && (
              <label>
                Exact run ID
                <input name="run" placeholder="Leave empty for page" />
              </label>
            )}
          </Reviewed>
        )}
        <label>
          Inspect retained report
          <input
            value={run}
            onChange={(e) => select(e.target.value.trim())}
            placeholder="Run ID"
          />
        </label>
        {run && <RetainedEvidence key={run} run={run} />}
      </div>
    </details>
  );
}

export function StorageMaintenance({
  testing,
  ids,
  filters,
}: {
  testing: boolean;
  ids: string[];
  filters: Values;
}) {
  const [mode, choose] = useState("bulk");
  const supersession = useMutation({
    mutationFn: (id: string) =>
      api<Values>("/admin/supersession?publication=" + encodeURIComponent(id)),
  });
  return (
    <details className="panel pad administration">
      <summary>Bulk actions, saved plans and publication maintenance</summary>
      <div className="stack mt-3">
        <div className="row">
          <label>
            Storage action
            <select
              value={mode}
              onChange={(event) => choose(event.target.value)}
            >
              <option value="bulk">Verify or reconcile archives</option>
              <option value="cleanup">Prune or delete filtered archives</option>
              <option value="saved">Reopen saved cleanup plan</option>
              <option value="duplicates">Review duplicate publications</option>
              <option value="supersession">Inspect supersession</option>
              {testing && (
                <option value="publications">Delete Testing outputs</option>
              )}
            </select>
          </label>
        </div>
        {mode === "bulk" && (
          <Reviewed
            key={ids.join(",")}
            name="bulk"
            label="Review archives"
            body={(v) => ({ action: v.action, ids: words(v.ids) })}
          >
            <label>
              Action
              <select name="action">
                <option value="verify">Verify</option>
                <option value="reconcile">Reconcile</option>
              </select>
            </label>
            <label>
              Local IDs
              <input
                name="ids"
                defaultValue={ids.join(", ")}
                required
                placeholder="Comma separated"
              />
            </label>
          </Reviewed>
        )}
        {mode === "cleanup" && (
          <>
            <p>
              Across all pages ·{" "}
              {Object.entries(filters)
                .map(([k, v]) => k + " = " + v)
                .join(" · ") ||
                "All failed reservations for pruning. Deletion requires a selector."}
            </p>
            <p className="muted">
              Free-text search and selected checkboxes do not restrict cleanup.
              Review all matching targets.
            </p>
            <Reviewed
              key={JSON.stringify(filters)}
              name="cleanup"
              label="Save cleanup plan"
              body={(v) => ({
                action: v.action,
                overlap: !!v.overlap,
                filters,
              })}
            >
              <label>
                Cleanup
                <select name="action">
                  <option value="prune">Prune failed reservations</option>
                  <option value="delete">Delete managed archives</option>
                </select>
              </label>
              <label className="row">
                <input type="checkbox" name="overlap" />
                Include date overlaps for deletion
              </label>
            </Reviewed>
          </>
        )}
        {mode === "saved" && (
          <Reviewed name="cleanup" label="Review saved cleanup">
            <label>
              Operation
              <select name="action">
                <option>prune</option>
                <option>delete</option>
              </select>
            </label>
            <label>
              Plan ID
              <input name="plan" pattern="[0-9a-f]{32}" required />
            </label>
          </Reviewed>
        )}
        {mode === "duplicates" && (
          <Reviewed name="duplicates" label="Review duplicates">
            <label>
              Stage
              <select name="operation">
                {["normalize", "merge", "convert", "all"].map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
          </Reviewed>
        )}
        {mode === "publications" && (
          <Reviewed
            name="publications"
            label="Plan output deletion"
            body={(v) => ({ ids: words(v.ids), outputs: words(v.outputs) })}
          >
            <label>
              Publication IDs
              <input name="ids" placeholder="Comma separated" />
            </label>
            <label>
              Converted output references
              <input name="outputs" placeholder="Comma separated" />
            </label>
          </Reviewed>
        )}
        {mode === "supersession" && (
          <>
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                supersession.mutate(
                  String(new FormData(e.currentTarget).get("id")),
                );
              }}
            >
              <label>
                Publication ID
                <input name="id" required pattern="[1-9][0-9]*" />
              </label>
              <button>Inspect supersession</button>
            </form>
            {supersession.error && (
              <p role="alert">{supersession.error.message}</p>
            )}
            {supersession.data && <Records rows={[supersession.data]} />}
          </>
        )}
      </div>
    </details>
  );
}

export function PhysicalInspector() {
  const [view, change] = useState("partitions");
  const inspect = useMutation({
    mutationFn: (body: object) => post<Result>("/admin/physical", body),
  });
  return (
    <details className="panel pad administration">
      <summary>Inspect Parquet partitions, rows and lineage</summary>
      <div className="stack mt-3">
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            const body: Record<string, string | number | boolean> = { view };
            for (const [key, val] of new FormData(
              event.currentTarget,
            ).entries()) {
              const value = String(val).trim();
              if (value)
                body[key] = [
                  "limit",
                  "offset",
                  "partition_file",
                  "row_group",
                ].includes(key)
                  ? Number(value)
                  : ["wide", "publication", "checksums"].includes(key)
                    ? true
                    : value;
            }
            inspect.mutate(body);
          }}
        >
          <label>
            Inspection
            <select
              value={view}
              disabled={inspect.isPending}
              onChange={(event) => {
                inspect.reset();
                change(event.target.value);
              }}
            >
              <option value="partitions">Partitions</option>
              <option value="row_groups">Row groups</option>
              <option value="head">Preview rows</option>
              <option value="streams">Streams</option>
              <option value="schema">Schema</option>
              <option value="lineage">File lineage</option>
            </select>
          </label>
          <label>
            Source
            <select
              key={view === "lineage" ? "lineage" : "registered"}
              name="scope"
            >
              {view !== "lineage" && (
                <option value="publication">Publication</option>
              )}
              <option value="file">Primary file</option>
              {view !== "lineage" && (
                <option value="output">Converted output</option>
              )}
            </select>
          </label>
          <label>
            ID or output reference
            <input name="reference" required maxLength={64} />
          </label>
          <label>
            Limit
            <input
              name="limit"
              type="number"
              defaultValue="25"
              min="1"
              max="100"
            />
          </label>
          {view !== "head" && view !== "lineage" && (
            <label>
              Offset
              <input name="offset" type="number" min="0" defaultValue="0" />
            </label>
          )}
          {["partitions", "row_groups", "head", "schema"].includes(view) && (
            <label>
              Partition reference
              <input name="partition" required={view === "row_groups"} />
            </label>
          )}
          {view === "lineage" && (
            <>
              <label className="row">
                <input type="checkbox" name="publication" />
                Include publication selection
              </label>
              <label className="row">
                <input type="checkbox" name="checksums" />
                Checksums
              </label>
            </>
          )}
          {view === "head" && (
            <>
              <label>
                Row group
                <input
                  type="number"
                  name="row_group"
                  min="0"
                  placeholder="Zero-based"
                />
              </label>
              <label>
                Partition file
                <input
                  type="number"
                  name="partition_file"
                  min="1"
                  defaultValue="1"
                />
              </label>
              <label>
                Event type
                <select name="data_type">
                  <option value="">All events</option>
                  <option>trades</option>
                  <option>depth</option>
                </select>
              </label>
              <label>
                Instrument ID
                <input name="instrument_id" />
              </label>
              <label>
                Stream ID
                <input name="stream_id" />
              </label>
              <label>
                Start · inclusive
                <input name="start" placeholder="UTC or Unix ns" />
              </label>
              <label>
                End · exclusive
                <input name="end" placeholder="UTC or Unix ns" />
              </label>
              <label>
                Columns
                <input name="columns" placeholder="Comma separated" />
              </label>
              <label className="row">
                <input type="checkbox" name="wide" />
                All columns
              </label>
            </>
          )}
          <button disabled={inspect.isPending}>
            {inspect.isPending ? "Reading…" : "Read selection"}
          </button>
        </form>
        {inspect.error && <p role="alert">{inspect.error.message}</p>}
        {inspect.data && (
          <>
            <p role="status">{inspect.data.message}</p>
            <Records rows={inspect.data.rows ?? []} />
          </>
        )}
      </div>
    </details>
  );
}
