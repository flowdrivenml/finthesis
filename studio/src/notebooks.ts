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
