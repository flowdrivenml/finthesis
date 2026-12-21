import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { api } from "./api";
import {
  Facts,
  Status,
  Submit,
  title,
  ErrorNotice,
  type Nav,
  type Run,
} from "./OperationControls";
type Fields = [string, string][];
type Table = {
  title: string;
  columns: string[];
  records: string[][];
  total: number;
};
type Detail = {
  run: Run & { identity: string };
  identity: Fields;
  timing: Fields;
  lifecycle: Fields;
  attempts: Table;
  attempt_evidence: Table;
  children: Table;
  resources: Table[];
  artifacts: Fields;
  messages: string[];
  commands: string[];
  parent: string | null;
};
type Report = {
  title: string;
  identity: Fields;
  status: string;
  lifecycle: Fields;
  inputs: Fields;
  outputs: Fields;
  tables: Table[];
  artifacts: Fields;
  diagnostics: string[];
  unknown_fields: string[];
  machine_command: string;
};
type Logs = {
  events: string[][];
  streams: { name: string; content: string; truncated: boolean }[];
  truncated: boolean;
  notice: string;
  history_removed: boolean;
};
type Diagnostics = {
  notices: string[];
  more: boolean;
  entries: {
    severity: string;
    message: string;
    stage: string;
    source: string;
    line: number;
    resolution: string;
  }[];
  stages: { name: string; state: string; child: string; phase: string }[];
};

