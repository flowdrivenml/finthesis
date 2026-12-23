import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Copy,
  FolderInput,
  LayoutTemplate,
  Pencil,
  RotateCw,
  Trash2,
} from "lucide-react";
import { api, post, type Project, type Workspace } from "./api";
import type { components } from "./schema";
import { EnvironmentSelect, useEnvironments } from "./Environments";
import { editorFor, editorTab, label } from "./notebooks";
import "./NotebookActions.css";

type Schema = components["schemas"];
type Props = {
  workspace: Workspace;
  project: Project;
  file: string;
  status?: Schema["Status"];
  /** The page to return to after a change. */
  home?: "/notebooks/" | "/projects/";
  /** An action to show as soon as the panel opens. */
  start?: Action;
  /** Render the actions directly, without the disclosure button. */
  panel?: boolean;
};
const actions = {
  duplicate: ["Duplicate", Copy],
  rename: ["Rename", Pencil],
  move: ["Move", FolderInput],
  delete: ["Delete", Trash2],
} as const;
type Action = keyof typeof actions;

function PythonSelection({ project, file, status }: Props) {
  const name = file.slice("notebooks/".length);
  const editor = editorFor(file);
  const client = useQueryClient();
  const inventory = useEnvironments();
  const override = project.overrides[name] ?? "";
  const [draft, setDraft] = useState<string>();
  const selected = draft ?? override;
  const pending = selected !== override;
  const chosen = override || project.environment;
  const running = status?.state === "ready" ? status : null;
  const python = (id: string) =>
    inventory.data?.find((e) => e.id === id)?.name ??
    (inventory.data ? "Unavailable" : "Checking…");
  const assign = useMutation({
    mutationFn: () =>
      post("/environments/assign", {
        project: project.id,
        notebook: name,
        environment: selected,
      }),
    async onSuccess() {
      await client.invalidateQueries({ queryKey: ["projects"] });
      void client.invalidateQueries({ queryKey: ["environments"] });
      setDraft(undefined);
    },
  });
  const restart = useMutation({
    mutationFn: async ({
      instance,
      tab,
    }: {
      instance: string;
      tab: Window | null;
    }) => {
      try {
        const status = await post<Schema["Status"]>(
          "/projects/" +
            project.id +
            (editor === "marimo" ? "/marimo" : "/lab") +
            "/restart",
          { instance, notebook: file, confirm: true },
        );
        if (tab && !tab.closed && status.url) tab.location.replace(status.url);
        else tab?.close();
        return status;
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
    onSettled() {
      for (const key of ["sessions", "lab", "environments"])
        void client.invalidateQueries({ queryKey: [key] });
    },
  });
  const busy =
    assign.isPending ||
    restart.isPending ||
    status?.state === "starting" ||
    status?.state === "stopping";
  function confirmRestart() {
    if (!running?.instance) return;
    const warning =
      editor === "marimo"
        ? "Save your notebook first. Restarting clears Python variables."
        : "Save all JupyterLab notebooks first. Restarting stops every kernel in this project session.";
    if (window.confirm(warning + " Restart in " + python(chosen) + "?"))
      restart.mutate({ instance: running.instance, tab: editorTab() });
  }
  return (
    <div className="notebook-python">
      <EnvironmentSelect
        label="Notebook environment"
        inherit
        value={selected}
        onChange={(v) => {
          setDraft(v);
          assign.reset();
        }}
      />
      {pending ? (
        <button disabled={busy} onClick={() => assign.mutate()}>
          Apply environment
        </button>
      ) : null}
      <p className="muted" role="status">
        {running ? (
          <>
            {editor === "jupyter" ? "JupyterLab is running in" : "Running in"}{" "}
            <strong>{python(running.environment ?? "")}</strong>
          </>
        ) : (
          <>
            Uses <strong>{python(chosen)}</strong>
          </>
        )}
        {running && running.environment !== chosen && (
          <> · Restart to use {python(chosen)}</>
        )}
      </p>
      {running && (
        <button disabled={busy || pending} onClick={confirmRestart}>
          <RotateCw />
          {restart.isPending ? "Restarting…" : "Restart " + label[editor]}
        </button>
      )}
      {pending && running && (
        <p className="muted">
          Save your work before restarting. Applying the change leaves this
          session running.
        </p>
      )}
      {(assign.error || restart.error) && (
        <p role="alert">{assign.error?.message ?? restart.error?.message}</p>
      )}
    </div>
  );
}

export function NotebookActions(props: Props) {
  if (props.panel) return <Actions {...props} />;
  return <Disclosure {...props} />;
}

function Disclosure(props: Props) {
  const [expanded, setExpanded] = useState(
    () => new URLSearchParams(location.search).get("file") === props.file,
  );
  return (
    <div className="notebook-management">
      <button aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? "Hide actions" : "Manage notebook"}
      </button>
      {expanded && <Actions {...props} />}
    </div>
  );
}

function Actions(props: Props) {
  const { workspace, project, file } = props;
  const client = useQueryClient();
  const source = file.slice("notebooks/".length);
  const stem = source.slice(0, source.lastIndexOf("."));
  const endpoint = "/projects/" + project.id + "/notebook";
  const key = ["notebook", project.id, file];
  const inspection = useQuery({
    queryKey: key,
    queryFn: ({ signal }) =>
      api<Schema["Inspection"]>(
        endpoint + "?file=" + encodeURIComponent(source),
        signal,
      ),
  });
  const [draft, edit] = useState<{ action: Action; version: string }>();
  const [name, rename] = useState("");
  const [target, move] = useState("");
  const [confirmation, confirm] = useState("");
  const [started, begin] = useState(false);
  const destinations = workspace.projects.filter((p) => p.id !== project.id);
  const change = useMutation({
    mutationFn: (body: Schema["NotebookChange"]) =>
      post<string | null>(endpoint, body),
    async onSuccess(next, body) {
      await client.invalidateQueries({ queryKey: ["projects"] });
      void client.invalidateQueries({ queryKey: ["environments"] });
      void client.invalidateQueries({ queryKey: key });
      const id = body.target || project.id;
      workspace.select(id);
      workspace.navigate(
        (props.home ?? "/notebooks/") +
          id +
          (next ? "?file=" + encodeURIComponent("notebooks/" + next) : ""),
      );
      edit(undefined);
    },
  });
  const preset = props.start;
  if (preset && !draft && inspection.data && !started) {
    begin(true);
    edit({ action: preset, version: inspection.data.version });
    rename(preset === "duplicate" ? stem.slice(0, 91) + "-copy" : stem);
  }
  function choose(action: Action) {
    if (!inspection.data) return;
    change.reset();
    edit(
      action === draft?.action
        ? undefined
        : { action, version: inspection.data.version },
    );
    rename(action === "duplicate" ? stem.slice(0, 91) + "-copy" : stem);
    move("");
    confirm("");
  }
  const action = draft?.action;
  const inputs = inspection.data?.inputs;
  const active =
    props.status?.state === "ready" ||
    props.status?.state === "starting" ||
    props.status?.state === "stopping";
  return (
    <section className="notebook-actions" aria-label="Notebook actions">
      <PythonSelection {...props} />
      <div className="row">
        <button
          onClick={() => {
            workspace.select(project.id);
            workspace.navigate("/templates?source=" + encodeURIComponent(file));
          }}
        >
          <LayoutTemplate />
          Save as Template
        </button>
        {(Object.keys(actions) as Action[]).map((id) => {
          const [title, Icon] = actions[id];
          return (
            <button
              key={id}
              disabled={
                !inspection.data ||
                change.isPending ||
                (active && id !== "duplicate")
              }
              aria-pressed={id === action}
              onClick={() => choose(id)}
            >
              <Icon />
              {title}
            </button>
          );
        })}
      </div>
      {active && (
        <small className="muted">
          Save edits before copying. Stop {label[editorFor(file)]} to rename,
          move or delete.
        </small>
      )}
      {inspection.error && <p role="alert">{inspection.error.message}</p>}
      {draft && (
        <form
          className="notebook-edit"
          onSubmit={(event) => {
            event.preventDefault();
            change.mutate({
              action: draft.action,
              file: source,
              version: draft.version,
              name: action === "delete" ? null : name,
              target: action === "move" ? target : null,
              confirm: confirmation,
            });
          }}
        >
          {action === "move" &&
          (inspection.data?.project_bound || !destinations.length) ? (
            <p>
              {inspection.data?.project_bound
                ? "This notebook refers to its original project. Save a template to review its inputs for another project."
                : "Create a second project to move this notebook."}
            </p>
          ) : (
            <>
              {action === "move" && (
                <label>
                  Destination project
                  <select
                    required
                    value={target}
                    onChange={(e) => move(e.target.value)}
                  >
                    <option value="">Select a project</option>
                    {destinations.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.kind === "scratchpad" ? "Scratchpad" : p.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {action === "delete" ? (
                <label>
                  Type {source} to delete this file permanently
                  <input
                    required
                    autoComplete="off"
                    value={confirmation}
                    onChange={(e) => confirm(e.target.value)}
                  />
                </label>
              ) : (
                <label>
                  New name without extension
                  <input
                    required
                    title="Use letters, digits, hyphens or underscores, starting with a letter or digit."
                    maxLength={96}
                    pattern="[a-zA-Z0-9](?:[a-zA-Z0-9_]|-)*"
                    value={name}
                    onChange={(e) => rename(e.target.value)}
                  />
                </label>
              )}
              <button
                className={action === "delete" ? "notebook-danger" : "primary"}
                disabled={
                  change.isPending ||
                  (active && action !== "duplicate") ||
                  (action === "delete" && confirmation !== source) ||
                  (action === "rename" && name === stem)
                }
              >
                {actions[draft.action][0]} notebook
              </button>
            </>
          )}
          <button
            type="button"
            disabled={change.isPending}
            onClick={() => edit(undefined)}
          >
            Cancel
          </button>
          {change.error && (
            <p role="alert">
              {change.error.message}{" "}
              <button
                type="button"
                onClick={() => {
                  edit(undefined);
                  void inspection.refetch();
                }}
              >
                Review saved file
              </button>
            </p>
          )}
        </form>
      )}
      {inputs && (
        <details>
          <summary>Reviewed dataset inputs · {inputs.length}</summary>
          {inputs.length ? (
            inputs.map((input, i) => <p key={i}>{input}</p>)
          ) : (
            <p>
              No reviewed dataset bindings found. Code can also load data
              directly.
            </p>
          )}
        </details>
      )}
    </section>
  );
}
