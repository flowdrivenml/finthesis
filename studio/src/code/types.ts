import type { components } from "../schema";

export type Schema = components["schemas"];
export type Program = Schema["ProgramInfo"];
export type Run = Schema["ProgramRun"];
export type Language = Schema["NewProgram"]["language"];

export const languageName: Record<string, string> = {
  python: "Python script",
  rust: "Rust",
  sql: "SQL",
  other: "Your own command",
};

export const outcomeName: Record<Run["outcome"], string> = {
  running: "Running",
  finished: "Finished",
  failed: "Failed",
  build_failed: "Didn’t build",
  stopped: "Stopped",
  no_result: "No result",
  interrupted: "Interrupted",
};

export const amount = (bytes: number) =>
  bytes >= 1e9
    ? (bytes / 1e9).toFixed(1) + " GB"
    : bytes >= 1e6
      ? (bytes / 1e6).toFixed(1) + " MB"
      : Math.max(1, Math.round(bytes / 1e3)) + " KB";

export const took = (seconds: number) =>
  seconds < 0.01
    ? "under 0.01 s"
    : seconds >= 100
      ? Math.round(seconds) + " s"
      : seconds.toFixed(seconds >= 10 ? 1 : 2) + " s";

export const when = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
