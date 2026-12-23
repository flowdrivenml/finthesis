import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArchiveRestore } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { ErrorNotice, title, type Request } from "./OperationControls";
import { LabStatus, useLab } from "./lab";
import { NewProject } from "./Projects";
import { PythonPreview } from "./PythonPreview";
import { label, type Editor } from "./notebooks";

export type Saved = { family: string; name: string; version: string };
type Entry = { name: string; slot: string };
type Preview = {
  code: string;
  snippet: string;
  script: string;
  registry: string;
  sha256: string;
  mode: "reference" | "snapshot";
  plan: string;
  run: string;
};
type Revision = {
  name: string;
  status: string;
  references: string[];
  executions: string[];
  unreadable: string[];
};

function useReopen(family: string, workspace: Workspace) {
  const client = useQueryClient();
  return async (name: string) => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["archives", family] }),
      client.invalidateQueries({ queryKey: ["workflows"] }),
      client.invalidateQueries({ queryKey: ["recipe", family, name] }),
    ]);
    workspace.navigate(
      "/workflows?family=" + family + "&recipe=" + encodeURIComponent(name),
    );
  };
}

export function Archived({
  family,
  workspace,
}: {
  family: string;
  workspace: Workspace;
}) {
  const [open, expand] = useState(false);
  const reopen = useReopen(family, workspace);
  const archives = useQuery({
    queryKey: ["archives", family],
    queryFn: ({ signal }) =>
      api<Entry[]>("/recipe-library/archives/" + family, signal),
    enabled: open,
  });
  const restore = useMutation({
    mutationFn: (entry: Entry) =>
      post<{ name: string }>("/recipe-library/restore", { family, ...entry }),
    onSuccess: async ({ name }) => {
      await reopen(name);
      expand(false);
    },
  });
  return (
    <div className="stack">
      <button
        aria-expanded={open}
        title="Browse and restore archived recipes"
        onClick={() => expand(!open)}
      >
        <ArchiveRestore />
        Archived
      </button>
      {open && (
        <div className="stack">
          <ErrorNotice error={archives.error || restore.error} />
          {archives.data?.length === 0 && (
            <p>No archived recipes in this family.</p>
          )}
          {archives.data?.map((item) => (
            <div key={item.slot} className="between">
              <span>
                {item.name}.toml · {item.slot.slice(0, 8)}
              </span>
              <button
                disabled={restore.isPending}
                onClick={() => {
                  if (
                    window.confirm(
                      "Restore " + item.name + " to the shared recipe library?",
                    )
                  )
                    restore.mutate(item);
                }}
              >
                Restore
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Python({
  preview,
  saved,
  workspace,
  exportMode,
  onSwitchMode,
  loadingMode,
}: {
  preview: Preview;
  saved: Saved & { options: Partial<Request> };
  workspace: Workspace;
  exportMode: "reference" | "snapshot";
  onSwitchMode: (mode: "reference" | "snapshot") => void;
  loadingMode: boolean;
}) {
  const { projects, project, select } = workspace;
  const [editor, choose] = useState<Editor>("marimo");
  const [notebook, setName] = useState(saved.name);
  const client = useQueryClient();

  const create = useMutation({
    mutationFn: async () => {
      const payload = {
        ...saved,
        mode: exportMode,
        registry: preview.registry,
        editor,
        project,
        notebook,
      };
      const response = await post<{ notebook: string }>(
        "/recipe-library/notebook",
        payload,
      );
      return { ...payload, notebook: response.notebook };
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });

  const created = create.data;
  const lab = useLab(
    created?.project ?? "",
    created?.editor ?? editor,
    created?.editor === "marimo" ? created.notebook : undefined,
  );

  return (
    <section className="stack">
      <div className="between">
        <h3>
          Python · {saved.name}
          {saved.options.action ? ` (${title(saved.options.action)})` : ""}
        </h3>
        <div className="segmented" role="radiogroup" aria-label="Export mode">
          <button
            type="button"
            role="radio"
            aria-checked={exportMode === "reference"}
            className={exportMode === "reference" ? "selected" : ""}
            disabled={loadingMode}
            onClick={() => onSwitchMode("reference")}
          >
            Saved recipe
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={exportMode === "snapshot"}
            className={exportMode === "snapshot" ? "selected" : ""}
            disabled={loadingMode}
            onClick={() => onSwitchMode("snapshot")}
          >
            Self-contained
          </button>
        </div>
      </div>

      <PythonPreview
        code={preview.snippet}
        downloadCode={preview.script}
        filename={`${saved.name}.py`}
        title={
          exportMode === "reference"
            ? `${saved.name}.py — loads saved recipe with revision check`
            : `${saved.name}.py — self-contained snapshot`
        }
      />

      {preview.run && (
        <p className="op-warning">
          Execution can download archives, run the Engine and write registry
          records. Review the plan before executing.
        </p>
      )}

      <details>
        <summary className="muted">Reproducibility details</summary>
        <div className="stack muted" style={{ fontSize: 13 }}>
          <span>
            Reflects the saved recipe <strong>{saved.name}</strong> in{" "}
            <strong>{workspace.context.environment}</strong>. Unsaved edits are
            not included.
          </span>
          <span className="mono">Registry: {preview.registry}</span>
          <span className="mono">Recipe SHA-256: {preview.sha256}</span>
        </div>
      </details>

      {created ? (
        <div className="stack">
          <div className="row">
            <code>{created.notebook}</code>
            <button
              className="primary"
              disabled={lab.busy}
              onClick={() => lab.launch.mutate(created.notebook)}
            >
              Open in {label[created.editor]}
            </button>
            {lab.state === "ready" && (
              <button
                disabled={lab.busy}
                onClick={() => {
                  if (
                    window.confirm(
                      "Stop this editor session and its kernels? Save all work first.",
                    )
                  )
                    lab.stop.mutate();
                }}
              >
                Stop {label[created.editor]}
              </button>
            )}
            <button disabled={lab.busy} onClick={() => create.reset()}>
              Create another
            </button>
          </div>
          <LabStatus lab={lab} />
        </div>
      ) : (
        <>
          <fieldset className="op-fields" disabled={create.isPending}>
            <label>
              Research project
              <select value={project} onChange={(e) => select(e.target.value)}>
                <option value="">Select a project</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Notebook environment
              <select
                value={editor}
                onChange={(e) => choose(e.target.value as Editor)}
              >
                <option value="marimo">marimo</option>
                <option value="jupyter">JupyterLab</option>
              </select>
            </label>
            <label>
              Workflow notebook name
              <input
                value={notebook}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
          </fieldset>
          <details open={!projects.length}>
            <summary>Create a new project</summary>
            <NewProject created={select} />
          </details>
          <div className="row">
            <button
              className="primary"
              disabled={create.isPending || !project || !notebook.trim()}
              onClick={() => create.mutate()}
            >
              Create workflow notebook
            </button>
            <span className="muted">No cells run on creation.</span>
          </div>
        </>
      )}
      <ErrorNotice error={create.error} />
    </section>
  );
}

export function Library({
  workspace,
  saved,
  request,
  actionSignal = null,
}: {
  workspace: Workspace;
  saved: Saved;
  request: Request;
  actionSignal?: { kind: string; n: number } | null;
}) {
  const reopen = useReopen(saved.family, workspace);
  const [destination, setName] = useState("");
  const [mode, show] = useState("");
  const [exportMode, setExportMode] = useState<"reference" | "snapshot">(
    "reference",
  );
  const options = { ...request } as Partial<Request>;
  delete options.family;
  delete options.reference;
  delete options.version;

  const python = useMutation({
    mutationFn: (m: "reference" | "snapshot") =>
      post<Preview>("/recipe-library/python", { ...saved, options, mode: m }),
  });
  const revise = useMutation({
    mutationFn: (action: string) =>
      post<Revision>("/recipe-library/revise", {
        ...saved,
        action,
        ...(action === "duplicate" ? { destination } : {}),
      }),
    onSuccess: async (result) => {
      if (result.status === "duplicated") await reopen(result.name);
      if (result.status === "deleted") await reopen("");
    },
  });
  const review = revise.data;
  const [handledSignal, setHandledSignal] = useState(0);
  useEffect(() => {
    if (actionSignal && actionSignal.n > handledSignal) {
      setHandledSignal(actionSignal.n);
      show(actionSignal.kind);
      revise.reset();
      if (actionSignal.kind === "python") python.mutate(exportMode);
      if (actionSignal.kind === "archive") revise.mutate("review");
    }
  }, [actionSignal, exportMode, handledSignal, python, revise]);

  return (
    <div className="secondary-actions">
      {mode === "python" && python.data && (
        <Python
          preview={python.data}
          saved={{ ...saved, options }}
          workspace={workspace}
          exportMode={exportMode}
          loadingMode={python.isPending}
          onSwitchMode={(next) => {
            setExportMode(next);
            python.mutate(next);
          }}
        />
      )}
      {mode === "duplicate" && (
        <>
          <p className="muted">
            The new file preserves every setting and source identity. Review the
            bindings before running it.
          </p>
          <div className="row">
            <label>
              Copy name
              <input
                value={destination}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <button
              disabled={!destination.trim() || revise.isPending}
              onClick={() => revise.mutate("duplicate")}
            >
              Save copy
            </button>
          </div>
        </>
      )}
      {mode === "archive" && review && (
        <div className="stack">
          <p>
            Archive {saved.name}.toml for both testing and production. Retained
            runs and datasets stay available.
          </p>
          {review.references?.length > 0 && (
            <p>Referenced by {review.references.join(", ")}</p>
          )}
          {review.executions?.length > 0 && (
            <p>Retained executions · {review.executions.join(", ")}</p>
          )}
          {review.unreadable?.length > 0 && (
            <p>Unreadable dependencies · {review.unreadable.join(", ")}</p>
          )}
          {review.status === "ready_to_delete" ? (
            <div>
              <button
                disabled={revise.isPending}
                onClick={() => revise.mutate("archive")}
              >
                Confirm archive
              </button>
            </div>
          ) : (
            <p className="op-warning">Resolve dependencies before archiving.</p>
          )}
        </div>
      )}
      <ErrorNotice error={mode === "python" ? python.error : revise.error} />
    </div>
  );
}
