import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  ChartColumn,
  Database,
  Workflow,
  ArrowLeftRight,
  ChartScatter,
  ChartLine,
  ShieldCheck,
  Rows3,
  FlaskConical,
  SlidersHorizontal,
  Files,
  Layers,
  NotebookPen,
  Plus,
  Search,
  Upload,
  X,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { label, editorFor } from "./notebooks";
import { editorTab, useLab } from "./Projects";
import { EnvironmentSelect } from "./Environments";
import "./Templates.css";

type Item = components["schemas"]["GalleryItem"];
type Draft = components["schemas"]["GalleryDraft"];
type Review = components["schemas"]["GalleryReview"];
type Mode = "new" | "save" | "import" | "copy" | "edit";
const PRIMARY_BUILTINS = new Set(["blank", "exploration", "optimize"]);

const icons: Record<string, typeof NotebookPen> = {
  blank: NotebookPen,
  exploration: ChartScatter,
  optimize: FlaskConical,
  "dataset-inspection": Database,
  pipeline: Workflow,
  "cross-exchange": ArrowLeftRight,
  trades: ChartLine,
  depth: Layers,
  quality: ShieldCheck,
  distribution: ChartColumn,
  "multi-instrument": Rows3,
  parameterized: SlidersHorizontal,
  studies: FlaskConical,
};
const names: Record<string, string> = {
  blank: "Blank notebook",
  exploration: "Explore dataset",
  optimize: "Optimize and track",
  "dataset-inspection": "Dataset inspection",
  pipeline: "Historical data pipeline",
  trades: "Trade analysis",
  depth: "Order book inspection",
  quality: "Data quality and integrity",
  "multi-instrument": "Multi-instrument research",
  "cross-exchange": "Cross-exchange research",
  parameterized: "Parameterized experiment",
  studies: "Study comparison",
  distribution: "Event distribution",
};
const scopes: Record<string, string> = {
  builtin: "Built-in",
  workspace: "Personal",
  project: "Project",
};
function title(item: Item) {
  return item.scope !== "builtin"
    ? item.name
    : item.editor === "jupyter"
      ? "Jupyter exploration"
      : (names[item.name] ?? item.name);
}
function identity(item: Item) {
  return item.editor + ":" + item.reference;
}
function fields(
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
    editor: item?.editor ?? (notebook ? editorFor(notebook) : "marimo"),
    scope: edit && item?.scope === "project" ? "project" : "workspace",
    reference: item?.reference ?? "",
    fingerprint: item?.fingerprint ?? "",
    edit,
  };
}
function options(value: Draft) {
  const { notebook, ...fields } = value;
  void notebook;
  return fields;
}
function structuredPreview(editor: "marimo" | "jupyter", raw: string): string {
  if (editor === "jupyter") {
    try {
      const doc = JSON.parse(raw) as {
        cells?: Array<{ cell_type?: string; source?: string | string[] }>;
      };
      if (Array.isArray(doc.cells)) {
        const blocks = doc.cells.map((cell, idx) => {
          const text = Array.isArray(cell.source)
            ? cell.source.join("")
            : String(cell.source ?? "");
          const label =
            cell.cell_type === "markdown" ? "Markdown" : `Code ${idx + 1}`;
          return `── ${label} ──\n${text.trim()}`;
        });
        return blocks.join("\n\n").trim() || "Empty notebook.";
      }
    } catch {
      return raw.trim();
    }
  }
  const lines = raw
    .split("\n")
    .filter(
      (line) =>
        !/^__generated_with\s*=/.test(line.trim()) &&
        !/^app\s*=\s*marimo\.App/.test(line.trim()) &&
        !/^if __name__\s*==/.test(line.trim()) &&
        !/^app\.run\(\)/.test(line.trim()),
    );
  return (
    lines
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim() || "Empty notebook."
  );
}