function EvidenceTable({ table }: { table: Table }) {
  if (!table.total) return null;
  return (
    <div>
      <h3>
        {table.title} · {table.total}
      </h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {table.columns.map((name, i) => (
                <th key={i}>{name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.records.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.total > table.records.length && (
        <p className="muted">
          Showing the first {table.records.length} records.
        </p>
      )}
    </div>
  );
}
function Messages({ items }: { items: string[] }) {
  return (
    <>
      {items.map((message, i) => (
        <p key={i} className="op-warning">
          {message}
        </p>
      ))}
    </>
  );
}
type StageInfo = {
  state: string;
  phase?: string;
  summary?: string;
  started_at?: string;
  finished_at?: string;
};
function PipelineStatus({ identity }: { identity: string }) {
  const [visible, toggle] = useState(false);
  const status = useQuery({
    queryKey: ["pipeline-status", identity],
    queryFn: ({ signal }) =>
      api<{ stages: Record<string, StageInfo>; state: string; index: string }>(
        "/operations/pipelines/" + encodeURIComponent(identity) + "/status",
        signal,
      ),
    enabled: visible,
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 1500 : false,
  });
  return (
    <section className="stack">
      <div>
        <button aria-expanded={visible} onClick={() => toggle(!visible)}>
          Pipeline status
        </button>
      </div>
      {visible && (
        <>
          <ErrorNotice error={status.error} />
          {status.data && (
            <>
              <p>
                {status.data.index} · {status.data.state}
              </p>
              <div className="op-flow panel">
                {Object.entries(status.data.stages).map(([name, stage]) => (
                  <div key={name}>
                    <h3>{title(name)}</h3>
                    <Status state={stage.state} />
                    <p>
                      {stage.phase} · {stage.summary}
                    </p>
                    <small className="muted">
                      {[stage.started_at, stage.finished_at]
                        .filter(Boolean)
                        .join(" → ")}
                    </small>
                  </div>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}

function DetailView({ detail, navigate }: { detail: Detail } & Nav) {
  const run = detail.run;
  const family = run.operation.toLowerCase();
  const [partial, allow] = useState(false);
  const prepared =
    run.action.toLowerCase() === "prepare" &&
    ["normalize", "merge", "convert"].includes(family) &&
    ["complete", "completed", "prepared", "generated", "success"].includes(
      run.status,
    );
  const recovery =
    family === "pipeline"
      ? "resume"
      : ["normalize", "merge"].includes(family)
        ? "register"
        : "";
  return (
    <>
      <div className="between">
        <h2>
          {run.operation} · {run.recipe || run.action}
        </h2>
        <Status state={run.status} />
      </div>
      {run.liveness && (
        <p className="op-warning">
          Process liveness {run.liveness}. An indexed run alone cannot establish
          that the process is active.
        </p>
      )}
      {detail.parent && (
        <button onClick={() => navigate("/runs/" + detail.parent)}>
          Open parent run · {detail.parent}
        </button>
      )}
      <Facts heading="Processing and publication" items={detail.lifecycle} />
      <Messages items={detail.messages} />
      {family === "pipeline" && <PipelineStatus identity={run.identity} />}
      {prepared && (
        <section className="stack">
          <h3>Execute retained preparation</h3>
          <p>
            Review and run this exact batch or job. The source must still be
            available in the original registry.
          </p>
          {family === "normalize" && (
            <label className="row">
              <input
                type="checkbox"
                checked={partial}
                onChange={(event) => allow(event.target.checked)}
              />
              Allow partial registration
            </label>
          )}
          <Submit
            key={run.identity + partial}
            request={{
              family,
              reference: run.identity,
              action: "execute",
              allow_partial: partial,
            }}
            navigate={navigate}
          />
        </section>
      )}
      {!prepared &&
        recovery &&
        !["running", "complete", "completed", "success", "registered"].includes(
          run.status,
        ) && (
          <section className="stack">
            <h3>Recovery</h3>
            <p className="muted">
              {recovery === "register"
                ? "Use only after physical verification when registration is pending. Forge checks the retained execution intent."
                : "Review this pipeline using its retained evidence. Processing stages may have artifacts without a separate child run."}
            </p>
            <Submit
              request={{ family, reference: run.identity, action: recovery }}
              navigate={navigate}
            />
          </section>
        )}
      <Facts heading="Run identity" items={detail.identity} />
      <Facts heading="Timing" items={detail.timing} />
      {[
        detail.attempts,
        detail.attempt_evidence,
        detail.children,
        ...detail.resources,
      ].map((table, i) => (
        <EvidenceTable key={i} table={table} />
      ))}
      <Facts heading="Retained artifacts" items={detail.artifacts} />
      {detail.commands.length > 0 && (
        <details>
          <summary>Inspect in the terminal</summary>
          <pre>{detail.commands.join("\n")}</pre>
        </details>
      )}
    </>
  );
}
function ReportView({ report }: { report: Report }) {
  return (
    <>
      <div className="between">
        <h2>{report.title}</h2>
        <Status state={report.status} />
      </div>
      <Messages items={report.diagnostics} />
      <Facts heading="Identity" items={report.identity} />
      <Facts heading="Lifecycle" items={report.lifecycle} />
      <Facts heading="Inputs" items={report.inputs} />
      <Facts heading="Outputs" items={report.outputs} />
      {report.tables.map((table, i) => (
        <EvidenceTable key={i} table={table} />
      ))}
      <Facts heading="Evidence" items={report.artifacts} />
      {report.unknown_fields.length > 0 && (
        <p className="muted">
          Additional fields · {report.unknown_fields.join(", ")}
        </p>
      )}
      {report.machine_command && <code>{report.machine_command}</code>}
    </>
  );
}
function LogView({ logs }: { logs: Logs }) {
  const [filter, setFilter] = useState("");
  const matches = (value: string) =>
    value.toLowerCase().includes(filter.toLowerCase());
  const events = logs.events.filter((row) => matches(row.join(" ")));
  return (
    <>
      <input
        type="search"
        aria-label="Search loaded logs"
        value={filter}
        placeholder="Search loaded events and output"
        onChange={(event) => setFilter(event.target.value)}
      />
      {logs.notice && <p className="op-warning">{logs.notice}</p>}
      {(logs.history_removed ||
        logs.truncated ||
        logs.streams.some((s) => s.truncated)) && (
        <p className="op-warning">
          History is partial. Some output was truncated or removed.
        </p>
      )}
      {!logs.events.length && !logs.streams.length && (
        <p className="muted">No retained logs available.</p>
      )}
      {logs.events.length > 0 && (
        <div>
          <h3>
            Events · {events.length} of {logs.events.length}
          </h3>
          <pre>{events.map((row) => row.join("  ")).join("\n")}</pre>
        </div>
      )}
      {logs.streams.map((stream, i) => (
        <div key={i}>
          <h3>{stream.name}</h3>
          <pre>
            {stream.content.split("\n").filter(matches).join("\n") ||
              "No matching output."}
          </pre>
        </div>
      ))}
    </>
  );
}
function DiagnosticView({ page }: { page: Diagnostics }) {
  const [stage, setStage] = useState("");
  const [severity, setSeverity] = useState("");
  const shown = page.entries.filter(
    (item) =>
      (!stage || item.stage === stage) &&
      (!severity || item.severity === severity),
  );
  return (
    <>
      <div>
        <h2>Diagnostic coverage</h2>
        <p className="muted">
          {page.more || page.notices.length
            ? "Partial evidence. "
            : "Bounded evidence scan. "}
          Missing reports and logs cannot establish success.
        </p>
      </div>
      <Messages items={page.notices} />
      <Facts
        heading="Reported stages"
        items={page.stages.map((s) => [
          s.name,
          [s.state, s.phase, s.child].filter(Boolean).join(" · "),
        ])}
      />
      <div className="row">
        <select
          aria-label="Filter by stage"
          value={stage}
          onChange={(event) => setStage(event.target.value)}
        >
          <option value="">All stages</option>
          {[...new Set(page.entries.map((item) => item.stage))].map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <select
          aria-label="Filter by severity"
          value={severity}
          onChange={(event) => setSeverity(event.target.value)}
        >
          <option value="">All severities</option>
          {[...new Set(page.entries.map((item) => item.severity))].map(
            (name) => (
              <option key={name}>{name}</option>
            ),
          )}
        </select>
        <span className="muted">
          {shown.length} of {page.entries.length} loaded
        </span>
      </div>
      {!shown.length && <p>No matching entries in the loaded evidence.</p>}
      {shown.map((entry, i) => (
        <article key={i} className="op-diagnostic">
          <div className="row">
            <Status state={entry.severity} />
            {entry.stage}
            <code>
              {entry.source} {entry.line}
            </code>
          </div>
          <p>{entry.message}</p>
          <p className="muted">{entry.resolution}</p>
        </article>
      ))}
      {page.more && (
        <p className="op-warning">
          Additional evidence remains. Raise the record limit or inspect the
          retained source in the execution directory.
        </p>
      )}
    </>
  );
}
export function RunPage({ run, navigate }: { run: string } & Nav) {
  const [view, setView] = useState("show");
  const [limit, setLimit] = useState(100);
  const record = useQuery({
    queryKey: ["run", run, view, limit],
    queryFn: ({ signal }) =>
      api<Detail | Report | Logs | Diagnostics>(
        "/runs/" +
          encodeURIComponent(run) +
          "?view=" +
          view +
          "&limit=" +
          limit,
        signal,
      ),
    retry: false,
  });
  const data = record.data;
  return (
    <>
      <div className="between">
        <button onClick={() => navigate("/runs")}>
          <ArrowLeft />
          Runs
        </button>
        <button onClick={() => record.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <div>
        <h1>Run evidence</h1>
        <code>{run}</code>
      </div>
      <div className="row">
        {["show", "report", "diagnostics", "logs"].map((item) => (
          <button
            key={item}
            aria-pressed={item === view}
            onClick={() => setView(item)}
          >
            {item === "show" ? "Overview" : title(item)}
          </button>
        ))}
        {(view === "logs" || view === "diagnostics") && (
          <label>
            Record limit{" "}
            <select
              value={limit}
              onChange={(event) => setLimit(Number(event.target.value))}
            >
              {[25, 100, 250, 500].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      <ErrorNotice error={record.error} />
      {record.isFetching && <p role="status">Reading retained evidence…</p>}
      {data && (
        <div className="panel pad stack">
          {"run" in data ? (
            <DetailView detail={data} navigate={navigate} />
          ) : "streams" in data ? (
            <LogView logs={data} />
          ) : "entries" in data ? (
            <DiagnosticView page={data} />
          ) : (
            <ReportView report={data} />
          )}
        </div>
      )}
    </>
  );
}

export function RetainedEvidence({ run }: { run: string }) {
  const [view, change] = useState("report");
  const record = useQuery({
    queryKey: ["retained", run, view],
    queryFn: ({ signal }) =>
      api<Report | Logs | { settings: object }>(
        "/admin/retained?run=" + encodeURIComponent(run) + "&view=" + view,
        signal,
      ),
    retry: false,
  });
  const data = record.data;
  return (
    <div className="stack">
      <div className="row">
        {["report", "logs", "settings"].map((name) => (
          <button
            key={name}
            onClick={() => change(name)}
            aria-pressed={name === view}
          >
            {name === "settings" ? "Pipeline snapshots" : title(name)}
          </button>
        ))}
      </div>
      <ErrorNotice error={record.error} />
      {data &&
        ("settings" in data ? (
          <pre className="overflow-auto">
            {JSON.stringify(data.settings, null, 2)}
          </pre>
        ) : "streams" in data ? (
          <LogView logs={data} />
        ) : (
          <ReportView report={data} />
        ))}
    </div>
  );
}
