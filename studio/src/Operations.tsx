import { OpenMonitor } from "./NativeMonitor";
import { RunMaintenance } from "./Administration";
import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, RefreshCw, Square, Workflow } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { RunPage } from "./RunEvidence";
import { Workflows } from "./WorkflowEditor";
import {
  type Nav,
  type Run,
  type Operation,
  title,
  stamp,
  ErrorNotice,
  Status,
  Facts,
} from "./OperationControls";
import "./Operations.css";
function phaseLabel(phase: string) {
  if (phase === "register.sqlite_writer_wait")
    return "Waiting for the SQLite writer";
  if (phase === "register.receipt_persistence")
    return "Saving registration receipt";
  return phase.replace(/^register[.]/, "Registration · ").replaceAll("_", " ");
}

function Registration({ item }: { item: Operation }) {
  return Object.entries(item.registrations ?? {}).map(([name, receipt]) => (
    <details key={name} open={receipt.registration !== "registered"}>
      <summary>
        {title(name)} · {phaseLabel(receipt.registration)}
      </summary>
      <p>
        SQLite transaction · {phaseLabel(receipt.transaction ?? "unknown")} ·{" "}
        {receipt.receipt_persisted ? "Receipt saved" : "Receipt unconfirmed"}
      </p>
      {receipt.registration !== "registered" && (
        <p className="op-warning">
          Review the run evidence before recovery. A committed transaction can
          survive an interrupted receipt write.
        </p>
      )}
      <Facts
        heading="Registration timings"
        items={Object.entries(receipt.registration_timings_ms).map(
          ([field, value]) => [
            title(field),
            Number(value).toLocaleString(undefined, {
              maximumFractionDigits: 2,
            }) + " ms",
          ],
        )}
      />
    </details>
  ));
}

