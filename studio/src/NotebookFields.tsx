import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { type Template, type Editor } from "./notebooks";
const TEMPLATE_LABELS: Record<string, string> = {
  blank: "Blank notebook",
  exploration: "Explore dataset",
  optimize: "Optimize and track",
  "dataset-inspection": "Dataset inspection",
  pipeline: "Historical data pipeline",
  "cross-exchange": "Cross-exchange research",
  trades: "Trade analysis",
  depth: "Order book inspection",
  quality: "Data quality and integrity",
  distribution: "Event distribution",
  "multi-instrument": "Multi-instrument research",
  parameterized: "Parameterized experiment",
  studies: "Study comparison",
};

export function templateDisplayName(reference: string, editor: Editor): string {
  const parts = reference.split(":");
  const name = parts.length > 1 ? parts.slice(1).join(":") : reference;
  if (
    parts[0] === "builtin" &&
    editor === "jupyter" &&
    name === "exploration"
  ) {
    return "Explore dataset (Jupyter)";
  }
  return TEMPLATE_LABELS[name] ?? name;
}

function findTemplate(list: Template[], initial: string): Template | undefined {
  if (!initial) return undefined;
  return (
    list.find((t) => t.reference === initial) ??
    list.find((t) => t.reference === `builtin:${initial}`) ??
    list.find((t) => t.reference.endsWith(`:${initial}`))
  );
}

export function useDraft(
  project: string,
  editor: Editor,
  blank = false,
  initial = "",
) {
  const [reference, setReference] = useState(initial);
  const [name, setName] = useState("");
  const [params, change] = useState<Record<string, string>>({});
  const templates = useQuery({
    queryKey: ["templates", project, editor],
    enabled: !!project,
    queryFn: ({ signal }) =>
      api<Template[]>(
        project === "new"
          ? "/templates?editor=" + editor
          : "/projects/" + project + "/templates?editor=" + editor,
        signal,
      ),
  });
  const list = templates.data ?? [];
  const template = reference
    ? (findTemplate(list, reference) ?? list[0])
    : (findTemplate(list, blank ? "blank" : "exploration") ?? list[0]);

  function reset() {
    setReference("");
    change({});
  }
  return {
    template,
    templates,
    list,
    name,
    setName,
    params,
    change,
    setReference,
    reset,
  };
}
export function NotebookFields({
  draft,
  editor,
  choose,
  showEditor = true,
}: {
  draft: ReturnType<typeof useDraft>;
  editor: Editor;
  choose: (value: Editor) => void;
  showEditor?: boolean;
}) {
  const { template, list, name, setName, params, change, setReference } = draft;
  const project = draft.templates.isEnabled;
  return (
    <>
      {showEditor && (
        <label>
          Notebook environment
          <select
            value={editor}
            onChange={(e) => {
              draft.reset();
              choose(e.target.value as Editor);
            }}
          >
            <option value="marimo">marimo · recommended (.py)</option>
            <option value="jupyter">JupyterLab (.ipynb)</option>
          </select>
        </label>
      )}
      <label>
        Template
        <select
          disabled={!project}
          value={template?.reference ?? ""}
          onChange={(e) => {
            setReference(e.target.value);
            change({});
          }}
        >
          {!template && (
            <option>
              {!project
                ? "Choose a project first"
                : draft.templates.isLoading
                  ? "Loading templates…"
                  : list.length
                    ? "Choose an available template"
                    : "No available templates"}
            </option>
          )}
          {list.map((t) => (
            <option key={t.reference} value={t.reference}>
              {templateDisplayName(t.reference, editor)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Notebook name
        <input
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
          pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,95}"
          placeholder="liquidity"
        />
      </label>
      <TemplateParameters template={template} params={params} change={change} />
    </>
  );
}
export function TemplateParameters({
  template,
  params,
  change,
}: {
  template: Template | undefined;
  params: Record<string, string>;
  change: (value: Record<string, string>) => void;
}) {
  return (
    <>
      {Object.entries(template?.parameters ?? {}).map(([key, p]) => {
        const props = {
          value: params[key] ?? "",
          required: p.required && p.default == null,
          onChange: (
            e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>,
          ) => change({ ...params, [key]: e.target.value }),
        };
        return (
          <label key={key}>
            {key} · {p.type}
            {p.type === "boolean" || p.allowed?.length ? (
              <select {...props}>
                <option value="">{String(p.default ?? "Select")}</option>
                {(p.type === "boolean"
                  ? ["true", "false"]
                  : (p.allowed ?? [])
                ).map((v) => (
                  <option key={String(v)}>{String(v)}</option>
                ))}
              </select>
            ) : (
              <input
                {...props}
                type={["integer", "float"].includes(p.type) ? "number" : "text"}
                step={p.type === "integer" ? 1 : "any"}
                min={p.minimum ?? undefined}
                max={p.maximum ?? undefined}
                placeholder={String(p.default ?? "")}
              />
            )}
            {p.description && <small>{p.description}</small>}
          </label>
        );
      })}

      {template?.dependencies.length ? (
        <p className="muted text-sm">
          Requires {template.dependencies.join(", ")}
        </p>
      ) : null}
    </>
  );
}
