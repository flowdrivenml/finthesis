export const stages = ["Raw", "Normalized", "Merged", "Converted"] as const;
export type Stage = (typeof stages)[number];
export type Row = {
  key: string;
  stage: Stage;
  state: string;
  synthetic: boolean;
} & Record<
  | "exchange"
  | "symbol"
  | "market_category"
  | "instrument_type"
  | "data_type"
  | "publication"
  | "engine_publication"
  | "output_ref"
  | "target_quote"
  | "file_count"
  | "recorded_bytes"
  | "start"
  | "finish",
  string | null
>;
export type Stream = {
  key: string;
  stream_id: string;
  kind: string;
  exchange: string;
  files: string[];
} & Record<
  | "start"
  | "finish"
  | "market_category"
  | "instrument_type"
  | "symbol"
  | "instrument_id"
  | "fingerprint",
  string | null
>;
export type Detail = {
  row: Row;
  streams: Stream[];
  lineage: { label: string; value: string }[];
  partitions: { label: string; value: string }[];
  requested_start_ns: string | null;
  requested_end_ns: string | null;
  reason: string | null;
};
export type Bounds = {
  start: string | null;
  end: string | null;
  time_field: string;
};
export type Selection = Bounds & { key: string; stream: string };
export type Preview = {
  schema: { name: string; type: string; meaning: string | null }[];
  rows: Record<string, string | null>[];
  limited: boolean;
  input_limit: number;
  unit: string;
};
