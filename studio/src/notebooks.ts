export type Editor = "marimo" | "jupyter";
export const label = { marimo: "marimo", jupyter: "JupyterLab" };
export function editorFor(path: string): Editor {
  return path.endsWith(".py") ? "marimo" : "jupyter";
}
export type Parameter = {
  type: string;
  required: boolean;
  default: string | number | boolean | null;
  allowed: string[];
  description: string;
  minimum: number | null;
  maximum: number | null;
};
export type Template = {
  reference: string;
  parameters: Record<string, Parameter>;
  dependencies: string[];
};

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
