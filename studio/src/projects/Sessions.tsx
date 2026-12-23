import { useMutation, useQuery } from "@tanstack/react-query";
import { ExternalLink, Square } from "lucide-react";
import { api, post, type Project } from "../api";
import { useEnvironments } from "../Environments";
import { LabStatus, type useLab } from "../lab";
import type { components } from "../schema";

type Lab = ReturnType<typeof useLab>;

export function useMarimoSessions(project: string) {
  return useQuery({
    queryKey: ["sessions", project],
    queryFn: ({ signal }) =>
      api<components["schemas"]["Session"][]>(
        "/projects/" + project + "/marimo/sessions",
        signal,
      ),
    refetchInterval: 5000,
  });
}

export function Sessions({
  project,
  lab,
  marimo,
  sessions,
  navigate,
}: {
  project: Project;
  lab: Lab;
  marimo: Lab;
  sessions: ReturnType<typeof useMarimoSessions>;
  navigate: (path: string) => void;
}) {
  const environments = useEnvironments();
  const environmentName = (id?: string | null) =>
    environments.data?.find((e) => e.id === id)?.name ?? id;
  const terminate = useMutation({
    mutationFn: (notebook: string) =>
      post("/projects/" + project.id + "/marimo/stop", {
        notebook,
        confirm: true,
      }),
    onSuccess: () => sessions.refetch(),
  });
  return (
    <section className="stack" aria-label="Notebook sessions">
      <div className="between">
        <h2>Notebook sessions</h2>
        <button onClick={() => navigate("/diagnostics")}>
          Environment diagnostics
        </button>
      </div>
      {(sessions.error || terminate.error) && (
        <p role="alert">
          {sessions.error?.message ?? terminate.error?.message}
        </p>
      )}
      {marimo.error && <p role="alert">{marimo.error.message}</p>}
      {!sessions.data?.length && (
        <p className="muted">
          {marimo.busy
            ? "Starting marimo…"
            : sessions.isLoading
              ? "Checking sessions…"
              : sessions.error
                ? "marimo session state unavailable"
                : "No active marimo sessions."}
        </p>
      )}
      {sessions.data?.map((s) => (
        <div key={s.notebook} className="panel pad between">
          <div>
            <strong>
              marimo · {s.state} · {environmentName(s.environment)}
            </strong>
            <p className="mono">{s.notebook}</p>
            <p className="muted">{s.message}</p>
          </div>
          <div className="row">
            {s.state === "ready" && s.url ? (
              <a
                className="button"
                href={s.url}
                target="_blank"
                rel="noreferrer"
              >
                <ExternalLink />
                Return to marimo
              </a>
            ) : (
              <button
                onClick={() => marimo.launch.mutate(s.notebook)}
                disabled={marimo.busy || s.state !== "failed"}
              >
                Retry marimo
              </button>
            )}
            <button
              className="danger"
              disabled={terminate.isPending}
              onClick={() => {
                if (
                  confirm(
                    "Stop marimo for " +
                      s.notebook +
                      "? Save work first. In-memory state will be lost.",
                  )
                )
                  terminate.mutate(s.notebook);
              }}
            >
              Stop marimo
            </button>
          </div>
        </div>
      ))}
      <div className="between panel pad">
        <LabStatus lab={lab} />
        <div className="row">
          <button
            disabled={lab.busy}
            onClick={() => lab.launch.mutate(undefined)}
          >
            <ExternalLink />
            {lab.state === "failed" ? "Retry Lab" : "Open Lab"}
          </button>
          {lab.state === "ready" && (
            <button
              className="danger"
              disabled={lab.busy}
              onClick={() => {
                if (
                  confirm(
                    "Stop this project's JupyterLab server? Save edits first. In-memory variables and kernel state will be lost.",
                  )
                )
                  lab.stop.mutate();
              }}
            >
              <Square />
              Stop Lab
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
