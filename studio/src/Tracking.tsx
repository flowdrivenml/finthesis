import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  Copy,
  ExternalLink,
  FlaskConical,
  Play,
  SlidersHorizontal,
  Square,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import { ErrorNotice } from "./OperationControls";
import { PythonPreview } from "./PythonPreview";

type ServiceState = "stopped" | "starting" | "ready" | "failed";

type ServiceStatus = {
  state: ServiceState;
  url: string | null;
  pid: number | null;
  message: string;
  storage: string | null;
};

type PackageInfo = {
  name: string;
  installed: boolean;
  version: string | null;
};

type OptunaDatabase = {
  label: string;
  path: string;
  uri: string;
  exists: boolean;
};

type TrackingStatus = {
  environment: "testing" | "production";
  paths: {
    root: string;
    mlflow_db: string;
    mlflow_uri: string;
    artifact_root: string;
    optuna_db: string;
    optuna_uri: string;
  };
  packages: PackageInfo[];
  mlflow: ServiceStatus;
  optuna_dashboard: ServiceStatus;
  optuna_databases: OptunaDatabase[];
  install_hint: string;
};

function CopyPath({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="icon"
      title={`Copy ${label}`}
      aria-label={`Copy ${label}`}
      onClick={() => {
        void navigator.clipboard.writeText(value);
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      }}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
    </button>
  );
}

function StateBadge({ state }: { state: ServiceState }) {
  const cls =
    state === "ready"
      ? "status-active"
      : state === "failed"
        ? "status-stale"
        : "status-inactive";
  const text =
    state === "ready"
      ? "Running"
      : state === "starting"
        ? "Starting…"
        : state === "failed"
          ? "Failed"
          : "Stopped";
  return <strong className={cls}>{text}</strong>;
}

