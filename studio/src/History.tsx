import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BookOpen, RefreshCw, Scale } from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";

type Page = components["schemas"]["HistoryPage"];
type Row = Page["rows"][number];
type Observation = components["schemas"]["Observation"];
type Results = components["schemas"]["Results"];
const columns = {
  studies: ["study", "revision", "objectives", "ceiling", "storage"],
  results: ["result", "registered", "run"],
  snapshots: ["run", "created_ns", "metrics", "artifacts"],
  trials: ["trial", "state", "objectives", "parameters"],
};
type View = keyof typeof columns;

const historyTable =
  "max-sm:block max-sm:[&_thead]:sr-only max-sm:[&_tbody]:block max-sm:[&_tr]:block max-sm:[&_tr]:p-2 max-sm:[&_tr+tr]:border-t max-sm:[&_tr+tr]:border-(--line) max-sm:[&_td]:block max-sm:[&_td]:border-none [&_button]:whitespace-nowrap [&_button]:min-w-fit";

function Observations({ rows }: { rows: Observation[] }) {
  return (
    <div className="table-wrap">
      <table className={historyTable}>
        <thead>
          <tr>
            <th>Evidence</th>
            <th>Field</th>
            <th>Recorded value</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.section + ":" + row.label}>
              <td className="muted capitalize">{row.section}</td>
              <td>{row.label}</td>
              <td
                className="mono wrap-anywhere"
                style={{ color: "var(--time)" }}
              >
                {row.value}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The notebook reads exactly the files of this result again. */
function SameFiles({ path }: { path: string }) {
  const use = useMutation({
    mutationFn: () =>
      post<components["schemas"]["SameFiles"]>(path + "/same-files", {}),
  });
  return (
    <div className="mt-2">
      {use.data ? (
        <p role="status">
          {use.data.notebook.replace("notebooks/", "")} reads the files of this
          result again. Run it, or choose the new files in My data.
        </p>
      ) : (
        <button disabled={use.isPending} onClick={() => use.mutate()}>
          Use the same files again
        </button>
      )}
      {use.error && <p role="alert">{use.error.message}</p>}
    </div>
  );
}

function Details({
  path,
  close,
  local,
}: {
  path: string;
  close: () => void;
  local: boolean;
}) {
  const query = useQuery({
    queryKey: ["history-detail", path],
    queryFn: ({ signal }) => api<Results>(path, signal),
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const data = query.data;
  return (
    <section className="stack">
      <div className="between">
        <h2>
          {local
            ? "Local snapshot verification"
            : data?.second
              ? "Registered comparison"
              : "Registered evidence"}
        </h2>
        <button onClick={close}>Close</button>
      </div>
      {query.isPending && (
        <p role="status">
          {local
            ? "Checking snapshot files and source evidence…"
            : "Reading recorded evidence…"}
        </p>
      )}
      {query.error && <p role="alert">{query.error.message}</p>}
      {data && (
        <>
          {data.second && (
            <div className="panel">
              <Observations rows={data.comparison ?? []} />
            </div>
          )}
          <p className="muted">
            {local
              ? "Snapshot integrity verified. Changes to outside evidence are listed separately."
              : "Registry records describe the evidence at registration. Current artifact availability and independent reproduction require separate checks."}
          </p>
          <div className={data.second ? "grid gap-3 xl:grid-cols-2" : "grid"}>
            {[data.first, data.second].map(
              (item, i) =>
                item && (
                  <article key={item.run} className="panel">
                    <div className="pad">
                      <div className="eyebrow">
                        {data.second ? (i ? "Comparison" : "Baseline") : "Run"}
                      </div>
                      <p className="mono wrap-anywhere mt-1">{item.run}</p>
                      <p className="mono muted wrap-anywhere mt-2">
                        SHA-256 · {item.digest}
                      </p>
                      {item.truncated && (
                        <p>First 100 entries per group shown.</p>
                      )}
                      {!!item.changes.length && (
                        <ul
                          className="mt-2 wrap-anywhere"
                          style={{ color: "var(--choice)" }}
                        >
                          {item.changes.map((change) => (
                            <li key={change}>{change}</li>
                          ))}
                        </ul>
                      )}
                      {item.same_files && !data.second && (
                        <SameFiles path={path.split("?")[0]!} />
                      )}
                    </div>
                    <Observations rows={item.rows} />
                  </article>
                ),
            )}
          </div>
        </>
      )}
    </section>
  );
}

function Inventory({
  root,
  view,
  study,
  back,
}: {
  root: string;
  view: View;
  study?: Row;
  back?: () => void;
}) {
  const [offset, setOffset] = useState(0);
  const [selected, choose] = useState<Row>();
  const [baseline, pin] = useState("");
  const [detail, show] = useState("");
  const path = study
    ? root +
      "/studies/" +
      study.study +
      "?digest=" +
      study.digest +
      "&offset=" +
      offset
    : root + "/" + view + "?offset=" + offset;
  const query = useQuery({
    queryKey: ["history", path],
    queryFn: ({ signal }) => api<Page>(path, signal),
  });
  const page = query.data;
  if (selected)
    return (
      <Inventory
        root={root}
        view="trials"
        study={selected}
        back={() => choose(undefined)}
      />
    );
  if (detail)
    return (
      <Details
        path={detail}
        local={view === "snapshots"}
        close={() => show("")}
      />
    );
  return (
    <>
      {study && (
        <section className="panel pad">
          <div className="between">
            <h2>Trials · {study.objectives}</h2>
            <button onClick={back}>Back to studies</button>
          </div>
          <p className="mono mt-2 wrap-anywhere">{study.study}</p>
          <p className="muted mono wrap-anywhere">
            Definition · {study.digest}
          </p>
        </section>
      )}
      <div className="between">
        <p className="muted">
          {
            {
              studies:
                "Local study declarations. Inspect trials after closing the study writer.",
              trials:
                "Read-only Optuna history. Objective values follow the declared order.",
              results:
                "Select a baseline and compare it with another result in this project.",
              snapshots:
                "Unregistered local snapshots. Listing checks manifests only. Verification also reads retained files.",
            }[view]
          }
        </p>
        <button
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw />
          Refresh
        </button>
      </div>
      {baseline && (
        <div className="between panel pad">
          <span className="mono wrap-anywhere">Baseline · {baseline}</span>
          <button onClick={() => pin("")}>Clear baseline</button>
        </div>
      )}
      {query.isFetching && (
        <p role="status">
          {page ? "Refreshing the previous listing…" : "Reading history…"}
        </p>
      )}
      {query.error && <p role="alert">{query.error.message}</p>}
      {page && (
        <>
          {!!page.issues && (
            <p role="alert">
              {page.issues} entries need attention. Check permissions, active
              writers and retained files with <code>ft research {view}</code>.
            </p>
          )}
          {page.truncated && (
            <p role="alert">
              Directory scan limit reached. This inventory is incomplete.
            </p>
          )}
          <section className="panel table-wrap">
            <table className={historyTable}>
              <thead>
                <tr>
                  {columns[view].map((key) => (
                    <th key={key} className="capitalize">
                      {key === "created_ns" ? "Created · ns" : key}
                    </th>
                  ))}
                  {view !== "trials" && <th>Inspect</th>}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((row) => (
                  <tr key={row[columns[view][0]]}>
                    {columns[view].map((key) => (
                      <td key={key} className="mono">
                        <span className="muted block capitalize font-sans sm:hidden">
                          {key === "created_ns" ? "Created · ns" : key}
                        </span>
                        {row[key]}
                      </td>
                    ))}
                    {view === "studies" && (
                      <td>
                        <button
                          disabled={row.storage !== "Persistent"}
                          onClick={() => choose(row)}
                        >
                          View trials
                        </button>
                      </td>
                    )}
                    {view === "snapshots" && (
                      <td>
                        <button
                          onClick={() =>
                            show(
                              root +
                                "/snapshots/" +
                                row.run +
                                "?digest=" +
                                row.digest,
                            )
                          }
                        >
                          Verify files
                        </button>
                      </td>
                    )}
                    {view === "results" && (
                      <td>
                        <div className="row">
                          <button
                            onClick={() =>
                              show(root + "/results/" + row.result)
                            }
                          >
                            Inspect
                          </button>
                          {baseline ? (
                            <button
                              disabled={row.result === baseline}
                              onClick={() =>
                                show(
                                  root +
                                    "/results/" +
                                    baseline +
                                    "?other=" +
                                    row.result,
                                )
                              }
                            >
                              <Scale />
                              {row.result === baseline ? "Baseline" : "Compare"}
                            </button>
                          ) : (
                            <button onClick={() => pin(row.result)}>
                              Set baseline
                            </button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            {!page.rows.length && (
              <p className="pad">
                {offset || page.issues
                  ? "No readable entries on this page."
                  : {
                      studies:
                        "No persistent studies yet. Declare a study in a project notebook.",
                      results:
                        "No results registered in this registry. Publishing a local snapshot does not register it.",
                      snapshots:
                        "No local snapshots yet. Publish a snapshot from your research notebook.",
                      trials: "No trials recorded yet.",
                    }[view]}
              </p>
            )}
          </section>
          {(offset > 0 || page.next_offset !== null) && (
            <div className="row">
              <button
                disabled={!offset}
                onClick={() => setOffset(Math.max(0, offset - 25))}
              >
                Previous
              </button>
              <button
                disabled={page.next_offset === null}
                onClick={() => setOffset(page.next_offset ?? 0)}
              >
                Next
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}

export default function History({
  page,
  context,
  project,
  projects,
  select,
  navigate,
}: Workspace) {
  const [view, setView] = useState<View>(
    page === "studies" ? "studies" : "results",
  );
  const active = projects.find((item) => item.id === project);
  return (
    <div className="stack">
      <div className="between">
        <div>
          <h1>{page === "studies" ? "Studies" : "Results"}</h1>
        </div>
        <div className="row">
          <button onClick={() => navigate("/mlflow")}>MLflow</button>
          <button onClick={() => navigate("/optuna")}>Optuna</button>
          <button
            onClick={() =>
              navigate(active ? "/notebooks/" + active.id : "/projects")
            }
          >
            <BookOpen />
            {active ? "Open notebooks" : "Manage projects"}
          </button>
        </div>
      </div>
      {active ? (
        <>
          <div className="wrap-anywhere">
            <strong>{active.name}</strong> · <code>{active.id}</code>
          </div>
          {page === "results" && (
            <div className="row">
              <button
                aria-pressed={view === "results"}
                onClick={() => setView("results")}
              >
                Registered
              </button>
              <button
                aria-pressed={view === "snapshots"}
                onClick={() => setView("snapshots")}
              >
                Local snapshots
              </button>
              {view === "results" && (
                <code className="muted wrap-anywhere">{context.registry}</code>
              )}
            </div>
          )}
          <Inventory
            key={active.id + view}
            root={"/history/" + active.id}
            view={view}
          />
        </>
      ) : (
        <section className="panel pad stack">
          <h2>
            {projects.length
              ? "Choose a research project"
              : "Start with a research project"}
          </h2>
          <p className="muted">
            Study history and local snapshots belong to a project. Registered
            results registered before are read from the old registry.
          </p>
          <div className="row">
            {projects.map((item) => (
              <button key={item.id} onClick={() => select(item.id)}>
                {item.name}
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
