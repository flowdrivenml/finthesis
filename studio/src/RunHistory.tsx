/** Runs kept by the old storage. Read only: nothing new is ever added. */
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";

type History = components["schemas"]["OldRuns"];

export default function RunHistory() {
  const found = useQuery({
    queryKey: ["run-history"],
    queryFn: ({ signal }) => api<History>("/run-history", signal),
  });
  return (
    <div className="stack">
      <h1>Run history</h1>
      <p className="muted">
        Runs from before the old storage was removed. They are only read.
        Experiments are in MLflow and Optuna.
      </p>
      {found.error && <p role="alert">{found.error.message}</p>}
      {found.data &&
        (found.data.runs.length ? (
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>What</th>
                <th>Name</th>
                <th>State</th>
                <th>Started</th>
              </tr>
            </thead>
            <tbody>
              {found.data.runs.map((run) => (
                <tr key={run.id}>
                  <td className="mono">{run.id}</td>
                  <td>{run.action}</td>
                  <td>{run.name}</td>
                  <td>{run.state}</td>
                  <td>{run.started}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>There are no old runs on this computer.</p>
        ))}
    </div>
  );
}
