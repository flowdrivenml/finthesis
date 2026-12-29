import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { Place } from "./OpenIn";
import {
  amount,
  outcomeName,
  took,
  when,
  type Run,
  type Schema,
} from "./types";

function Chart({ points }: { points: [string, number][] }) {
  const values = points.map((p) => p[1]);
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const line = values
    .map(
      (v, i) =>
        `${(i / (values.length - 1)) * 600},${150 - ((v - low) / span) * 140}`,
    )
    .join(" ");
  return (
    <svg
      className="code-chart"
      viewBox="0 0 600 155"
      role="img"
      aria-label={`${values.length} values from ${points[0][0]} to ${points.at(-1)![0]}, between ${low} and ${low + span}`}
    >
      <polyline points={line} fill="none" />
    </svg>
  );
}

function Result({ base, name }: { base: string; name: string }) {
  const table = useQuery({
    queryKey: ["programs", "result", base, name],
    queryFn: ({ signal }) =>
      api<Schema["Table"]>(
        base.replace("?", "/result?") + "&name=" + encodeURIComponent(name),
        signal,
      ),
  });
  if (table.error) return <p role="alert">{table.error.message}</p>;
  if (!table.data) return <p role="status">Reading {name}…</p>;
  const { columns, rows, total, chart } = table.data;
  return (
    <section aria-label={name}>
      <p>
        <span className="mono">{name}</span>
        <span className="muted">
          {" "}
          · {total.toLocaleString("en")} rows
          {total > rows.length && `, the first ${rows.length} shown`}
        </span>
      </p>
      {chart && chart.length > 1 && <Chart points={chart} />}
      <div className="code-table" tabIndex={0} role="group" aria-label="Rows">
        <table>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column}>{column}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((value, j) => (
                  <td key={j} className="mono">
                    {value ?? <span className="muted">empty</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function verdict(run: Run) {
  if (run.problem) return run.problem.title;
  if (run.outcome === "running")
    return run.phase === "building" ? "Building…" : "Running…";
  if (run.outcome === "finished") return "It worked";
  return outcomeName[run.outcome];
}

/** One kept run: how it ended, what it measured, its results and log. */
export function RunView({
  project,
  program,
  run,
  size,
  deleted,
  open,
}: {
  project: string;
  program: string;
  run: Run;
  size: number;
  deleted: () => void;
  open?: { name: string; at: (place: Place) => void };
}) {
  const [deleting, setDeleting] = useState(false);
  const running = run.outcome === "running";
  const base = `/projects/${project}/programs?program=${encodeURIComponent(program)}&number=${run.number}`;
  const log = useQuery({
    queryKey: ["programs", "log", base, run.outcome],
    queryFn: ({ signal }) =>
      api<Schema["RunLog"]>(base.replace("?", "/log?"), signal),
    refetchInterval: running ? 1000 : false,
  });
  const client = useQueryClient();
  const remove = useMutation({
    mutationFn: () =>
      post<Schema["Freed"]>("/projects/" + project + "/programs/delete", {
        program,
        number: run.number,
      }),
    async onSuccess() {
      deleted();
      await client.invalidateQueries({ queryKey: ["programs", project] });
    },
  });
  const problem = run.problem;
  const place =
    problem?.file && problem.file + (problem.line ? `:${problem.line}` : "");
  return (
    <div className="stack">
      <div
        className={"code-verdict is-" + run.outcome}
        role={running ? "status" : undefined}
      >
        <h3>{verdict(run)}</h3>
        {running && <p>You can keep working. It goes on in the background.</p>}
        {problem?.detail && <p>{problem.detail}</p>}
        {place && (
          <p>
            In <span className="mono">{problem.file}</span>
            {problem.line ? `, line ${problem.line}` : ""}.{" "}
            {open && (
              <button
                onClick={() =>
                  open.at({
                    file: problem.file!,
                    line: problem.line,
                    column: problem.column,
                  })
                }
              >
                Show in {open.name}
              </button>
            )}
          </p>
        )}
        {problem?.original && (
          <pre tabIndex={0} aria-label="What the tool said">
            {problem.original}
          </pre>
        )}
        {run.warnings.map((warning) => (
          <p key={warning}>{warning}</p>
        ))}
      </div>
      {!running && (
        <dl className="facts">
          {run.seconds != null && (
            <div>
              <dt>Time</dt>
              <dd>{took(run.seconds)}</dd>
            </div>
          )}
          {run.build_seconds != null && (
            <div>
              <dt>Building</dt>
              <dd>{took(run.build_seconds)}</dd>
            </div>
          )}
          {run.peak_memory != null && (
            <div>
              <dt>Most memory used</dt>
              <dd>{amount(run.peak_memory)}</dd>
            </div>
          )}
          <div>
            <dt>Code</dt>
            <dd className="mono">
              {run.code.commit
                ? run.code.commit.slice(0, 8) +
                  (run.code.changed ? " with changes" : "")
                : run.code.fingerprint.slice(7, 15) || "not read"}
            </dd>
          </div>
        </dl>
      )}
      {run.results.map((result) => (
        <Result key={result.name} base={base} name={result.name} />
      ))}
      <details open={running || run.outcome !== "finished"}>
        <summary>Log</summary>
        {log.data?.cut && (
          <p className="muted">Only the end of the log is shown.</p>
        )}
        <pre className="code-log" tabIndex={0} aria-label="Log">
          {log.data?.text || "Nothing was printed."}
        </pre>
      </details>
      <p className="muted">
        {running
          ? "Started " + when(run.started)
          : "Kept with the exact data and code. " + when(run.started)}
        {" · "}
        {run.data.map((d) => `${d.id}, version ${d.version}`).join("; ") ||
          "no data"}
      </p>
      {!running &&
        (deleting ? (
          <div className="row">
            <span>
              Delete run {run.number}? This frees {amount(size)}.
            </span>
            <button
              className="code-danger"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete
            </button>
            <button onClick={() => setDeleting(false)}>Keep it</button>
          </div>
        ) : (
          <div className="row">
            <button onClick={() => setDeleting(true)}>Delete this run</button>
          </div>
        ))}
      {remove.error && <p role="alert">{remove.error.message}</p>}
    </div>
  );
}
