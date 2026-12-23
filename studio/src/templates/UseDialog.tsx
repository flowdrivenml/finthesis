import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { post, type Project, type Workspace } from "../api";
import { EnvironmentSelect } from "../Environments";
import { editorTab, label, parameters } from "../notebooks";
import type { components } from "../schema";
import { compatibilitySummary, useCompatibility } from "./DependencyPanel";
import { identity, type Item } from "./model";

export function UseDialog({
  item,
  project,
  projects,
  environment,
  navigate,
  select,
  close,
  used,
}: {
  item: Item;
  project: string;
  projects: Project[];
  environment: string;
  navigate: Workspace["navigate"];
  select: Workspace["select"];
  close: () => void;
  used: (id: string) => void;
}) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [target, setTarget] = useState(project || projects[0]?.id || "");
  const [chosen, choose] = useState(environment);
  const [values, setValues] = useState<Record<string, string>>({});
  const [created, setCreated] = useState("");
  const destination = projects.find((p) => p.id === target);
  const effective = chosen || destination?.environment || "standard";
  const check = useCompatibility(item, target, effective);
  const extension = item.editor === "marimo" ? ".py" : ".ipynb";
  const exists = destination?.notebooks.includes(
    "notebooks/" + name + extension,
  );
  const create = useMutation({
    mutationFn: async (tab: Window | null) => {
      try {
        const result = await post<{ notebook: string }>(
          "/projects/" + target + "/notebooks",
          {
            name,
            template: item.reference,
            editor: item.editor,
            python_environment: chosen,
            parameters: parameters({ ...item, dependencies: [] }, values),
          },
        );
        setCreated(result.notebook);
        used(identity(item));
        await client.invalidateQueries({ queryKey: ["projects"] });
        const opened = await post<components["schemas"]["Status"]>(
          "/projects/" +
            target +
            (item.editor === "marimo" ? "/marimo/" : "/lab/") +
            "open",
          { notebook: result.notebook },
        );
        if (!opened.url)
          throw new Error(opened.message || "The editor did not start.");
        if (tab && !tab.closed) tab.location.replace(opened.url);
        select(target);
        navigate(
          "/notebooks/" +
            target +
            "?file=" +
            encodeURIComponent(result.notebook),
        );
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
  });
  const query =
    "editor=" +
    item.editor +
    "&template=" +
    encodeURIComponent(item.reference) +
    "&environment=" +
    encodeURIComponent(chosen);
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="tpl-use">
          <div className="between">
            <Dialog.Title>Use template</Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" className="icon" aria-label="Close">
                <X />
              </button>
            </Dialog.Close>
          </div>
          <Dialog.Description>
            Creates an independent {label[item.editor]} notebook from “
            {item.title}”. The template is not changed.
          </Dialog.Description>
          {!projects.length ? (
            <>
              <p>A notebook lives in a research project. Create one first.</p>
              <button
                type="button"
                className="primary"
                onClick={() => navigate("/projects?new=notebook&" + query)}
              >
                Create a project
              </button>
            </>
          ) : (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                create.mutate(editorTab());
              }}
            >
              <label>
                Notebook name
                <input
                  required
                  autoFocus
                  pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,95}"
                  title="Letters, digits, underscores and hyphens"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              {exists && (
                <p role="alert">
                  {name}
                  {extension} already exists in this project. Choose another
                  name.
                </p>
              )}
              <label>
                Research project
                <select
                  value={target}
                  onChange={(e) => setTarget(e.target.value)}
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <EnvironmentSelect inherit value={chosen} onChange={choose} />
              <p className="muted" role="status">
                {check.data
                  ? `${check.data.name}: ${compatibilitySummary(check.data)}.`
                  : check.error
                    ? check.error.message
                    : "Checking packages…"}
              </p>
              {Object.entries(item.parameters).map(([key, spec]) => (
                <label key={key}>
                  {spec.description || key}
                  <input
                    value={values[key] ?? ""}
                    placeholder={String(spec.default ?? "")}
                    required={spec.required}
                    onChange={(e) =>
                      setValues({ ...values, [key]: e.target.value })
                    }
                  />
                </label>
              ))}
              <p className="muted">
                To start from a registered dataset, open{" "}
                <button
                  type="button"
                  className="tpl-link"
                  onClick={() => navigate("/datasets")}
                >
                  Datasets
                </button>{" "}
                and choose Use in Research.
              </p>
              {create.error && (
                <p role="alert">
                  {create.error.message}
                  {created &&
                    ` The notebook was saved as ${created}. Open it from Notebooks.`}
                </p>
              )}
              <button
                className="primary"
                disabled={
                  !name || !target || exists || create.isPending || !!created
                }
              >
                {create.isPending ? "Creating…" : "Create notebook"}
              </button>
            </form>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
