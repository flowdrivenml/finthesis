import { NotebookActions } from "./NotebookActions";
import { ResearchTools } from "./ResearchTools";
import type { components } from "./schema";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, ExternalLink, FolderPlus, Square } from "lucide-react";
import { api, post, type Project, type Workspace } from "./api";

import { editorFor, label, type Editor, parameters } from "./notebooks";
import { NotebookFields, useDraft } from "./NotebookFields";
type Lab = components["schemas"]["Status"];
import { editorTab, notebookList } from "./notebooks";
export { editorTab } from "./notebooks";
import { EnvironmentSelect, useEnvironments } from "./Environments";
import { ProjectCreator, ProjectSettings } from "./ProjectCreator";
export function useLab(
  project: string,
  editor: Editor = "jupyter",
  notebook?: string,
) {
  const client = useQueryClient();
  const prefix =
    "/projects/" +
    encodeURIComponent(project) +
    (editor === "marimo" ? "/marimo/" : "/lab/");
  const key = ["lab", project, editor, notebook];
  const status = useQuery({
    queryKey: key,
    enabled: !!project,
    queryFn: ({ signal }) =>
      api<Lab>(
        prefix +
          "status" +
          (notebook ? "?notebook=" + encodeURIComponent(notebook) : ""),
        signal,
      ),
    refetchInterval: 5000,
  });
  const launch = useMutation({
    mutationFn: async ({
      notebook,
      tab,
    }: {
      notebook?: string;
      tab: Window | null;
    }) => {
      try {
        const result = await post<Lab>(prefix + "open", { notebook });
        if (tab && !tab.closed && result.url) tab.location.replace(result.url);
        else tab?.close();
        return result;
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
    onSuccess: (value, { notebook: path }) => {
      client.setQueryData(key, value);
      void client.invalidateQueries({ queryKey: ["sessions", project] });
      if (path && value.state === "ready") {
        const k = "recent:" + project;
        const recent: string[] = JSON.parse(sessionStorage.getItem(k) ?? "[]");
        sessionStorage.setItem(
          k,
          JSON.stringify(
            [path, ...recent.filter((item) => item !== path)].slice(0, 8),
          ),
        );
      }
    },
  });
  const stop = useMutation({
    mutationFn: () =>
      post<Lab>(prefix + "stop", {
        confirm: true,
        notebook: editor === "marimo" ? notebook : undefined,
      }),
    onSuccess: (value) => {
      launch.reset();
      client.setQueryData(key, value);
      void client.invalidateQueries({ queryKey: ["sessions", project] });
    },
  });
  return {
    editor,
    state: launch.isPending
      ? "starting"
      : stop.isPending
        ? "stopping"
        : (status.data?.state ?? "checking"),
    status: status.data,
    launch: {
      mutate: (notebook?: string, tab = editorTab()) =>
        launch.mutate({ notebook, tab }),
    },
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
        <strong>{label[lab.editor]}</strong>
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
          Return to {label[lab.editor]} ↗
        </a>
      )}
    </div>
  );
}
export function NewProject({ created }: { created: (id: string) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState("standard");
  const task = useMutation({
    mutationFn: () => post<Project>("/projects", { name, environment }),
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
      <EnvironmentSelect
        value={environment}
        label="Project Python"
        onChange={setEnvironment}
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
  workspace,
}: {
  project: Project;
  workspace: Workspace;
}) {
  const { navigate } = workspace;
  const envs = useEnvironments();
  const environmentName = (id?: string | null) =>
    envs.data?.find((e) => e.id === id)?.name ?? id;
  const params = new URLSearchParams(location.search);
  const preference = "editor:" + project.id;
  const [environment, setEnvironment] = useState(
    params.get("environment") ?? "",
  );

  const lab = useLab(project.id);
  const marimo = useLab(project.id, "marimo");
  const sessions = useQuery({
    queryKey: ["sessions", project.id],
    queryFn: ({ signal }) =>
      api<components["schemas"]["Session"][]>(
        "/projects/" + project.id + "/marimo/sessions",
        signal,
      ),
    refetchInterval: 5000,
  });
  const terminate = useMutation({
    mutationFn: (notebook: string) =>
      post<Lab>("/projects/" + project.id + "/marimo/stop", {
        notebook,
        confirm: true,
      }),
    onSuccess: () => sessions.refetch(),
  });

  const [search, filter] = useState(
    () => params.get("file")?.split("/").pop() ?? "",
  );
  const [editor, setEditor] = useState<Editor>(
    (params.get("editor") ?? localStorage.getItem(preference)) === "jupyter"
      ? "jupyter"
      : "marimo",
  );
  const [creating, show] = useState(params.has("new"));
  const draft = useDraft(
    project.id,
    editor,
    true,
    params.get("template") ?? "",
  );
  const client = useQueryClient();
  const recent: string[] = JSON.parse(
    sessionStorage.getItem("recent:" + project.id) ?? "[]",
  );
  const create = useMutation({
    mutationFn: async (_tab: Window | null | undefined) => {
      if (_tab?.closed) throw new Error("Editor tab closed. Retry creation.");
      if (!draft.template) throw new Error("Choose a notebook template.");
      return post<{ notebook: string }>(
        "/projects/" + project.id + "/notebooks",
        {
          editor,
          python_environment: environment,
          name: draft.name,
          template: draft.template.reference,
          parameters: parameters(draft.template, draft.params),
        },
      );
    },
    onError: (_, tab) => tab?.close(),
    async onSuccess(result, tab) {
      localStorage.setItem(preference, editor);
      if (tab !== undefined)
        (editor === "marimo" ? marimo : lab).launch.mutate(
          result.notebook,
          tab,
        );
      void client.invalidateQueries({ queryKey: ["environments"] });
      await client.invalidateQueries({ queryKey: ["projects"] });
      draft.setName("");
      draft.reset();
      show(false);
      filter("");
    },
  });
  function opened(file: string) {
    if (editorFor(file) === "marimo") {
      marimo.launch.mutate(file);
    } else lab.launch.mutate(file);
  }
  function start(next: Editor) {
    setEnvironment("");
    setEditor(next);
    draft.reset();
    create.reset();
    show(true);
  }
  const files = project.notebooks.filter((name) =>
    name.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <section className="panel pad stack">
      <div>
        <h2>{project.name}</h2>
        <p>{project.description}</p>
        <ProjectSettings project={project} />
        <code className="muted">{project.id}</code>
      </div>
      <div className="row">
        <button className="primary" onClick={() => start("marimo")}>
          New marimo notebook
        </button>
        <button onClick={() => start("jupyter")}>New Jupyter notebook</button>
        <button onClick={() => navigate("/datasets")}>
          Choose data for research
        </button>
      </div>
      {creating && (
        <form
          className="panel pad stack notebook-form"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate(
              (e.nativeEvent as SubmitEvent).submitter?.hasAttribute(
                "data-open",
              )
                ? editorTab()
                : undefined,
            );
          }}
        >
          <h3>New notebook · {label[editor]}</h3>
          <p className="muted">
            Standalone notebooks have no reviewed data attached. For exact data
            inputs, choose Use in Research in Datasets.
          </p>
          <EnvironmentSelect
            inherit
            value={environment}
            onChange={setEnvironment}
          />
          <NotebookFields editor={editor} choose={setEditor} draft={draft} />
          {(create.error || draft.templates.error) && (
            <p role="alert">
              {create.error?.message ?? draft.templates.error?.message}
            </p>
          )}
          <div className="row">
            <button
              className="primary"
              disabled={!draft.name || !draft.template || create.isPending}
            >
              Create notebook
            </button>
            <button
              data-open
              disabled={!draft.name || !draft.template || create.isPending}
            >
              Create &amp; open
            </button>
            <button type="button" onClick={() => show(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {create.data && (
        <div className="between">
          <strong>Created {create.data.notebook}</strong>
          <button onClick={() => opened(create.data.notebook)}>
            Open existing notebook
          </button>
        </div>
      )}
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
            <p className="mono">
              {s.notebook} · {s.instance}
            </p>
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
                onClick={() => opened(s.notebook)}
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
      {!!recent.length && (
        <div className="row">
          <strong>Recent notebooks</strong>
          {recent
            .filter((n) => project.notebooks.includes(n))
            .map((n) => (
              <button
                key={n}
                disabled={lab.busy || marimo.busy}
                onClick={() => opened(n)}
              >
                {n.split("/").pop()}
              </button>
            ))}
        </div>
      )}
      <div className="between">
        <h2>Open existing notebook</h2>
        <input
          placeholder="Search notebooks"
          type="search"
          aria-label="Search notebooks"
          value={search}
          onChange={(e) => filter(e.target.value)}
        />
      </div>
      {!files.length && (
        <p className="muted">
          {search
            ? "No matching notebooks."
            : "Create a notebook or bind a reviewed stream from Datasets."}
        </p>
      )}
      {files.map((file) => (
        <div className="stack" key={file}>
          <div className="between">
            <span className="mono">{file}</span>
            <button
              disabled={lab.busy || marimo.busy}
              onClick={() => opened(file)}
            >
              <BookOpen />
              Open in {label[editorFor(file)]}
            </button>
          </div>
          <NotebookActions
            status={
              editorFor(file) === "marimo"
                ? sessions.data?.find((s) => s.notebook === file)
                : lab.status
            }
            workspace={workspace}
            project={project}
            file={file}
          />
        </div>
      ))}
    </section>
  );
}
function NotebookDirectory({
  projects,
  choose,
}: {
  projects: Project[];
  choose: (id: string, file?: string) => void;
}) {
  const [query, search] = useState("");
  const [limit, show] = useState(24);
  const filter = query.trim().toLowerCase();
  const [editorFilter, setEditor] = useState("");
  const [environment, setEnvironment] = useState("");
  const [id, setId] = useState("");
  const envs = useEnvironments();
  const matches = notebookList(projects).filter(
    (item) =>
      (!id || item.project.id === id) &&
      (!editorFilter || editorFilter === item.editor) &&
      (!environment || environment === item.environment) &&
      (!filter ||
        [item.project.name, item.name, label[item.editor]].some((s) =>
          s.toLowerCase().includes(filter),
        )),
  );
  return (
    <section className="panel pad stack">
      <div className="between">
        <h2>All project notebooks</h2>
        <input
          type="search"
          aria-label="Search all projects"
          placeholder="Project, notebook or editor"
          value={query}
          onChange={(e) => {
            search(e.target.value);
            show(24);
          }}
        />
      </div>
      <div className="row">
        <label>
          Project filter
          <select value={id} onChange={(e) => setId(e.target.value)}>
            <option value="">All projects</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Editor filter
          <select
            value={editorFilter}
            onChange={(e) => setEditor(e.target.value)}
          >
            <option value="">Both editors</option>
            <option value="marimo">marimo</option>
            <option value="jupyter">JupyterLab</option>
          </select>
        </label>
        <label>
          Environment filter
          <select
            value={environment}
            onChange={(e) => setEnvironment(e.target.value)}
          >
            <option value="">All environments</option>
            {envs.data?.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!matches.length ? (
        <p className="muted">
          {filter || editorFilter || id || environment
            ? "No matching notebooks."
            : "Create or select a project to start a notebook, or choose Use in Research in Datasets."}
        </p>
      ) : (
        <div className="grid gap-2">
          {matches
            .slice(0, limit)
            .map(({ project, file, name, editor, environment, modified }) => (
              <button
                key={project.id + ":" + file}
                style={{ justifyContent: "space-between", flexWrap: "wrap" }}
                onClick={() => choose(project.id, name)}
              >
                <span className="row">
                  <BookOpen />
                  <span className="mono">{name}</span>
                </span>
                <span className="row">
                  <span className="muted">{project.name}</span>
                  <span>
                    {envs.data?.find((e) => e.id === environment)?.name ??
                      "Unavailable"}
                  </span>
                  <small>
                    {new Date(modified * 1000).toLocaleDateString()}
                  </small>
                  <span
                    style={{
                      color:
                        editor === "marimo" ? "var(--cyan)" : "var(--violet)",
                    }}
                  >
                    {label[editor]}
                  </span>
                </span>
              </button>
            ))}
          {matches.length > limit && (
            <button onClick={() => show(limit + 24)}>
              Show more notebooks
            </button>
          )}
        </div>
      )}
    </section>
  );
}

export default function Projects(workspace: Workspace) {
  const { project, projects, navigate, select, page } = workspace;
  const params = new URLSearchParams(location.search);
  const route = location.pathname.split("/")[2];
  const active = params.has("all")
    ? undefined
    : projects.find((p) => p.id === (route || project));
  useEffect(() => {
    if (active && route) select(active.id);
  }, [active, route, select]);
  function choose(id: string, file?: string) {
    select(id);
    navigate(
      "/" +
        page +
        (id ? "/" + id : "") +
        (file ? "?file=" + encodeURIComponent(file) : ""),
    );
  }
  return (
    <div className="stack">
      <div className="between">
        <h1>{page === "projects" ? "Projects" : "Notebooks"}</h1>
        <div className="row">
          {page === "notebooks" && (
            <button
              className="primary"
              onClick={() =>
                navigate(
                  active
                    ? "/notebooks/" + active.id + "?new=1"
                    : "/projects?new=notebook",
                )
              }
            >
              <BookOpen />
              New notebook
            </button>
          )}
          <button onClick={() => navigate("/projects?new=1")}>
            <FolderPlus />
            New project
          </button>
        </div>
      </div>
      {page === "projects" && params.has("new") ? (
        <ProjectCreator key={location.search} workspace={workspace} />
      ) : (
        <>
          {page === "projects" && (
            <ResearchTools
              project={active}
              choose={choose}
              navigate={navigate}
            />
          )}
          <div className="grid gap-4 lg:grid-cols-[270px_minmax(0,1fr)]">
            <aside className="stack">
              <div className="eyebrow">Local research</div>
              {page === "notebooks" && (
                <button
                  aria-pressed={!route && !active}
                  onClick={() => choose("")}
                >
                  All projects
                  <BookOpen className="ml-auto" />
                </button>
              )}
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
              <ProjectDetail
                key={active.id + location.search}
                project={active}
                workspace={workspace}
              />
            ) : page === "notebooks" && !route ? (
              <NotebookDirectory projects={projects} choose={choose} />
            ) : (
              <p className="panel pad">
                {route
                  ? "The selected project is unavailable."
                  : "Create or select a project to inspect notebooks and manage editor sessions."}
              </p>
            )}
          </div>
        </>
      )}
    </div>
  );
}
