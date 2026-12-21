import type { components } from "./schema";
type Schema = components["schemas"];
export const stages = [
  "Raw",
  "Normalized",
  "Merged",
  "Converted",
] as const satisfies readonly Schema["Stage"][];
export type Row = Schema["Row"];
export type Page = Schema["Page"];
export type Stream = Schema["Stream"];
export type Selection = Required<
  Pick<Schema["Selection"], "key" | "stream" | "start" | "end" | "time_field">
>;
export type Bounds = Omit<Selection, "key" | "stream">;
export type Preview = Schema["Preview"];
export type Detail = Required<Schema["Detail"]>;

// FastAPI may omit empty lists and nullable fields with defaults.
export function describe(raw: Schema["Detail"]): Detail {
  return {
    ...raw,
    streams: raw.streams ?? [],
    partitions: raw.partitions ?? [],
    lineage: raw.lineage ?? [],
    requested_start_ns: raw.requested_start_ns ?? null,
    requested_end_ns: raw.requested_end_ns ?? null,
    reason: raw.reason ?? null,
  };
}