export default function Tracking({ context }: Workspace) {
  const client = useQueryClient();
  const initialTab =
    location.pathname === "/optuna" ||
    new URLSearchParams(location.search).get("tab") === "optuna"
      ? "optuna"
      : "mlflow";
  const [selectedDb, setSelectedDb] = useState("");

  const status = useQuery({
    queryKey: ["tracking", "status", context.environment],
    queryFn: ({ signal }) => api<TrackingStatus>("/tracking/status", signal),
    refetchInterval: 5000,
  });

  const refresh = () =>
    client.invalidateQueries({ queryKey: ["tracking", "status"] });

  const startMlflow = useMutation({
    mutationFn: () => post<ServiceStatus>("/tracking/mlflow/start", {}),
    onSuccess: refresh,
  });
  const stopMlflow = useMutation({
    mutationFn: () => post<ServiceStatus>("/tracking/mlflow/stop", {}),
    onSuccess: refresh,
  });
  const startOptuna = useMutation({
    mutationFn: () =>
      post<ServiceStatus>("/tracking/optuna/start", {
        db_path: selectedDb || null,
      }),
    onSuccess: refresh,
  });
  const stopOptuna = useMutation({
    mutationFn: () => post<ServiceStatus>("/tracking/optuna/stop", {}),
    onSuccess: refresh,
  });

  const data = status.data;
  const mlflowPkg = data?.packages.find((p) => p.name === "mlflow");
  const optunaPkg = data?.packages.find((p) => p.name === "optuna-dashboard");
  const missingAny = data?.packages.some((p) => !p.installed) ?? false;

  const exampleCode = `import optuna
from optuna_integration.mlflow import MLflowCallback

callback = MLflowCallback(
    tracking_uri="${data?.paths.mlflow_uri ?? "sqlite:///mlflow.db"}",
    metric_name="score",
    create_experiment=True,
)

def objective(trial):
    lookback = trial.suggest_int("lookback", 5, 60)
    return -abs(lookback - 20)

study = optuna.create_study(
    study_name="example-study",
    storage="${data?.paths.optuna_uri ?? "sqlite:///optuna.db"}",
    direction="maximize",
    load_if_exists=True,
)
study.optimize(objective, n_trials=20, callbacks=[callback])
`;

  return (
    <div className="stack">
      <div className="between">
        <div>
          <div className="eyebrow">Experiments · {context.environment}</div>
          <h1>{initialTab === "optuna" ? "Optuna" : "MLflow & Optuna"}</h1>
        </div>
      </div>

      <ErrorNotice
        error={
          status.error ||
          startMlflow.error ||
          stopMlflow.error ||
          startOptuna.error ||
          stopOptuna.error
        }
      />

      {missingAny && data && (
        <section className="panel pad stack">
          <h3>Optional tracking dependencies not installed</h3>
          <p className="muted">
            Install the optional tracking extra to enable MLflow and Optuna
            Dashboard locally:
          </p>
          <code className="mono">{data.install_hint}</code>
        </section>
      )}

      {data && (
        <div
          style={{
            display: "grid",
            gap: 16,
            gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))",
          }}
        >
          <section className="panel pad stack">
            <div className="between">
              <h2 className="row">
                <FlaskConical size={18} /> MLflow
              </h2>
              <StateBadge state={data.mlflow.state} />
            </div>
            <p className="muted">{data.mlflow.message}</p>
            <div className="stack" style={{ fontSize: 13 }}>
              <div className="between">
                <span className="muted">Tracking URI</span>
                <span className="row">
                  <code className="mono">{data.paths.mlflow_uri}</code>
                  <CopyPath value={data.paths.mlflow_uri} label="tracking URI" />
                </span>
              </div>
              <div className="between">
                <span className="muted">Artifact root</span>
                <span className="row">
                  <code className="mono">{data.paths.artifact_root}</code>
                  <CopyPath
                    value={data.paths.artifact_root}
                    label="artifact root"
                  />
                </span>
              </div>
            </div>
            <div className="row">
              {data.mlflow.state === "ready" && data.mlflow.url ? (
                <>
                  <a
                    className="primary op-link"
                    href={data.mlflow.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open MLflow <ExternalLink size={14} />
                  </a>
                  <button
                    disabled={stopMlflow.isPending}
                    onClick={() => stopMlflow.mutate()}
                  >
                    <Square size={14} /> Stop
                  </button>
                </>
              ) : (
                <button
                  className="primary"
                  disabled={!mlflowPkg?.installed || startMlflow.isPending}
                  onClick={() => startMlflow.mutate()}
                >
                  <Play size={14} />{" "}
                  {startMlflow.isPending ? "Starting…" : "Start MLflow"}
                </button>
              )}
            </div>
          </section>

          <section className="panel pad stack">
            <div className="between">
              <h2 className="row">
                <SlidersHorizontal size={18} /> Optuna Dashboard
              </h2>
              <StateBadge state={data.optuna_dashboard.state} />
            </div>
            <p className="muted">{data.optuna_dashboard.message}</p>
            <label className="stack" style={{ fontSize: 13 }}>
              <span className="muted">SQLite study database</span>
              <select
                value={selectedDb}
                onChange={(e) => setSelectedDb(e.target.value)}
              >
                {data.optuna_databases.map((db) => (
                  <option key={db.path} value={db.path}>
                    {db.label}
                    {db.exists ? "" : " (will create on start)"}
                  </option>
                ))}
              </select>
            </label>
            <div className="row">
              {data.optuna_dashboard.state === "ready" &&
              data.optuna_dashboard.url ? (
                <>
                  <a
                    className="primary op-link"
                    href={data.optuna_dashboard.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open Optuna Dashboard <ExternalLink size={14} />
                  </a>
                  <button
                    disabled={stopOptuna.isPending}
                    onClick={() => stopOptuna.mutate()}
                  >
                    <Square size={14} /> Stop
                  </button>
                </>
              ) : (
                <button
                  className="primary"
                  disabled={!optunaPkg?.installed || startOptuna.isPending}
                  onClick={() => startOptuna.mutate()}
                >
                  <Play size={14} />{" "}
                  {startOptuna.isPending ? "Starting…" : "Start Dashboard"}
                </button>
              )}
            </div>
          </section>
        </div>
      )}

      {data && (
        <section className="panel pad stack">
          <h3>Installed packages</h3>
          <div className="row" style={{ flexWrap: "wrap", gap: 12 }}>
            {data.packages.map((pkg) => (
              <span
                key={pkg.name}
                className="filter-chip"
                title={pkg.installed ? "Installed" : "Not installed"}
              >
                <span className="mono">{pkg.name}</span>
                <strong>{pkg.installed ? pkg.version : "missing"}</strong>
              </span>
            ))}
          </div>
        </section>
      )}

      <section className="panel pad stack">
        <h3>Quick start — Optuna + MLflow in Python</h3>
        <p className="muted">
          Notebooks launched from Studio automatically receive{" "}
          <code>MLFLOW_TRACKING_URI</code>, <code>MLFLOW_ARTIFACT_ROOT</code>,
          and <code>FINTHESIS_OPTUNA_STORAGE</code> for this environment.
        </p>
        <PythonPreview
          code={exampleCode}
          filename="optimize_and_track.py"
          title="optimize_and_track.py"
        />
      </section>
    </div>
  );
}
