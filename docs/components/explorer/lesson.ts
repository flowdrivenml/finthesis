export type Accent =
  "inputs" | "normalized" | "merged" | "converted" | "research" | "error";
export type Step = [value: string, label: string, accent?: Accent];
export interface Trial {
  question?: string;
  intro?: string;
  label: string;
  steps: Step[];
  tone: "success" | "info" | "warning" | "error";
  title: string;
  explanation: string;
}
export interface Lesson {
  question: string;
  intro: string;
  trials: Trial[];
  checks: [title: string, description: string, path: string, link: string][];
  initial?: number;
}
