import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { X } from "lucide-react";
import { post, type Project, type Workspace } from "../api";
import { EnvironmentSelect } from "../Environments";
import { editorFor } from "../notebooks";
import { useLab } from "../lab";
import { editorTab } from "../notebooks";
import { CodeBlock } from "./highlight";
import { categories, type Draft, type Item, type Review } from "./model";

export type Mode = "new" | "save" | "import" | "copy" | "edit";

export function fields(
  project: string,
  notebook = "",
  item?: Item,
  edit = false,
): Draft {
  return {
    project: project || null,
    notebook,
    name: item ? (edit ? item.name : item.name.slice(0, 91) + "-copy") : "",
    description: item?.description ?? "",
    tags: item?.tags ?? "",
    preferred_environment: item?.preferred_environment ?? "",
    category:
      item && item.scope !== "builtin" && item.category !== "custom"
        ? item.category
        : "",
    editor: item?.editor ?? (notebook ? editorFor(notebook) : "marimo"),
    scope: edit && item?.scope === "project" ? "project" : "workspace",
    reference: item?.reference ?? "",
    fingerprint: item?.fingerprint ?? "",
    edit,
  };
}
export function options(value: Draft) {
  const { notebook, ...fields } = value;
  void notebook;
  return fields;
}

export function TemplateForm({
  mode,
  initial,
  close,
  refresh,
  navigate,
  projects,
}: {
  projects: Project[];
  mode: Mode;
  initial: Draft;
  close: () => void;
  refresh: () => void;
  navigate: Workspace["navigate"];
}) {
  const [draft, setDraft] = useState(initial);
  const [file, setFile] = useState<File>();
  const [rebind, setRebind] = useState(false);
  const [parameterize, setParameterize] = useState<string[]>([]);
  const [review, setReview] = useState<Review>();
  const [message, setMessage] = useState("");
  const lab = useLab(
    draft.project || "",
    draft.editor,
    draft.notebook || undefined,
  );
  const writes = mode === "new" || mode === "edit";
  const [editing, setEditing] = useState(writes && !initial.notebook);
  const holder = projects.find((p) => p.id === draft.project);
  function patch(changes: Partial<Draft>) {
    setDraft({ ...draft, ...changes });
    if (changes.editor) setParameterize([]);
    setReview(undefined);
  }
  const action = useMutation({
    mutationFn: async (tab: Window | null) => {
      try {
        if (editing) {
          const created = await post<Draft>(
            "/templates/drafts",
            options(draft),
          );
          setDraft(created);
          setEditing(false);
          lab.launch.mutate(created.notebook, tab);
          refresh();
        } else {
          const data = {
            ...draft,
            rebind,
            parameterize,
            upload: await file?.text(),
            confirm: review?.digest,
          };
          if (review?.digest) {
            await post("/templates/publish", data);
            refresh();
            close();
          } else {
            setReview(await post<Review>("/templates/review", data));
          }
        }
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
  });
  return (
    <form
      className="panel pad stack template-form"
      aria-label="Template details"
      onSubmit={(e) => {
        e.preventDefault();
        action.mutate(editing ? editorTab() : null);
      }}
    >
      <div className="between">
        <h2>
          {editing
            ? draft.edit
              ? "Edit template"
              : "New template"
            : mode === "save"
              ? "Save as Template"
              : mode === "copy"
                ? "Duplicate template"
                : mode === "import"
                  ? "Import notebook"
                  : "Publish template"}
        </h2>
        <button
          aria-label="Close template editor"
          type="button"
          className="icon"
          onClick={close}
        >
          <X />
        </button>
      </div>
      {editing && !draft.project && (
        <p>
          Choose an active project to hold the editable draft, or{" "}
          <button type="button" onClick={() => navigate("/projects")}>
            create a project
          </button>
          .
        </p>
      )}
      <fieldset className="template-fields" disabled={action.isPending}>
        {(mode === "save" || editing) && !draft.edit && (
          <label>
            {mode === "save" ? "Source project" : "Draft project"}
            <select
              required
              value={draft.project ?? ""}
              onChange={(e) =>
                patch({ project: e.target.value || null, notebook: "" })
              }
            >
              <option value="">Select a project</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {mode === "save" && (
          <label>
            Source notebook
            <select
              required
              value={draft.notebook}
              onChange={(e) =>
                patch({
                  notebook: e.target.value,
                  editor: editorFor(e.target.value),
                })
              }
            >
              <option value="">Select a notebook</option>
              {holder?.notebooks.map((file) => (
                <option key={file} value={file}>
                  {file.slice("notebooks/".length)}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Template name
          <input
            required
            pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,95}"
            disabled={draft.edit}
            value={draft.name}
            onChange={(e) => patch({ name: e.target.value })}
            placeholder="depth-analysis"
          />
        </label>
        {mode === "import" ? (
          <label>
            Notebook file
            <input
              type="file"
              accept=".py,.ipynb"
              required
              onChange={(e) => {
                const selected = e.target.files?.[0];
                setFile(selected);
                setMessage(
                  selected && !/\.(ipynb|py)$/.test(selected.name)
                    ? "Choose a .py or .ipynb notebook."
                    : selected && selected.size > 8 * 1024 ** 2
                      ? "Use a notebook smaller than 8 MiB."
                      : "",
                );
                if (selected) patch({ editor: editorFor(selected.name) });
              }}
            />
          </label>
        ) : (
          <label>
            Editor
            <select
              value={draft.editor}
              disabled={!editing || mode === "edit"}
              onChange={(e) =>
                patch({
                  editor: e.target.value === "marimo" ? "marimo" : "jupyter",
                })
              }
            >
              <option value="marimo">marimo</option>
              <option value="jupyter">JupyterLab</option>
            </select>
          </label>
        )}
        <label>
          Scope
          <select
            value={draft.scope}
            disabled={draft.edit}
            onChange={(e) =>
              patch({
                scope: e.target.value === "project" ? "project" : "workspace",
              })
            }
          >
            <option value="workspace">Personal · shared across projects</option>
            <option value="project" disabled={!draft.project}>
              Current project
            </option>
          </select>
        </label>
        <EnvironmentSelect
          value={draft.preferred_environment}
          onChange={(preferred_environment) => patch({ preferred_environment })}
          inherit
          label="Preferred environment"
        />
        <label>
          Description
          <input
            value={draft.description}
            maxLength={256}
            onChange={(e) => patch({ description: e.target.value })}
          />
        </label>
        <label>
          Category
          <select
            value={draft.category}
            onChange={(e) => patch({ category: e.target.value })}
          >
            <option value="">Custom research</option>
            {Object.entries(categories)
              .filter(([key]) => key !== "custom")
              .map(([key, [name]]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
          </select>
        </label>
        <label>
          Tags
          <input
            value={draft.tags}
            maxLength={128}
            onChange={(e) => patch({ tags: e.target.value })}
            placeholder="depth, liquidity"
          />
        </label>
      </fieldset>
      {draft.notebook && (
        <div className="row">
          <code>{draft.notebook}</code>
          {mode !== "save" && (
            <>
              <button
                type="button"
                disabled={lab.busy}
                onClick={() => lab.launch.mutate(draft.notebook)}
              >
                Reopen draft
              </button>
              <span className="muted">
                Save in the notebook editor before reviewing.
              </span>
            </>
          )}
        </div>
      )}
      {!editing && (
        <>
          <p className="muted">
            The original stays intact and only this notebook is copied. Jupyter
            outputs are removed from the template. Check the source for secrets
            and local paths.
          </p>
          {(mode === "save" || mode === "import") && (
            <label className="row">
              <input
                type="checkbox"
                checked={rebind}
                onChange={(e) => {
                  setRebind(e.target.checked);
                  setReview(undefined);
                }}
              />
              Replace the generated dataset binding with a new selection at
              notebook creation
            </label>
          )}
        </>
      )}
      {review && (
        <>
          <div>
            <h3>Review the independent copy</h3>
            <p>{review.binding}</p>
            <p>Imports · {review.dependencies.join(", ") || "None detected"}</p>
            <p>Parameters · {review.parameters.join(", ") || "None"}</p>
          </div>
          {review.candidates.length > 0 && (
            <fieldset>
              <legend>Offer scalar assignments as notebook parameters</legend>
              <div className="row">
                {review.candidates.map((key) => (
                  <label key={key} className="row">
                    <input
                      type="checkbox"
                      checked={parameterize.includes(key)}
                      onChange={(event) => {
                        setParameterize(
                          event.target.checked
                            ? [...parameterize, key]
                            : parameterize.filter((k) => k !== key),
                        );
                        setReview({ ...review, digest: "" });
                      }}
                    />
                    <code>{key}</code>
                  </label>
                ))}
              </div>
              <p className="muted text-sm">
                Selected assignments keep their original values as editable
                defaults. Review again to confirm.
              </p>
            </fieldset>
          )}
          <CodeBlock
            code={review.source}
            language={draft.editor === "marimo" ? "python" : "json"}
            label="reviewed template source"
          />
        </>
      )}
      {(message || action.error || lab.error) && (
        <p role="alert">
          {message || action.error?.message || lab.error?.message}
        </p>
      )}
      <div className="row">
        <button
          className="primary"
          disabled={
            !!message ||
            action.isPending ||
            lab.busy ||
            (editing && !draft.project)
          }
        >
          {editing
            ? "Create and open draft"
            : review?.digest
              ? "Publish template"
              : "Review template"}
        </button>
        <button type="button" onClick={close}>
          Close
        </button>
      </div>
    </form>
  );
}
