import {
  ChartColumn,
  Compass,
  Database,
  Shapes,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  CandlestickChart,
} from "lucide-react";
import type { components } from "../schema";
import { label } from "../notebooks";

type Schema = components["schemas"];
export type Item = Schema["GalleryItem"];
export type Draft = Schema["GalleryDraft"];
export type Review = Schema["GalleryReview"];
export type Preview = Schema["NotebookPreview"];
export type Compatibility = Schema["Compatibility"];
export type Preferences = Schema["TemplatePreferences"];

export const categories = {
  "getting-started": ["Getting started", Compass],
  exploration: ["Data exploration", Database],
  integrity: ["Data integrity", ShieldCheck],
  microstructure: ["Market microstructure", CandlestickChart],
  statistics: ["Statistics", ChartColumn],
  optimization: ["Optimization", SlidersHorizontal],
  "machine-learning": ["Machine learning", Sparkles],
  custom: ["Custom research", Shapes],
} as const;
export type Category = keyof typeof categories;
export const category = (item: Item) =>
  categories[item.category as Category] ?? categories.custom;

export const origins: Record<string, string> = {
  builtin: "Built-in",
  workspace: "Personal",
  project: "Project",
};

export const identity = (item: Item) => item.editor + ":" + item.reference;

export const searchable = (item: Item) =>
  [
    item.title,
    item.name,
    item.description,
    item.tags,
    category(item)[0],
    label[item.editor],
    ...item.packages,
  ]
    .join(" ")
    .toLowerCase();

/** The request fields every per-template endpoint expects. */
export function selection(item: Item, project: string) {
  return {
    name: item.name,
    editor: item.editor,
    project: project || null,
    reference: item.reference,
    fingerprint: item.fingerprint,
    scope:
      item.scope === "project" ? ("project" as const) : ("workspace" as const),
    description: "",
    tags: "",
    preferred_environment: "",
    category: "",
    edit: false,
  };
}
