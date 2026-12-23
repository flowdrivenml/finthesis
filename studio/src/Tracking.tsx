import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ExternalLink, RefreshCw, Search } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { ErrorNotice } from "./OperationControls";
import { editorTab } from "./notebooks";
import { PinButton } from "./PinButton";
import { formatRelativeTime } from "./format";

type ServiceStatus = {
  state: "stopped" | "starting" | "ready" | "failed";
  url: string | null;
  message: string;
  is_snapshot: boolean;
  snapshot_at: string | null;
};

type ManagedStudyInfo = {
  study_id: string;
  name: string;
  project_id: string;
  project_name: string;
  trials: number;
  directions: string[];
  last_activity: string | null;
  has_storage: boolean;
};

async function launchMlflowInTab(): Promise<ServiceStatus> {
  const tab = editorTab();
  try {
    const result = await post<ServiceStatus>("/tracking/mlflow/open", {});
    if (result.state === "ready" && result.url) {
      if (tab && !tab.closed) tab.location.replace(result.url);
      return result;
    }
    tab?.close();
    throw new Error(result.message || "MLflow failed to start.");
  } catch (error) {
    tab?.close();
    throw error;
  }
}

function MlflowLauncher() {
  const open = useMutation({
    mutationFn: launchMlflowInTab,
  });
  return (
    <div className="stack">
      <div>
        <div className="eyebrow">Experiments</div>
        <h1>MLflow</h1>
      </div>
      <section className="panel pad stack">
        <p className="muted">
          Launch the native MLflow tracking interface backed by your local
          environment store.
        </p>
        <div className="row">
          <button
            className="primary"
            disabled={open.isPending}
            onClick={() => open.mutate()}
          >
            <ExternalLink size={14} />
            {open.isPending ? "Starting MLflow…" : "Open MLflow"}
          </button>
          {open.data?.url && open.data.state === "ready" && (
            <a
              href={open.data.url}
              target="_blank"
              rel="noreferrer"
              style={{ color: "var(--cyan)" }}
            >
              Return to MLflow ↗
            </a>
          )}
        </div>
        <ErrorNotice error={open.error} />
      </section>
    </div>
  );
}

function OptunaLauncher({ project, navigate }: Workspace) {
  const [search, setSearch] = useState("");
  const studies = useQuery({
    queryKey: ["tracking", "studies", project],
    queryFn: ({ signal }) =>
      api<ManagedStudyInfo[]>(
        "/tracking/studies" +
          (project ? "?project_id=" + encodeURIComponent(project) : ""),
        signal,
      ),
  });
  const open = useMutation({
    mutationFn: async ({
      study,
      refresh,
    }: {
      study: ManagedStudyInfo;
      refresh?: boolean;
    }) => {
      const tab = editorTab();
      try {
        const endpoint = refresh
          ? "/tracking/optuna/refresh"
          : "/tracking/optuna/open";
        const result = await post<ServiceStatus>(endpoint, {
          project_id: study.project_id,
          study_id: study.study_id,
        });
        if (result.state === "ready" && result.url) {
          if (tab && !tab.closed) tab.location.replace(result.url);
          return result;
        }
        tab?.close();
        throw new Error(result.message || "Optuna Dashboard failed to start.");
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
  });

  const all = studies.data ?? [];
  const filtered = all.filter((s) =>
    [s.name, s.project_name].some((v) =>
      v.toLowerCase().includes(search.trim().toLowerCase()),
    ),
  );

  return (
    <div className="stack">
      <div className="between">
        <div>
          <div className="eyebrow">Experiments</div>
          <h1>Optuna</h1>
        </div>
        {all.length > 0 && (
          <button onClick={() => void studies.refetch()}>
            <RefreshCw size={14} /> Refresh list
          </button>
        )}
      </div>

      <ErrorNotice error={studies.error || open.error} />

      {!studies.isPending && all.length === 0 ? (
        <section className="panel pad stack">
          <h2>No optimization studies yet.</h2>
          <p className="muted">
            Create an optimization notebook to define an objective and record
            managed Optuna trials.
          </p>
          <div>
            <button
              className="primary"
              onClick={() =>
                navigate(
                  project
                    ? `/notebooks/${project}?new=1&template=optimize`
                    : "/notebooks?new=1&template=optimize",
                )
              }
            >
              Create optimization notebook
            </button>
          </div>
        </section>
      ) : (
        <section className="panel pad stack">
          {all.length > 1 && (
            <div className="row">
              <Search size={15} className="muted" />
              <input
                type="search"
                aria-label="Search studies"
                placeholder="Search studies by name or project"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Study</th>
                  <th>Project</th>
                  <th className="num">Trials</th>
                  <th>Last activity</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {filtered.map((study) => (
                  <tr key={`${study.project_id}:${study.study_id}`}>
                    <td>
                      <strong>{study.name}</strong>
                    </td>
                    <td>{study.project_name}</td>
                    <td className="num">{study.trials}</td>
                    <td className="muted">
                      {study.last_activity
                        ? formatRelativeTime(study.last_activity)
                        : "—"}
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div
                        className="row"
                        style={{ justifyContent: "flex-end" }}
                      >
                        <PinButton
                          target={{
                            kind: "study",
                            key: study.study_id,
                            project: study.project_id,
                            label: study.name,
                          }}
                        />
                        <button
                          className="primary"
                          disabled={!study.has_storage || open.isPending}
                          onClick={() => open.mutate({ study })}
                        >
                          <ExternalLink size={14} /> Open
                        </button>
                        {study.has_storage && (
                          <button
                            disabled={open.isPending}
                            title="Refresh read-only snapshot"
                            onClick={() =>
                              open.mutate({ study, refresh: true })
                            }
                          >
                            <RefreshCw size={14} />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ fontSize: 12 }}>
            Dashboards open against a consistent read-only snapshot so managed
            study budgets and single-writer locks stay protected.
          </p>
        </section>
      )}
    </div>
  );
}

export default function Tracking(props: Workspace) {
  if (props.page === "optuna" || location.pathname === "/optuna") {
    return <OptunaLauncher {...props} />;
  }
  return <MlflowLauncher />;
}