function Details({
  item,
  project,
  navigate,
  begin,
  refresh,
  close,
}: {
  item: Item;
  project: string;
  navigate: Workspace["navigate"];
  begin: (mode: Mode, draft: Draft) => void;
  refresh: () => void;
  close: () => void;
}) {
  const [rename, setRename] = useState(false);
  const [name, setName] = useState(item.name);
  const [remove, setRemove] = useState(false);
  const [showPreview, setShowPreview] = useState(false);
  const params = options(fields(project, "", item));
  const preview = useQuery({
    queryKey: [
      "gallery-source",
      project,
      item.reference,
      item.editor,
      item.fingerprint,
    ],
    enabled: showPreview,
    queryFn: () => post<string>("/templates/preview", params),
    retry: false,
  });
  const change = useMutation({
    mutationFn: () =>
      post("/templates/change", {
        ...params,
        edit: true,
        name: item.name,
        scope: item.scope,
        rename: rename ? name : null,
        delete: remove,
      }),
    onSuccess: refresh,
  });
  return (
    <section className="panel pad stack gallery-info">
      <div className="between">
        <div>
          <p className="eyebrow">
            {label[item.editor]} · {scopes[item.scope]}
          </p>
          <h2>{title(item)}</h2>
        </div>
        <button
          type="button"
          className="icon"
          aria-label="Close preview"
          onClick={close}
        >
          <X size={16} />
        </button>
      </div>
      <p>
        {item.description ||
          "Start a clean notebook tailored to your research task."}
      </p>
      <div className="row">
        <button
          className="primary"
          onClick={() =>
            navigate(
              (project
                ? "/notebooks/" + project + "?new=1&editor="
                : "/projects?new=notebook&editor=") +
                item.editor +
                "&template=" +
                encodeURIComponent(item.reference) +
                "&environment=" +
                encodeURIComponent(item.preferred_environment),
            )
          }
        >
          <Plus />
          Use template
        </button>
        <button onClick={() => setShowPreview((v) => !v)}>
          {showPreview ? "Hide preview" : "Preview"}
        </button>
        <button onClick={() => begin("copy", fields(project, "", item))}>
          <Files />
          Duplicate
        </button>
      </div>
      <dl>
        <dt>Dependencies</dt>
        <dd>{item.dependencies.join(", ") || "None declared"}</dd>
        {Object.keys(item.parameters).length > 0 && (
          <>
            <dt>Parameters</dt>
            <dd>{Object.keys(item.parameters).join(", ")}</dd>
          </>
        )}
        {item.tags && (
          <>
            <dt>Tags</dt>
            <dd>{item.tags}</dd>
          </>
        )}
      </dl>
      {preview.error && <p role="alert">{preview.error.message}</p>}
      {showPreview && preview.isLoading && (
        <p className="muted">Loading preview…</p>
      )}
      {showPreview && preview.data && (
        <pre tabIndex={0}>{structuredPreview(item.editor, preview.data)}</pre>
      )}
      {item.scope !== "builtin" && (
        <div className="row">
          <button
            onClick={() => begin("edit", fields(project, "", item, true))}
          >
            Edit
          </button>
          <button
            onClick={() => {
              setRename(true);
              setRemove(false);
            }}
          >
            Rename
          </button>
          <button
            onClick={() => {
              setRemove(true);
              setRename(false);
            }}
          >
            Delete
          </button>
        </div>
      )}
      {(rename || remove) && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            change.mutate();
          }}
        >
          {rename ? (
            <label>
              New template name
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
          ) : (
            <p>
              Remove {item.name} from this collection? Existing notebooks remain
              unchanged.
            </p>
          )}
          <div className="row">
            <button disabled={change.isPending}>
              {rename ? "Save name" : "Confirm deletion"}
            </button>
            <button
              type="button"
              onClick={() => {
                setRename(false);
                setRemove(false);
              }}
            >
              Cancel
            </button>
          </div>
          {change.error && <p role="alert">{change.error.message}</p>}
        </form>
      )}
    </section>
  );
}

