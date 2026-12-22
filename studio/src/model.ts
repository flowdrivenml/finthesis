import type { components } from "./schema";
import type { MarketMember } from "./marketIdentity";
type Schema = components["schemas"];
export const stages = [
  "Raw",
  "Normalized",
  "Merged",
  "Converted",
] as const satisfies readonly Schema["Stage"][];
export type Row = Schema["Row"] & {
  instrument_count?: number | null;
  instruments?: MarketMember[];
};
export type Page = Omit<Schema["Page"], "rows"> & { rows: Row[] };
export type Stream = Schema["Stream"] & {
  event_count?: string | null;
};
export type Selection = Required<
  Pick<Schema["Selection"], "key" | "stream" | "start" | "end" | "time_field">
>;
export type Bounds = Omit<Selection, "key" | "stream">;
export type Preview = Schema["Preview"];
export type Detail = Omit<Required<Schema["Detail"]>, "row" | "streams"> & {
  row: Row;
  streams: Stream[];
  instruments: MarketMember[];
};

// FastAPI may omit empty lists and nullable fields with defaults.
export function describe(
  raw: Schema["Detail"] & { instruments?: MarketMember[] },
): Detail {
  return {
    ...raw,
    row: raw.row as Row,
    streams: (raw.streams ?? []) as Stream[],
    instruments: raw.instruments ?? [],
    partitions: raw.partitions ?? [],
    lineage: raw.lineage ?? [],
    requested_start_ns: raw.requested_start_ns ?? null,
    requested_end_ns: raw.requested_end_ns ?? null,
    reason: raw.reason ?? null,
  };
}
