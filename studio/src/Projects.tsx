import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, ExternalLink, FolderPlus, Square } from "lucide-react";
import { api, post, type Project, type Workspace } from "./api";

type Lab = {
  state: "stopped" | "starting" | "ready" | "failed" | "stopping";
  project_id: string;
  message: string;
  url: string | null;
  instance: string | null;
};
export function useLab(project: string) {
  const client = useQueryClient();
  const prefix = "/projects/" + encodeURIComponent(project) + "/lab/";
  const key = ["lab", project];
  const status = useQuery({
    queryKey: key,
    enabled: !!project,
    queryFn: ({ signal }) => api<Lab>(prefix + "status", signal),
    refetchInterval: 5000,
  });
  const launch = useMutation({
    mutationFn: (notebook?: string) => post<Lab>(prefix + "open", { notebook }),
    onSuccess: (value) => client.setQueryData(key, value),
  });
  const stop = useMutation({
    mutationFn: () => post<Lab>(prefix + "stop", { confirm: true }),
    onSuccess: (value) => {
      launch.reset();
      client.setQueryData(key, value);
    },
  });
  return {
    state: launch.isPending
      ? "starting"
      : stop.isPending
        ? "stopping"
        : (status.data?.state ?? "checking"),
    status: status.data,
    launch,
    stop,
    error: launch.error ?? stop.error ?? status.error,
    busy: launch.isPending || stop.isPending,
  };
}
export function LabStatus({ lab }: { lab: ReturnType<typeof useLab> }) {
  const { state, status, error } = lab;
  return (
    <div className="grid gap-2">
      <div className="row">
        <strong>JupyterLab</strong>
        <span
          className="capitalize"
          style={{
            color:
              state === "ready"
                ? "var(--green)"
                : state === "failed"
                  ? "var(--red)"
                  : "var(--muted)",
          }}
        >
          {state}
        </span>
        {status?.instance && <code>{status.instance}</code>}
      </div>
      {error && <p role="alert">{error.message}</p>}
      {status?.message && <p className="muted">{status.message}</p>}
      {state === "ready" && status?.url && (
        <a
          style={{ color: "var(--cyan)" }}
          href={status.url}
          target="_blank"
          rel="noreferrer"
        >
          Go to authenticated Lab ↗
        </a>
      )}
    </div>
  );
}
export function NewProject({ created }: { created: (id: string) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const task = useMutation({
    mutationFn: () => post<Project>("/projects", { name }),
    async onSuccess(p) {
      await client.invalidateQueries({ queryKey: ["projects"] });
      setName("");
      created(p.id);
    },
  });
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        task.mutate();
      }}
    >
      <input
        className="flex-1"
        required
        aria-label="Project name"
        placeholder="Project name"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <button disabled={task.isPending || !name}>
        <FolderPlus />
        Create project
      </button>
      {task.error && <p role="alert">{task.error.message}</p>}
    </form>
  );
}
function ProjectDetail({
  project,
  navigate,
}: {
  project: Project;
  navigate: Workspace["navigate"];
}) {
  const lab = useLab(project.id);
  return (
    <section className="panel pad stack">
      <div>
        <h2>{project.name}</h2>
        <code className="muted">{project.id}</code>
      </div>
      <div className="between">
        <LabStatus lab={lab} />
        <div className="row">
          <button
            onClick={() => lab.launch.mutate(undefined)}
            disabled={lab.busy}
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
                    "Stop this project’s managed Lab and its kernels? Save all edits first. In-memory variables will be lost.",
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
      <div className="between">
        <h2>Notebooks</h2>
        <button className="primary" onClick={() => navigate("/datasets")}>
          Choose data for research
        </button>
      </div>
      {!project.notebooks.length && (
        <p className="muted">
          Select an exact dataset stream and choose Use in Research to create a
          notebook here.
        </p>
      )}
      {project.notebooks.map((path) => (
        <div key={path} className="between">
          <span className="mono">{path}</span>
          <button disabled={lab.busy} onClick={() => lab.launch.mutate(path)}>
            <BookOpen />
            Open in JupyterLab
          </button>
        </div>
      ))}
    </section>
  );
}
export default function Projects({
  project,
  projects,
  navigate,
  select,
  page,
}: Workspace) {
  const route = location.pathname.split("/")[2];
  const active = projects.find((p) => p.id === (route || project));
  useEffect(() => {
    if (active && route) select(active.id);
  }, [active, route, select]);
  function choose(id: string) {
    select(id);
    navigate("/" + page + "/" + id);
  }
  return (
    <div className="stack">
      <div className="between">
        <h1>{page === "projects" ? "Projects" : "Notebooks"}</h1>
        <NewProject created={choose} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[270px_minmax(0,1fr)]">
        <aside className="stack">
          <div className="eyebrow">Local research</div>
          {projects.map((p) => (
            <button
              key={p.id}
              aria-pressed={p.id === active?.id}
              onClick={() => choose(p.id)}
            >
              {p.name}
              <span className="ml-auto">{p.notebooks.length}</span>
            </button>
          ))}
        </aside>
        {active ? (
          <ProjectDetail key={active.id} project={active} navigate={navigate} />
        ) : (
          <p className="panel pad">
            {route
              ? "The selected project is unavailable."
              : "Create or select a project to inspect notebooks and manage its JupyterLab server."}
          </p>
        )}
      </div>
    </div>
  );
}