function Editor({
  mode,
  initial,
  close,
  refresh,
  navigate,
}: {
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
            The original stays intact. Check the source for secrets and local
            paths. Jupyter outputs are cleared.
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
          <pre tabIndex={0}>{review.source}</pre>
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

function Gallery({ project, navigate }: Workspace) {
  const source = new URLSearchParams(location.search).get("source") ?? "";
  const client = useQueryClient();
  const [active, setActive] = useState("");
  const [editor, setEditor] = useState("");
  const [scope, setScope] = useState("");
  const [search, setSearch] = useState("");
  const [form, setForm] = useState<{ mode: Mode; draft: Draft } | null>(
    source ? { mode: "save", draft: fields(project, source) } : null,
  );
  const items = useQuery({
    queryKey: ["templates", "gallery", project],
    queryFn: ({ signal }) =>
      api<Item[]>(
        "/templates" + (project ? "?project=" + project : ""),
        signal,
      ),
  });
  const drafts = useQuery({
    queryKey: ["templates", "drafts", project],
    queryFn: ({ signal }) =>
      api<Draft[]>("/templates/drafts?project=" + project, signal),
    enabled: !!project,
  });
  function refresh() {
    void client.invalidateQueries({ queryKey: ["templates"] });
    void client.invalidateQueries({ queryKey: ["projects"] });
  }
  const visible = (items.data ?? []).filter(
    (t) =>
      (!editor || editor === t.editor) &&
      (!scope || scope === t.scope) &&
      [title(t), t.name, t.description, t.tags]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  const primary = visible.filter(
    (t) => t.scope !== "builtin" || PRIMARY_BUILTINS.has(t.name),
  );
  const legacy = visible.filter(
    (t) => t.scope === "builtin" && !PRIMARY_BUILTINS.has(t.name),
  );
  const selected = visible.find((t) => identity(t) === active);
  function renderCard(t: Item) {
    const Icon =
      t.editor === "jupyter"
        ? BookOpen
        : (t.scope === "builtin" && icons[t.name]) || NotebookPen;
    return (
      <button
        className="gallery-card"
        key={identity(t)}
        onClick={() => setActive(identity(t))}
        aria-pressed={selected === t}
      >
        <span className="between">
          <Icon />
          <small>
            {label[t.editor]} · {scopes[t.scope]}
          </small>
        </span>
        <strong>{title(t)}</strong>
        <span>
          {t.description || t.tags || "Begin with a research question."}
        </span>
      </button>
    );
  }
  function begin(mode: Mode, draft: Draft) {
    setForm({ mode, draft });
  }
  return (
    <div className="stack gallery">
      <div className="between">
        <div>
          <div className="eyebrow">Research library</div>
          <h1>Templates</h1>
        </div>
        {!form && (
          <div className="row">
            <button onClick={() => begin("import", fields(project))}>
              <Upload />
              Import notebook
            </button>
            <button
              className="primary"
              onClick={() => begin("new", fields(project))}
            >
              <Plus />
              New template
            </button>
          </div>
        )}
      </div>
      {form ? (
        <Editor
          mode={form.mode}
          initial={form.draft}
          close={() => {
            setForm(null);
            if (source) navigate("/templates");
          }}
          refresh={refresh}
          navigate={navigate}
        />
      ) : (
        <>
          {(items.error || drafts.error) && (
            <p role="alert">{items.error?.message || drafts.error?.message}</p>
          )}
          {!!drafts.data?.length && (
            <div className="row">
              <span className="eyebrow">Unpublished drafts</span>
              {drafts.data.map((d) => (
                <button key={d.notebook} onClick={() => begin("edit", d)}>
                  <NotebookPen />
                  {d.name} · {label[d.editor]}
                </button>
              ))}
            </div>
          )}
          <div className="row template-filters">
            <Search />
            <input
              type="search"
              aria-label="Search templates"
              placeholder="Search notebooks, topics or tags"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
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
              aria-label="Template collection"
              value={scope}
              onChange={(e) => setScope(e.target.value)}
            >
              <option value="">All collections</option>
              {Object.entries(scopes).map(([v, n]) => (
                <option key={v} value={v}>
                  {n}
                </option>
              ))}
            </select>
          </div>
          <div className="template-grid">
            <div className="stack">
              <div className="gallery-cards">
                {primary.map(renderCard)}
                {!items.isPending && !visible.length && (
                  <p>No templates match these filters.</p>
                )}
              </div>
              {legacy.length > 0 && (
                <details open={Boolean(search.trim())}>
                  <summary className="muted">
                    Additional examples ({legacy.length})
                  </summary>
                  <div className="gallery-cards" style={{ marginTop: 10 }}>
                    {legacy.map(renderCard)}
                  </div>
                </details>
              )}
            </div>
            {selected && (
              <Details
                key={identity(selected) + selected.fingerprint}
                item={selected}
                project={project}
                navigate={navigate}
                begin={begin}
                refresh={refresh}
                close={() => setActive("")}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
export default function Templates(props: Workspace) {
  return <Gallery key={props.project + location.search} {...props} />;
}
