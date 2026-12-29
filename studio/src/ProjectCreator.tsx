import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FolderPlus } from "lucide-react";
import { post, type Workspace, type Project } from "./api";
import type { components } from "./schema";
import { EnvironmentSelect, useEnvironments } from "./Environments";
import { NotebookFields, useDraft } from "./NotebookFields";
import { editorTab, parameters, label, type Editor } from "./notebooks";
import { bundleTitle, projectNamePattern, storedName } from "./names";
import { FromBundle } from "./projects/FromBundle";
import { useBundles, useStarters } from "./projects/Starters";

type Schema = components["schemas"];
export function ProjectSettings({
  project,
  open,
}: {
  project: Project;
  open?: boolean;
}) {
  const client = useQueryClient();
  const envs = useEnvironments();
  const [chosen, set] = useState(project.environment);
  const update = useMutation({
    mutationFn: () =>
      post("/environments/assign", {
        project: project.id,
        environment: chosen,
      }),
    onSuccess: () =>
      Promise.all(
        ["projects", "environments"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
  });
  return (
    <details className="my-2" open={open}>
      <summary>
        Python ·{" "}
        {envs.data?.find((e) => e.id === project.environment)?.name ??
          "Check project settings"}
      </summary>
      <div className="row py-2">
        <EnvironmentSelect value={chosen} onChange={set} />
        <button
          disabled={update.isPending || project.environment === chosen}
          onClick={() => update.mutate()}
        >
          Apply to project
        </button>
      </div>
      <p className="muted">
        Notebook overrides take precedence. Save your work and restart active
        sessions to switch interpreters.
      </p>
      {update.error && <p role="alert">{update.error.message}</p>}
    </details>
  );
}

export function ProjectCreator({ workspace }: { workspace: Workspace }) {
  const { select, navigate } = workspace;
  const params = new URLSearchParams(location.search);
  const client = useQueryClient();
  const [name, setName] = useState("");
  const stored = storedName(name);
  const [description, describe] = useState("");
  const [environment, choose] = useState(
    params.get("environment") || "standard",
  );
  const [isolated, isolate] = useState(false);
  const [runtime, setRuntime] = useState("");
  const [python, setPython] = useState("3.13");
  const [initial, include] = useState(params.get("new") === "notebook");
  const [editor, setEditor] = useState<Editor>(
    params.get("editor") === "jupyter" ? "jupyter" : "marimo",
  );
  const draft = useDraft("new", editor, true, params.get("template") ?? "");
  const starters = useStarters();
  const bundles = useBundles();
  const [source, setSource] = useState(
    params.get("starter") ?? params.get("bundle") ?? "",
  );
  const starter = starters.data?.find((s) => s.key === source);
  const bundle = bundles.data?.find((b) => b.reference === source);
  const [created, retain] = useState<Project>();
  const [file, save] = useState("");
  const [status, report] = useState("");
  function finish(project: Project, path?: string) {
    select(project.id);
    navigate(
      path
        ? "/notebooks/" + project.id + "?file=" + encodeURIComponent(path)
        : "/projects/" + project.id,
    );
  }
  const create = useMutation({
    mutationFn: async (tab: Window | null) => {
      let id = environment;
      if (isolated && !created) {
        report("Installing Python and notebook tools…");
        const installed = await post<{ id: string }>("/environments/create", {
          name: runtime,
          python,
          packages: [],
        });
        id = installed.id;
        choose(id);
        isolate(false);
        void client.invalidateQueries({ queryKey: ["environments"] });
      }
      report("Creating the project…");
      const project =
        created ??
        (await post<Project>("/projects", {
          name: stored,
          description,
          environment: id,
          starter: starter?.key ?? "",
        }));
      retain(project);
      localStorage.setItem("editor:" + project.id, editor);
      void client.invalidateQueries({ queryKey: ["projects"] });
      if (!initial || starter) {
        finish(project);
        return;
      }
      if (!draft.template) throw new Error("Choose a template.");
      const body = {
        name: draft.name,
        template: draft.template.reference,
        editor,
        parameters: parameters(draft.template, draft.params),
      };
      report("Preparing the notebook…");
      const result = await post<{ notebook: string }>(
        "/projects/" + project.id + "/notebooks",
        body,
      );
      save(result.notebook);
      await client.invalidateQueries({ queryKey: ["projects"] });
      report("Starting " + label[editor] + "…");
      const opened = await post<Schema["Status"]>(
        "/projects/" +
          project.id +
          (editor === "marimo" ? "/marimo/" : "/lab/") +
          "open",
        { notebook: result.notebook },
      );
      if (!opened.url)
        throw new Error(
          opened.message || "Open the saved file from Notebooks.",
        );
      if (tab && !tab.closed) tab.location.replace(opened.url);
      finish(project, result.notebook);
    },
    onError: (_, tab) => tab?.close(),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["environments"] });
    },
  });
  const startFrom = (
    <label>
      Start from
      <select
        aria-label="Start from"
        value={source}
        disabled={!!created || create.isPending}
        onChange={(e) => setSource(e.target.value)}
      >
        <option value="">A blank project</option>
        {starters.data?.map((s) => (
          <option key={s.key} value={s.key}>
            {s.title}
          </option>
        ))}
        {bundles.data?.map((b) => (
          <option key={b.reference} value={b.reference}>
            {bundleTitle(b.reference)}
          </option>
        ))}
      </select>
    </label>
  );
  if (bundle)
    return (
      <div className="panel pad stack project-create">
        <div className="between">
          <h2>New project</h2>
          <button type="button" onClick={() => navigate("/projects")}>
            Cancel
          </button>
        </div>
        {startFrom}
        <FromBundle
          key={source}
          item={bundle}
          choose={(id) => {
            select(id);
            navigate("/projects/" + id);
          }}
        />
      </div>
    );
  return (
    <form
      className="panel pad stack project-create"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate(initial && !starter ? editorTab() : null);
      }}
    >
      <div className="between">
        <h2>{created ? "Project created · " + stored : "New project"}</h2>
        <button
          type="button"
          disabled={create.isPending}
          onClick={() =>
            created ? finish(created, file) : navigate("/projects")
          }
        >
          {created ? "View project" : "Cancel"}
        </button>
      </div>
      {file ? (
        <p role="status">Saved {file}. Open it from your project.</p>
      ) : (
        <>
          {startFrom}
          {starter && (
            <p className="muted">
              {starter.description} Creates {starter.notebooks.join(", ")}.
            </p>
          )}
          <fieldset className="stack" disabled={!!created || create.isPending}>
            <div className="project-fields">
              <label>
                Project name
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                  pattern={projectNamePattern}
                  title="Letters, digits, spaces, underscores and hyphens"
                  placeholder="liquidity"
                  aria-describedby={
                    stored !== name ? "project-stored-name" : undefined
                  }
                />
                {stored && stored !== name && (
                  <small id="project-stored-name" className="muted">
                    Will be created as <code>{stored}</code>
                  </small>
                )}
              </label>
              <label>
                Description
                <input
                  value={description}
                  onChange={(e) => describe(e.target.value)}
                  maxLength={500}
                  placeholder="Research question or scope"
                />
              </label>
            </div>
            <div className="row">
              {isolated ? (
                <>
                  <label>
                    Environment name
                    <input
                      value={runtime}
                      onChange={(e) => setRuntime(e.target.value)}
                      required
                      pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,63}"
                    />
                  </label>
                  <label>
                    Python version
                    <select
                      value={python}
                      onChange={(e) => setPython(e.target.value)}
                    >
                      {["3.12", "3.13", "3.14"].map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  </label>
                </>
              ) : (
                <EnvironmentSelect value={environment} onChange={choose} />
              )}
              <label className="row">
                <input
                  type="checkbox"
                  checked={isolated}
                  onChange={(e) => isolate(e.target.checked)}
                />
                Create isolated environment
              </label>
            </div>
            {isolated && (
              <p className="muted">
                Installs the research tools with uv. The environment remains
                available if a later step fails.
              </p>
            )}
            {!starter && (
              <>
                <label>
                  Preferred editor
                  <select
                    value={editor}
                    onChange={(e) => {
                      draft.reset();
                      setEditor(e.target.value as Editor);
                    }}
                  >
                    <option value="marimo">marimo</option>
                    <option value="jupyter">JupyterLab</option>
                  </select>
                </label>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={initial}
                    onChange={(e) => include(e.target.checked)}
                  />
                  Include an initial notebook
                </label>
              </>
            )}
          </fieldset>
          {initial && !starter && (
            <fieldset disabled={create.isPending} className="stack">
              <div className="project-fields">
                <NotebookFields
                  draft={draft}
                  editor={editor}
                  choose={setEditor}
                  showEditor={false}
                />
              </div>
            </fieldset>
          )}
        </>
      )}
      {[create.error, draft.templates.error].map(
        (err) =>
          err && (
            <p key={err.message} role="alert">
              {err.message}
            </p>
          ),
      )}
      {create.isPending && <p role="status">{status}</p>}
      {!file && (
        <div className="row">
          <button
            className="primary"
            disabled={
              create.isPending || (!starter && initial && !draft.template)
            }
          >
            <FolderPlus />
            {!initial || starter
              ? "Create project"
              : "Create & open in " + label[editor]}
          </button>
        </div>
      )}
    </form>
  );
}
