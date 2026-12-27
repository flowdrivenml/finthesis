import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { api, type Project, type Workspace } from "./api";
import { Cover } from "./covers/Cover";
import { lookFor } from "./covers/look.ts";
import { useEnvironments } from "./Environments";
import { useSessions } from "./lab";
import { NewNotebookDialog } from "./library/NewNotebookDialog";
import { SelectedNotebook, type Entry } from "./library/SelectedNotebook";
import { notebookTitle, projectTitle } from "./names";
import { label, notebookList } from "./notebooks";
import "./library/Notebooks.css";

const identity = (item: Entry) => item.project.id + ":" + item.file;

export default function Notebooks(workspace: Workspace) {
  const { projects, context, select } = workspace;
  const params = new URLSearchParams(location.search);
  const route = location.pathname.split("/")[2] ?? "";
  // Shares the shell's cache entry, to tell loading and failure from empty.
  const inventory = useQuery({
    queryKey: ["projects", context.environment + ":" + context.registry],
    queryFn: ({ signal }) => api<Project[]>("/projects", signal),
  });
  const environments = useEnvironments();
  const sessions = useSessions();
  const [query, search] = useState("");
  const [project, setProject] = useState(route);
  const [editor, setEditor] = useState("");
  const [environment, setEnvironment] = useState("");
  const [chosen, choose] = useState(
    // A pin or Ctrl K selects with "show"; "file" also opens the file actions.
    route && (params.get("show") ?? params.get("file"))
      ? route + ":" + (params.get("show") ?? params.get("file"))
      : "",
  );
  const [creating, create] = useState(params.has("new"));
  const opener = useRef<() => void>(null);
  const known = projects.some((p) => p.id === route);
  useEffect(() => {
    if (known) select(route);
  }, [known, route, select]);

  const all = notebookList(projects);
  const filter = query.trim().toLowerCase();
  const matches = all.filter(
    (item) =>
      (!project || item.project.id === project) &&
      (!editor || item.editor === editor) &&
      (!environment || item.environment === environment) &&
      (!filter ||
        [
          item.name,
          notebookTitle(item.name),
          item.project.name,
          projectTitle(item.project),
        ].some((value) => value.toLowerCase().includes(filter))),
  );
  const running = (item: Entry) =>
    sessions.data?.find(
      (s) =>
        s.project_id === item.project.id &&
        s.notebook === item.file &&
        s.editor === item.editor,
    );
  const selected =
    matches.find((item) => identity(item) === chosen) ??
    matches.find((item) => running(item)) ??
    matches[0];
  const filtered = !!(filter || project || editor || environment);
  return (
    <div className="stack notebooks">
      <div className="between">
        <h1>Notebooks</h1>
        <div className="row">
          <label className="nb-search">
            <Search aria-hidden="true" />
            <input
              type="search"
              aria-label="Search notebooks"
              placeholder="Search name or project"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <button className="primary" onClick={() => create(true)}>
            <Plus />
            New notebook
          </button>
        </div>
      </div>
      {route && inventory.data && !known && (
        <p role="alert">The selected project is unavailable.</p>
      )}
      {inventory.error && (
        <div className="row" role="alert">
          <p>{inventory.error.message}</p>
          <button onClick={() => inventory.refetch()}>Try again</button>
        </div>
      )}
      {sessions.error && <p role="alert">{sessions.error.message}</p>}
      {!!sessions.data?.length && (
        <div className="row nb-running" role="group" aria-label="Running now">
          <strong>Running now</strong>
          {sessions.data.map((s) => {
            const item = all.find(
              (n) => n.project.id === s.project_id && n.file === s.notebook,
            );
            const holder = projects.find((p) => p.id === s.project_id);
            return (
              <button
                key={s.editor + s.project_id + s.notebook}
                data-state={s.state}
                onClick={() => {
                  search("");
                  setEditor("");
                  setEnvironment("");
                  setProject(item ? "" : s.project_id);
                  if (item) choose(identity(item));
                }}
              >
                {item
                  ? notebookTitle(item.name)
                  : holder && projectTitle(holder, projects)}
                <small>
                  {label[s.editor]}
                  {s.state === "ready" ? "" : " · " + s.state}
                </small>
              </button>
            );
          })}
        </div>
      )}
      {inventory.isPending ? (
        <p role="status">Loading notebooks…</p>
      ) : (
        <>
          {selected && (
            <SelectedNotebook
              key={identity(selected)}
              item={selected}
              workspace={workspace}
              opener={opener}
            />
          )}
          <div className="row nb-filters">
            <select
              aria-label="Filter by project"
              value={project}
              onChange={(e) => setProject(e.target.value)}
            >
              <option value="">All projects</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {projectTitle(p, projects)}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter by editor"
              value={editor}
              onChange={(e) => setEditor(e.target.value)}
            >
              <option value="">All editors</option>
              <option value="marimo">marimo</option>
              <option value="jupyter">JupyterLab</option>
            </select>
            <select
              aria-label="Filter by environment"
              value={environment}
              onChange={(e) => setEnvironment(e.target.value)}
            >
              <option value="">All environments</option>
              {environments.data?.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.name}
                </option>
              ))}
            </select>
            <span className="muted" role="status">
              {matches.length} {matches.length === 1 ? "notebook" : "notebooks"}
            </span>
          </div>
          {!matches.length && !inventory.error && (
            <div className="nb-none">
              <p>
                {filtered
                  ? "No notebooks match these filters."
                  : "No notebooks yet. Create one, or choose Use in Research in Datasets."}
              </p>
              {filtered && (
                <button
                  onClick={() => {
                    search("");
                    setProject("");
                    setEditor("");
                    setEnvironment("");
                  }}
                >
                  Clear filters
                </button>
              )}
            </div>
          )}
          <ul className="nb-grid" aria-label="All notebooks">
            {matches.map((item) => {
              const session = running(item);
              return (
                <li key={identity(item)}>
                  <button
                    className="nb-card"
                    aria-pressed={item === selected}
                    onClick={() => choose(identity(item))}
                    onDoubleClick={() => opener.current?.()}
                  >
                    <Cover
                      project={item.project.id}
                      look={lookFor(
                        item.name,
                        item.project.covers?.[item.name],
                        item.project.cover_style,
                      )}
                      title={notebookTitle(item.name)}
                    />
                    <span className="nb-card-title">
                      <strong>{notebookTitle(item.name)}</strong>
                      <span
                        className={
                          session ? "nb-state " + session.state : "muted"
                        }
                      >
                        {session
                          ? session.state === "ready"
                            ? "Running"
                            : session.state
                          : label[item.editor]}
                      </span>
                    </span>
                    <span className="mono muted">
                      {projectTitle(item.project, projects)}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {creating && (
        <NewNotebookDialog
          workspace={workspace}
          projects={projects}
          initial={{
            project: known ? route : project,
            editor: params.get("editor"),
            template: params.get("template"),
            environment: params.get("environment"),
          }}
          close={() => create(false)}
        />
      )}
    </div>
  );
}
