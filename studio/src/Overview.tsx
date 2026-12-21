import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Download,
  FolderInput,
  FlaskConical,
  RefreshCw,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import portrait from "../../docs/content/assets/branding/portrait-small.webp";

type Summary = {
  registered: string;
  with_history: string;
  exchanges: string;
  storage: Record<string, [string | null, string]>;
};
type Run = {
  run_id: string;
  operation: string;
  recipe: string | null;
  status: string;
  started_at: string;
};
type Operation = {
  id: string;
  action: string;
  reference: string;
  state: string;
  active: boolean;
};
export function Synthetic({ navigate }: { navigate: Workspace["navigate"] }) {
  const client = useQueryClient();
  const task = useMutation({
    mutationFn: () => post<{ key: string }>("/datasets/synthetic"),
    onSuccess(row) {
      void client.invalidateQueries({ queryKey: ["datasets"] });
      navigate("/datasets/Merged/" + encodeURIComponent(row.key));
    },
  });
  return (
    <>
      <button
        className="primary"
        disabled={task.isPending}
        onClick={() => task.mutate()}
      >
        <FlaskConical />
        {task.isPending ? "Preparing sample…" : "Try synthetic data"}
      </button>
      {task.error && <p role="alert">{task.error.message}</p>}
    </>
  );
}
export default function Overview({
  context,
  navigate,
  projects,
  select,
}: Workspace) {
  const id = context.registry;
  const summary = useQuery({
    queryKey: ["datasets", id, "summary"],
    queryFn: ({ signal }) => api<Summary>("/datasets/summary", signal),
  });
  const runs = useQuery({
    queryKey: ["overview", id, "runs"],
    queryFn: ({ signal }) => api<{ runs: Run[] }>("/runs?limit=5", signal),
    refetchInterval: 30000,
  });
  const tasks = useQuery({
    queryKey: ["overview", id, "tasks"],
    queryFn: ({ signal }) =>
      api<{ operations: Operation[] }>("/operations", signal),
    refetchInterval: 5000,
  });
  const active = tasks.data?.operations.filter((t) => t.active);
  const empty =
    summary.data?.with_history === "0" &&
    Object.values(summary.data.storage).every(
      ([size, unknown]) => size === "0" && unknown === "0",
    );
  return (
    <div className="stack">
      <div className="between">
        <div>
          <h1>Overview</h1>
          <p className="muted mt-2">
            Local registry · {context.environment}{" "}
            <span className="mono">{id ?? "unavailable"}</span>
          </p>
        </div>
        <button
          onClick={() =>
            [summary, runs, tasks].forEach((q) => void q.refetch())
          }
        >
          <RefreshCw />
          Refresh
        </button>
      </div>
      {[summary, runs, tasks].map(
        (q, i) =>
          q.error && (
            <p key={i} role="alert">
              {q.data ? "Last known data. " : ""}
              {q.error.message}
            </p>
          ),
      )}
      {summary.data && (
        <section className="panel pad relative overflow-hidden">
          <div className="stack relative z-1 max-w-3xl">
            <div>
              <span className="eyebrow">Historical data</span>
              <h2
                className="mt-2"
                style={{ fontFamily: "var(--serif)", fontSize: "28px" }}
              >
                {empty
                  ? "Every thesis begins with data."
                  : summary.data.with_history === "0"
                    ? "Explore registered datasets"
                    : summary.data.with_history + " instruments with history"}
              </h2>
            </div>
            {empty ? (
              <p className="max-w-lg">
                Start with three synthetic events saved to this registry,
                register your own recordings or review a Bybit pipeline. Running
                it downloads exchange archives and writes raw files and Parquet
                datasets to disk.
              </p>
            ) : (
              <p>
                {summary.data.registered} registered instruments ·{" "}
                {summary.data.exchanges} exchanges
              </p>
            )}
            <div className="row">
              {empty ? (
                <Synthetic navigate={navigate} />
              ) : (
                <button
                  className="primary"
                  onClick={() => navigate("/datasets")}
                >
                  Explore datasets <ArrowRight />
                </button>
              )}
              <button
                onClick={() =>
                  navigate("/workflows?family=pipeline&recipe=bybit_quickstart")
                }
              >
                <Download />
                Run the Bybit example
              </button>
              <button
                onClick={() => navigate("/workflows?family=registration")}
              >
                <FolderInput />
                Register my data
              </button>
            </div>
          </div>
          {empty && (
            <img
              alt=""
              src={portrait}
              className="absolute right-0 bottom-0 h-full hidden xl:block opacity-55"
            />
          )}
        </section>
      )}
      {active && active.length > 0 && (
        <section className="panel pad stack">
          <h2>Active operations</h2>
          {active.map((t) => (
            <div className="between" key={t.id}>
              <b>
                {t.action} · {t.reference}
              </b>
              <button onClick={() => navigate("/workflows")}>
                {t.state}
                <ArrowRight />
              </button>
            </div>
          ))}
        </section>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(260px,1fr)]">
        <section className="panel">
          <div className="pad between">
            <h2>Recent runs</h2>
            <button onClick={() => navigate("/runs")}>
              All runs <ArrowRight />
            </button>
          </div>
          {runs.data?.runs.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Activity</th>
                    <th>Started</th>
                    <th>Recorded status</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.data.runs.map((r) => (
                    <tr key={r.run_id}>
                      <td>
                        <button
                          onClick={() =>
                            navigate("/runs/" + encodeURIComponent(r.run_id))
                          }
                        >
                          {r.recipe || r.operation}
                        </button>
                      </td>
                      <td>{r.started_at}</td>
                      <td>{r.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="pad muted">
              {runs.isLoading
                ? "Loading…"
                : runs.error
                  ? "History unavailable"
                  : "No recorded runs in this registry."}
            </p>
          )}
        </section>
        <section className="panel pad stack">
          <div className="between">
            <h2>Research projects</h2>
            <button
              aria-label="All projects"
              onClick={() => navigate("/projects")}
            >
              <ArrowRight />
            </button>
          </div>
          {projects.slice(0, 6).map((p) => (
            <button
              key={p.id}
              onClick={() => {
                select(p.id);
                navigate("/projects/" + p.id);
              }}
            >
              {p.name}
              <span className="muted ml-auto">
                {p.notebooks.length} notebooks
              </span>
            </button>
          ))}
          {!projects.length && (
            <button onClick={() => navigate("/projects")}>
              Create a project
            </button>
          )}
        </section>
      </div>
      <p className="muted">
        Production and Testing have independent registry identities. Launch a
        separate Studio instance to change environment.
      </p>
    </div>
  );
}
