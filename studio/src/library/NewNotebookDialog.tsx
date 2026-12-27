import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { post, type Project, type Workspace } from "../api";
import { CoverEditor } from "../covers/CoverEditor";
import { keep, type Saved } from "../covers/look.ts";
import { EnvironmentSelect } from "../Environments";
import { useLab } from "../lab";
import { notebookTitle, projectTitle } from "../names";
import {
  TemplateParameters,
  templateDisplayName,
  useDraft,
} from "../NotebookFields";
import { editorTab, label, parameters, type Editor } from "../notebooks";

/** Stands for the Scratchpad before its project exists. */
export const SCRATCH = "scratchpad";

export type NewNotebook = {
  project?: string;
  editor?: string | null;
  template?: string | null;
  environment?: string | null;
};

export function NewNotebookDialog({
  initial,
  projects,
  workspace,
  home = "/notebooks/",
  close,
}: {
  initial: NewNotebook;
  projects: Project[];
  workspace: Workspace;
  home?: "/notebooks/" | "/projects/";
  close: () => void;
}) {
  const pad = projects.find((p) => p.kind === "scratchpad");
  const [target, setTarget] = useState(
    initial.project || workspace.project || projects[0]?.id || SCRATCH,
  );
  const scratch = target === SCRATCH || (!!pad && target === pad.id);
  const project = projects.find((p) => p.id === target);
  const [cover, setCover] = useState<Saved>(null);
  const remembered = localStorage.getItem("editor:" + target);
  const [editor, setEditor] = useState<Editor>(
    (initial.editor ?? remembered) === "jupyter" ? "jupyter" : "marimo",
  );
  const [environment, setEnvironment] = useState(initial.environment ?? "");
  // Scratch notebooks are always plain, so they can be moved later.
  const draft = useDraft(
    scratch ? "" : target,
    editor,
    true,
    initial.template ?? "",
  );
  const [made, setMade] = useState("");
  const lab = useLab(made || (scratch ? (pad?.id ?? "") : target), editor);
  const client = useQueryClient();
  const [saved, setSaved] = useState("");
  const create = useMutation({
    mutationFn: async (tab: Window | null) => {
      try {
        let id = target;
        let notebook: string;
        if (scratch) {
          const result = await post<{ project: string; notebook: string }>(
            "/scratchpad/notebooks",
            { name: draft.name, editor, python_environment: environment },
          );
          id = result.project;
          notebook = result.notebook;
        } else {
          if (!draft.template) throw new Error("Choose a notebook template.");
          const result = await post<{ notebook: string }>(
            "/projects/" + target + "/notebooks",
            {
              editor,
              python_environment: environment,
              name: draft.name,
              template: draft.template.reference,
              parameters: parameters(draft.template, draft.params),
            },
          );
          notebook = result.notebook;
        }
        // Also clears a choice left behind by an older file of this name.
        await post("/projects/" + id + "/cover", {
          notebook: notebook.slice("notebooks/".length),
          look: keep(draft.name, cover),
        });
        return { id, notebook, tab };
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
    async onSuccess({ id, notebook, tab }) {
      setSaved(notebook);
      setMade(id);
      localStorage.setItem("editor:" + id, editor);
      if (tab)
        await post<{ url?: string | null }>(
          "/projects/" +
            id +
            (editor === "marimo" ? "/marimo/" : "/lab/") +
            "open",
          { notebook },
        ).then(
          (status) =>
            status.url ? tab.location.replace(status.url) : tab.close(),
          () => tab.close(),
        );
      void client.invalidateQueries({ queryKey: ["environments"] });
      void client.invalidateQueries({ queryKey: ["sessions"] });
      await client.invalidateQueries({ queryKey: ["projects"] });
      workspace.select(id);
      workspace.navigate(home + id + "?file=" + encodeURIComponent(notebook));
    },
  });
  const ready =
    !!draft.name &&
    (scratch || !!draft.template) &&
    !create.isPending &&
    !saved;
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="nb-dialog">
          <div className="between">
            <Dialog.Title>New notebook</Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" className="icon" aria-label="Close">
                <X />
              </button>
            </Dialog.Close>
          </div>
          <Dialog.Description className="muted">
            A new notebook has no reviewed data attached. For exact data inputs,
            choose Use in Research in Datasets.
          </Dialog.Description>
          <form
            className="stack"
            onSubmit={(event) => {
              event.preventDefault();
              const open = (
                event.nativeEvent as SubmitEvent
              ).submitter?.hasAttribute("data-open");
              create.mutate(open ? editorTab() : null);
            }}
          >
            <div className="nb-dialog-fields">
              <label>
                Name
                <input
                  autoFocus
                  required
                  pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,95}"
                  title="Letters, digits, underscores and hyphens"
                  placeholder="book_depth"
                  value={draft.name}
                  onChange={(e) => draft.setName(e.target.value)}
                />
              </label>
              <label>
                Project
                <select
                  aria-label="Project"
                  value={target}
                  onChange={(e) => {
                    draft.reset();
                    setTarget(e.target.value);
                  }}
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {projectTitle(p, projects)}
                    </option>
                  ))}
                  {!pad && <option value={SCRATCH}>Scratchpad</option>}
                </select>
              </label>
              <label>
                Editor
                <select
                  aria-label="Editor"
                  value={editor}
                  onChange={(e) => {
                    draft.reset();
                    setEditor(e.target.value as Editor);
                  }}
                >
                  <option value="marimo">marimo (.py)</option>
                  <option value="jupyter">JupyterLab (.ipynb)</option>
                </select>
              </label>
              {!scratch && (
                <label>
                  Template
                  <select
                    aria-label="Template"
                    value={draft.template?.reference ?? ""}
                    onChange={(e) => {
                      draft.setReference(e.target.value);
                      draft.change({});
                    }}
                  >
                    {!draft.template && <option>Loading templates…</option>}
                    {draft.list.map((t) => (
                      <option key={t.reference} value={t.reference}>
                        {templateDisplayName(t.reference, editor)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <EnvironmentSelect
                inherit
                value={environment}
                onChange={setEnvironment}
              />
              <TemplateParameters
                template={draft.template}
                params={draft.params}
                change={draft.change}
              />
            </div>
            {scratch && (
              <p className="muted">
                A scratch notebook starts blank and can be moved to a project
                later.
              </p>
            )}
            <CoverEditor
              name={draft.name}
              title={notebookTitle(draft.name)}
              value={cover}
              onChange={setCover}
              project={project?.cover_style}
              folded
            />
            {project?.notebooks.includes(
              "notebooks/" +
                draft.name +
                (editor === "marimo" ? ".py" : ".ipynb"),
            ) && (
              <p role="alert">
                That file already exists in this project. Choose another name.
              </p>
            )}
            {(create.error || draft.templates.error || lab.error) && (
              <p role="alert">
                {(create.error ?? draft.templates.error ?? lab.error)?.message}
              </p>
            )}
            <div className="row nb-dialog-actions">
              <button type="button" onClick={close}>
                Cancel
              </button>
              <button disabled={!ready}>Create notebook</button>
              <button className="primary" data-open disabled={!ready}>
                Create &amp; open in {label[editor]}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