function Activity({ value }: { value: unknown }) {
  if (!value || typeof value !== "object") return null;
  const data = value as { stages?: unknown; acquisition?: unknown };
  const stages = Array.isArray(data.stages)
    ? data.stages.filter(
        (
          stage,
        ): stage is {
          name: string;
          state: string;
          summary: string;
          phase: string;
        } =>
          stage &&
          typeof stage.name === "string" &&
          typeof stage.state === "string",
      )
    : [];
  const files = (data.acquisition ?? data) as {
    files?: Record<string, string>;
    requests?: { finished: string };
    total_requests?: string;
  };
  return (
    <>
      {stages.length > 0 && (
        <div className="op-flow panel">
          {stages.map((stage) => (
            <div key={stage.name}>
              <h3>{title(stage.name)}</h3>
              <Status state={stage.state} />
              <p className="muted">
                {phaseLabel(stage.phase)}
                {stage.summary && " · " + stage.summary}
              </p>
            </div>
          ))}
        </div>
      )}
      {files.files && files.requests && (
        <Facts
          heading={
            "Acquisition · " +
            files.requests.finished +
            " of " +
            files.total_requests +
            " requests"
          }
          items={Object.entries(files.files).map(([field, count]) => [
            title(field),
            count,
          ])}
        />
      )}
    </>
  );
}
function Monitor({ id, navigate }: { id: string } & Nav) {
  const [cancelConfirm, setCancelConfirm] = useState(false);
  const [emergencyConfirm, setEmergencyConfirm] = useState(false);
  const query = useQueryClient();
  const path = "/operations/" + encodeURIComponent(id);
  const status = useQuery({
    queryKey: ["operation", id],
    queryFn: ({ signal }) => api<Operation>(path, signal),
    retry: false,
    refetchInterval: (query) => (query.state.data?.active ? 1200 : false),
  });
  const stop = useMutation({
    mutationFn: () => post<Operation>(path + "/cancel"),
    onSuccess: (data) => query.setQueryData(["operation", id], data),
  });
  const emergency = useMutation({
    mutationFn: () => post<Operation>(path + "/emergency-stop"),
    onSuccess: (data) => query.setQueryData(["operation", id], data),
  });
  const item = status.data;
  useEffect(() => {
    if (item && !item.active) {
      void query.invalidateQueries({ queryKey: ["runs"] });
      void query.invalidateQueries({ queryKey: ["operations"] });
    }
  }, [item, query]);
  return (
    <section className="panel stack pad">
      <ErrorNotice error={status.error || stop.error || emergency.error} />
      {item && (
        <>
          <div className="between">
            <h2>
              {title(item.action)} · {item.reference}
            </h2>
            <Status state={item.state} />
          </div>
          <div className="between">
            <span className="muted">
              {title(item.environment)} · {stamp(item.started_at)} UTC
            </span>
            <div className="row">
              {item.active && item.monitored && (
                <OpenMonitor key={item.id} id={item.id} />
              )}
              {item.run_id && (
                <button onClick={() => navigate("/runs/" + item.run_id)}>
                  Run evidence <ChevronRight />
                </button>
              )}
              {item.active &&
                (emergencyConfirm ? (
                  <span className="row">
                    <span>
                      Shorten the shutdown grace period for this operation and
                      its managed processes? Verify retained evidence before
                      retrying.
                    </span>
                    <button
                      className="danger"
                      disabled={emergency.isPending}
                      onClick={() => {
                        emergency.mutate();
                        setEmergencyConfirm(false);
                      }}
                    >
                      Confirm emergency stop
                    </button>
                    <button onClick={() => setEmergencyConfirm(false)}>
                      Keep running
                    </button>
                  </span>
                ) : (
                  <button
                    className="danger"
                    disabled={emergency.isPending}
                    onClick={() => setEmergencyConfirm(true)}
                  >
                    Emergency stop
                  </button>
                ))}
              {item.active &&
                (cancelConfirm ? (
                  <span className="row">
                    <span>Interrupt and wait for cleanup?</span>
                    <button
                      className="danger"
                      disabled={stop.isPending}
                      onClick={() => {
                        stop.mutate();
                        setCancelConfirm(false);
                      }}
                    >
                      Confirm cancel
                    </button>
                    <button onClick={() => setCancelConfirm(false)}>
                      Keep running
                    </button>
                  </span>
                ) : (
                  <button
                    className="danger"
                    disabled={stop.isPending}
                    onClick={() => setCancelConfirm(true)}
                  >
                    <Square />
                    {stop.isPending ? "Waiting for cleanup…" : "Cancel"}
                  </button>
                ))}
            </div>
          </div>
          {item.events?.length ? (
            <div className="row">
              {item.events.map(([when, phase], index) => (
                <span className="mono muted" key={index}>
                  {stamp(when).slice(11)} · {phaseLabel(phase)}
                </span>
              ))}
            </div>
          ) : null}
          {item.monitor_warning && (
            <p className="op-warning" role="status">
              {item.monitor_warning}
            </p>
          )}
          {item.error && (
            <p className="op-warning" role="alert">
              {item.error}
            </p>
          )}
          {item.progress != null && (
            <>
              <Activity value={item.progress} />
              <details>
                <summary>Progress</summary>
                <pre>{JSON.stringify(item.progress, null, 2)}</pre>
              </details>
            </>
          )}
          <Registration item={item} />
          {item.result != null && (
            <details open>
              <summary>Result preview</summary>
              <pre>{JSON.stringify(item.result, null, 2)}</pre>
            </details>
          )}
        </>
      )}
    </section>
  );
}
function Runs({ navigate }: Nav) {
  const [search, setSearch] = useState("");
  const [operation, setOperation] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({
    search,
    operation,
    status,
    offset: String(offset),
    limit: "30",
  });
  type Page = {
    runs: (Run & { run_id: string; started_at: string })[];
    more: boolean;
  };
  const records = useQuery({
    queryKey: ["runs", params.toString()],
    queryFn: ({ signal }) => api<Page>("/runs?" + params, signal),
  });
  const history = useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) =>
      api<{ operations: Operation[] }>("/operations", signal),
    refetchInterval: 4000,
  });
  const items = history.data?.operations ?? [];
  const selected =
    new URLSearchParams(location.search).get("operation") ||
    items.find((item) => item.active)?.id;
  return (
    <>
      <div className="between">
        <h1>Runs</h1>
        <div className="row">
          <button
            onClick={() => {
              records.refetch();
              history.refetch();
            }}
          >
            <RefreshCw />
            Refresh
          </button>
          <button onClick={() => navigate("/workflows")}>
            <Workflow />
            Workflows
          </button>
        </div>
      </div>
      <ErrorNotice error={history.error || records.error} />
      {items.length > 0 && (
        <label className="row">
          Studio session
          <select
            value={selected ?? ""}
            onChange={(event) =>
              navigate(
                event.target.value
                  ? "/runs?operation=" + event.target.value
                  : "/runs",
              )
            }
          >
            <option value="">Recent operations</option>
            {items.map((item) => (
              <option key={item.id} value={item.id}>
                {stamp(item.started_at)} · {item.action} · {item.reference} ·{" "}
                {item.state}
              </option>
            ))}
          </select>
        </label>
      )}
      {selected && <Monitor key={selected} id={selected} navigate={navigate} />}
      <RunMaintenance />
      <section className="panel stack pad">
        <div>
          <h2>Registry history</h2>
          <p className="muted">
            Indexed runs persist across sessions. A running record alone cannot
            prove process liveness.
          </p>
        </div>
        <div className="row">
          <input
            aria-label="Search runs"
            type="search"
            placeholder="ID, action or recipe"
            value={search}
            maxLength={160}
            onChange={(event) => {
              setSearch(event.target.value);
              setOffset(0);
            }}
          />
          <select
            aria-label="Operation"
            value={operation}
            onChange={(event) => {
              setOperation(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All workflows</option>
            {["pipeline", "acquisition", "normalize", "merge", "convert"].map(
              (value) => (
                <option key={value} value={value}>
                  {title(value)}
                </option>
              ),
            )}
          </select>
          <select
            aria-label="Run status"
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All states</option>
            {[
              "running",
              "completed",
              "partial",
              "stopped",
              "unknown",
              "failed",
              "blocked",
              "interrupted",
              "cancelled",
              "prepared",
            ].map((value) => (
              <option key={value} value={value}>
                {title(value)}
              </option>
            ))}
          </select>
        </div>
        {records.isFetching && <p role="status">Loading runs…</p>}
        {records.data?.runs.length === 0 && (
          <p>
            No indexed runs match this view. Validation and planning may only
            appear in the Studio session above.
          </p>
        )}
        {!!records.data?.runs.length && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Workflow</th>
                  <th>Recipe</th>
                  <th>State</th>
                  <th>Started · UTC</th>
                  <th>Elapsed</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {records.data.runs.map((run) => (
                  <tr key={run.run_id}>
                    <td>
                      <button
                        title={run.run_id}
                        onClick={() => navigate("/runs/" + run.run_id)}
                      >
                        {run.operation} · {run.action} <ChevronRight />
                      </button>
                    </td>
                    <td className="mono">{run.recipe || "—"}</td>
                    <td>
                      <Status state={run.status} />
                    </td>
                    <td>{stamp(run.started_at)}</td>
                    <td>{run.elapsed}</td>
                    <td>{run.outcome || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {(offset > 0 || records.data?.more) && (
          <div className="between">
            <button
              disabled={offset === 0}
              onClick={() => setOffset(offset - 30)}
            >
              Previous
            </button>
            Page {offset / 30 + 1}
            <button
              disabled={!records.data?.more}
              onClick={() => setOffset(offset + 30)}
            >
              Next
            </button>
          </div>
        )}
      </section>
    </>
  );
}

export default function Operations(props: Workspace) {
  const { page, navigate } = props;
  const run = location.pathname.split("/")[2];
  return (
    <div className="op-workspace stack">
      {page === "workflows" ? (
        <Workflows {...props} />
      ) : run ? (
        <RunPage run={run} navigate={navigate} />
      ) : (
        <Runs navigate={navigate} />
      )}
    </div>
  );
}
