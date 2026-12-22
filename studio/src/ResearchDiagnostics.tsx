import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Square } from "lucide-react";
import { api, post } from "./api";

type ServiceStatus = {
  state: "stopped" | "starting" | "ready" | "failed";
  url: string | null;
  pid: number | null;
  message: string;
  owner: "studio" | "none";
  is_snapshot: boolean;
  snapshot_at: string | null;
  study_name: string | null;
  project_name: string | null;
};

type DiagnosticsEntry = {
  name: string;
  kind: "service" | "library";
  installed: boolean;
  version: string | null;
  location: string | null;
  status: ServiceStatus | null;
  storage: string | null;
  artifact_dir: string | null;
};

type ResearchDiagnosticsData = {
  environment: "testing" | "production";
  paths: {
    root: string;
    mlflow_db: string;
    mlflow_uri: string;
    artifact_root: string;
    artifact_dir: string;
  };
  entries: DiagnosticsEntry[];
};

export function ResearchDiagnostics() {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);

  const query = useQuery({
    queryKey: ["tracking", "diagnostics"],
    enabled: open,
    queryFn: ({ signal }) =>
      api<ResearchDiagnosticsData>("/tracking/diagnostics", signal),
  });

  const refresh = () =>
    client.invalidateQueries({ queryKey: ["tracking", "diagnostics"] });

  const stopMlflow = useMutation({
    mutationFn: () => post("/tracking/mlflow/stop", {}),
    onSuccess: refresh,
  });
  const restartMlflow = useMutation({
    mutationFn: async () => {
      await post("/tracking/mlflow/stop", {});
      return post("/tracking/mlflow/open", {});
    },
    onSuccess: refresh,
  });
  const stopOptuna = useMutation({
    mutationFn: () => post("/tracking/optuna/stop", {}),
    onSuccess: refresh,
  });

  return (
    <details
      className="panel pad"
      open={open}
      onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
    >
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>
        Research services
      </summary>
      {open && (
        <div className="stack" style={{ marginTop: 12 }}>
          <div className="between">
            <span className="muted" style={{ fontSize: 13 }}>
              Runtime availability, storage paths, and managed loopback
              services.
            </span>
            <button
              type="button"
              disabled={query.isFetching}
              onClick={() => void query.refetch()}
            >
              <RefreshCw size={14} /> Refresh
            </button>
          </div>
          {query.error && <p role="alert">{query.error.message}</p>}
          {query.data?.entries.map((entry) => {
            const isService = entry.kind === "service";
            const running = entry.status?.state === "ready";
            const isMlflow = entry.name === "MLflow";
            const isOptunaDash = entry.name === "Optuna Dashboard";
            return (
              <details
                key={entry.name}
                style={{
                  borderTop: "1px solid var(--line)",
                  paddingTop: 8,
                }}
              >
                <summary
                  className="between"
                  style={{ cursor: "pointer", listStyle: "none" }}
                >
                  <span className="row">
                    <strong>{entry.name}</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {isService ? "Service" : "Python library"}
                    </span>
                  </span>
                  <span className="row" style={{ fontSize: 13 }}>
                    <span className="mono muted">
                      {entry.installed
                        ? (entry.version ?? "installed")
                        : "missing"}
                    </span>
                    {entry.status && (
                      <strong
                        className={
                          entry.status.state === "ready"
                            ? "status-active"
                            : entry.status.state === "failed"
                              ? "status-stale"
                              : "status-inactive"
                        }
                      >
                        {entry.status.state}
                      </strong>
                    )}
                  </span>
                </summary>
                <div
                  className="stack muted"
                  style={{ marginTop: 8, fontSize: 13, paddingLeft: 12 }}
                >
                  {entry.location && (
                    <span>
                      Location:{" "}
                      <code className="mono wrap-anywhere">
                        {entry.location}
                      </code>
                    </span>
                  )}
                  {entry.storage && (
                    <span>
                      Storage:{" "}
                      <code className="mono wrap-anywhere">
                        {entry.storage}
                      </code>
                    </span>
                  )}
                  {entry.artifact_dir && (
                    <span>
                      Artifacts:{" "}
                      <code className="mono wrap-anywhere">
                        {entry.artifact_dir}
                      </code>
                    </span>
                  )}
                  {entry.status && (
                    <>
                      <span>
                        Status: {entry.status.message}
                        {entry.status.owner === "studio" && entry.status.pid
                          ? ` (owned, PID ${entry.status.pid})`
                          : ""}
                      </span>
                      {entry.status.is_snapshot && entry.status.study_name && (
                        <span>
                          Snapshot: {entry.status.study_name}
                          {entry.status.project_name
                            ? ` (${entry.status.project_name})`
                            : ""}
                          {entry.status.snapshot_at
                            ? ` · ${entry.status.snapshot_at}`
                            : ""}
                        </span>
                      )}
                      {entry.status.url && running && (
                        <a
                          href={entry.status.url}
                          target="_blank"
                          rel="noreferrer"
                          style={{ color: "var(--cyan)" }}
                        >
                          Open loopback URL ↗
                        </a>
                      )}
                      {(isMlflow || isOptunaDash) && (
                        <div className="row">
                          {isMlflow && (
                            <button
                              type="button"
                              disabled={restartMlflow.isPending}
                              onClick={() => restartMlflow.mutate()}
                            >
                              <RefreshCw size={14} /> Restart
                            </button>
                          )}
                          {running && (
                            <button
                              type="button"
                              disabled={
                                isMlflow
                                  ? stopMlflow.isPending
                                  : stopOptuna.isPending
                              }
                              onClick={() =>
                                isMlflow
                                  ? stopMlflow.mutate()
                                  : stopOptuna.mutate()
                              }
                            >
                              <Square size={14} /> Stop
                            </button>
                          )}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </details>
            );
          })}
        </div>
      )}
    </details>
  );
}
