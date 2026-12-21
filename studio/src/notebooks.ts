import type { components } from "./schema";
export type Editor = components["schemas"]["Editor"];
export const label = { marimo: "marimo", jupyter: "JupyterLab" };
export function editorFor(path: string): Editor {
  return path.endsWith(".py") ? "marimo" : "jupyter";
}
export type Template = components["schemas"]["Template"];
export function parameters(template: Template, values: Record<string, string>) {
  const result: Record<string, number | string | boolean> = {};
  for (const [key, value] of Object.entries(values)) {
    if (!value) continue;
    const kind = template.parameters[key].type;
    if (kind === "integer" || kind === "float") {
      const parsed = Number(value);
      if (
        !Number.isFinite(parsed) ||
        (kind === "integer" && !Number.isSafeInteger(parsed))
      )
        throw new Error("Check numeric parameter " + key);
      result[key] = parsed;
    } else result[key] = kind === "boolean" ? value === "true" : value;
  }
  return result;
}

import type { Workspace } from "./api";
export function notebookList(projects: Workspace["projects"]) {
  return projects
    .flatMap((p) =>
      p.notebooks.map((file) => {
        const name = file.slice("notebooks/".length);
        return {
          project: p,
          file,
          name,
          editor: editorFor(file),
          modified: p.modified[name],
          environment: p.overrides[name] ?? p.environment,
        };
      }),
    )
    .sort((a, b) => b.modified - a.modified);
}

export function editorTab() {
  const tab = window.open("about:blank", "_blank");
  if (tab) {
    tab.opener = null;
    tab.document.title = "FinThesis Research";
    tab.document.body.style.cssText =
      "background:#181714;color:#ffce70;font:18px system-ui;padding:3rem";
    tab.document.body.textContent = "Opening FinThesis Research…";
  }
  return tab;
}
