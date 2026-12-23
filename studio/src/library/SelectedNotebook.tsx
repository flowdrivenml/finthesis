import { useImperativeHandle, useState, type Ref } from "react";
import { PinButton } from "../PinButton";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "../api";
import { CoverPicker } from "../covers/CoverPicker";
import { NotebookCover } from "../covers/NotebookCover";
import { isTopic, topicFor, type Topic } from "../covers/topic";
import { useEnvironments } from "../Environments";
import { useLab } from "../lab";
import { editedOn, notebookTitle, projectTitle } from "../names";
import { NotebookActions } from "../NotebookActions";
import { label, type notebookList } from "../notebooks";
import type { components } from "../schema";

type Schema = components["schemas"];
export type Entry = ReturnType<typeof notebookList>[number];
type Panel = "edit" | "duplicate";

export function SelectedNotebook({
  item,
  workspace,
  opener,
}: {
  item: Entry;
  workspace: Workspace;
  opener?: Ref<() => void>;
}) {
  const { project, file, editor } = item;
  const lab = useLab(project.id, editor, file);
  const environments = useEnvironments();
  // A link that names a file opens its actions, as it always has.
  const [panel, show] = useState<Panel | undefined>(() =>
    new URLSearchParams(location.search).get("file") === file
      ? "edit"
      : undefined,
  );
  const client = useQueryClient();
  const saved = project.covers?.[item.name];
  const choose = useMutation({
    mutationFn: (topic: Topic | null) =>
      post("/projects/" + project.id + "/cover", {
        notebook: item.name,
        topic,
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
  const inspection = useQuery({
    queryKey: ["notebook", project.id, file],
    queryFn: ({ signal }) =>
      api<Schema["Inspection"]>(
        "/projects/" + project.id + "/notebook?file=" + item.name,
        signal,
      ),
  });
  const marimo = editor === "marimo";
  // JupyterLab runs one server per project. It serves the last opened file.
  const server = lab.status?.state === "ready" ? lab.status : undefined;
  const state = lab.state;
  const running = marimo && state === "ready";
  const busy = lab.busy || state === "starting" || state === "stopping";
  useImperativeHandle(opener, () => () => {
    if (running && server?.url) window.open(server.url, "_blank", "noreferrer");
    else if (!busy) lab.launch.mutate(file);
  });
  function stop() {
    const warning = marimo
      ? `Stop marimo for ${item.name}? Save work first. In-memory state will be lost.`
      : "Stop this project's JupyterLab server? Save edits first. Every notebook's variables and kernel state will be lost.";
    if (window.confirm(warning)) lab.stop.mutate();
  }
  const status = running
    ? "Running in " + label[editor]
    : state === "starting" || state === "stopping" || state === "failed"
      ? label[editor] + " " + state
      : server
        ? "JupyterLab is running for this project"
        : label[editor] + " notebook";
  return (
    <section className="nb-selected" aria-label="Selected notebook">
      <div className="nb-selected-text">
        <p
          className={"nb-state " + (running ? "running" : state)}
          role="status"
        >
          {status}
        </p>
        <div className="between">
          <h2>{notebookTitle(item.name)}</h2>
          <PinButton
            target={{
              kind: "notebook",
              key: file,
              project: project.id,
              label: notebookTitle(item.name),
            }}
          />
        </div>
        <dl className="nb-facts">
          <dt>File</dt>
          <dd className="mono">{item.name}</dd>
          <dt>Project</dt>
          <dd>{projectTitle(project)}</dd>
          <dt>Editor</dt>
          <dd>{label[editor]}</dd>
          <dt>Environment</dt>
          <dd>
            {environments.data?.find((e) => e.id === item.environment)?.name ??
              (environments.data ? "Unavailable" : "Checking…")}
          </dd>
          <dt>Last edited</dt>
          <dd>{editedOn(item.modified)}</dd>
          {!!inspection.data?.inputs.length && (
            <>
              <dt>Reviewed data</dt>
              <dd className="mono">
                {inspection.data.inputs.map((input) => (
                  <div key={input}>{input}</div>
                ))}
              </dd>
            </>
          )}
        </dl>
        {lab.error && <p role="alert">{lab.error.message}</p>}
        {state === "failed" && lab.status?.message && (
          <p role="alert">{lab.status.message}</p>
        )}
        <div className="row nb-selected-actions">
          {running && server?.url ? (
            <a
              className="button primary"
              href={server.url}
              target="_blank"
              rel="noreferrer"
            >
              Return to notebook
            </a>
          ) : (
            <button
              className="primary"
              disabled={busy}
              onClick={() => lab.launch.mutate(file)}
            >
              {state === "failed" ? "Retry opening" : "Open notebook"}
            </button>
          )}
          {!marimo && server?.url && (
            <a
              className="button"
              href={server.url}
              target="_blank"
              rel="noreferrer"
            >
              Return to JupyterLab
            </a>
          )}
          {server || busy ? (
            <button disabled={busy} onClick={stop}>
              {marimo ? "Stop" : "Stop JupyterLab"}
            </button>
          ) : (
            <button
              aria-expanded={panel === "duplicate"}
              onClick={() =>
                show(panel === "duplicate" ? undefined : "duplicate")
              }
            >
              Duplicate
            </button>
          )}
          <button
            aria-expanded={panel === "edit"}
            onClick={() => show(panel === "edit" ? undefined : "edit")}
          >
            Edit
          </button>
        </div>
      </div>
      <NotebookCover
        topic={topicFor(item.name, project.covers?.[item.name])}
        seed={item.name}
        size="large"
      />
      {panel && (
        <div className="nb-edit">
          {panel === "edit" && (
            <>
              <CoverPicker
                name={item.name}
                chosen={isTopic(saved) ? saved : null}
                choose={(topic) => choose.mutate(topic)}
                disabled={choose.isPending}
              />
              {choose.error && <p role="alert">{choose.error.message}</p>}
            </>
          )}
          <NotebookActions
            key={panel}
            panel
            start={panel === "duplicate" ? "duplicate" : undefined}
            status={lab.status}
            workspace={workspace}
            project={project}
            file={file}
          />
        </div>
      )}
    </section>
  );
}
