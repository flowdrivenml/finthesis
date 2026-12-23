import { useEffect, useRef, useState } from "react";
import {
  InstrumentSelect,
  instrumentLabel,
  type Instrument,
} from "./InstrumentSelect";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  CopyPlus,
  FilePlus2,
  Play,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import { ErrorNotice, Status, type Operation } from "./OperationControls";
import { InlineOperationMonitor } from "./OperationMonitor";

type SchemaColumn = { name: string; type: string; nullable: boolean };
type SchemaField = {
  name: string;
  type: string;
  column_type?: string;
  nullable: boolean;
  unit?: string | null;
  description?: string | null;
  values?: string[] | null;
  minimum?: string | null;
  maximum?: string | null;
  positive?: boolean;
  non_negative?: boolean;
};
type SchemaSummary = {
  id: string;
  version: number;
  reference: string;
  description?: string | null;
  fingerprint: string;
  fields: SchemaField[];
  columns: SchemaColumn[];
};
type SchemaEntry = {
  id: string;
  version: number;
  reference: string;
  description?: string | null;
  fingerprint?: string;
  builtin: boolean;
  editable: boolean;
  location?: string;
  definition?: string;
  schema?: SchemaSummary;
};
type Inventory = { builtin: SchemaEntry[]; custom: SchemaEntry[] };
type Validation = {
  valid: boolean;
  schema: SchemaSummary | null;
  issues: { code: string; field?: string | null; message: string }[];
};
type Profile = {
  id: string;
  schema_id: string;
  schema_version: number;
  exchange: string;
  instrument_type: string;
  market_category: string;
  format_code: string;
  location: string;
  definition: Record<string, unknown>;
};
type Recording = {
  id: number;
  exchange: string;
  instrument_id: number;
  symbol: string | null;
  market_category: string | null;
  instrument_type: string | null;
  relative_path: string;
  sha256: string;
  size_bytes: number;
  format: string;
  container: string;
  header: boolean | null;
  delimiter: string | null;
  columns: string[];
};
type Publication = {
  dataset_id: number;
  canonical_schema: { id: string; version: number; fingerprint: string };
  profile: { id: string; fingerprint: string };
  operation: string;
  instrument_id: number | null;
  rows: number;
  files_written: number;
  integrity_status: string;
  storage_root: string;
  start_timestamp_ns: number | null;
  end_timestamp_ns: number | null;
  files: { relative_path: string; rows: number; path: string }[];
};
type Receipt = {
  dataset_root: string;
  events_written: number;
  files_written: number;
  integrity_status: string;
  registration: { dataset_id: number; publication: string };
};
type OperationResult = {
  state: string;
  result: {
    prepared?: Record<string, unknown>;
    receipt?: Receipt;
  } | null;
};
type FieldRow = {
  name: string;
  type: string;
  nullable: boolean;
  precision: string;
  scale: string;
  unit: string;
  minimum: string;
  maximum: string;
  values: string;
  positive: boolean;
  non_negative: boolean;
};

const FIELD_TYPES = [
  "decimal",
  "int64",
  "int32",
  "uint64",
  "float64",
  "bool",
  "string",
  "enum",
  "timestamp_ns",
  "binary",
];

function emptyRow(): FieldRow {
  return {
    name: "",
    type: "decimal",
    nullable: true,
    precision: "38",
    scale: "18",
    unit: "",
    minimum: "",
    maximum: "",
    values: "",
    positive: false,
    non_negative: false,
  };
}

function quote(value: string): string {
  return JSON.stringify(value);
}

// Compose a TOML document from structured rows. This is text composition only:
// every rule is validated by the Rust Engine through the backend.
function composeSchema(
  id: string,
  version: number,
  description: string,
  rows: FieldRow[],
): string {
  const lines = ["schema_version = 1", "", "[schema]", `id = ${quote(id)}`];
  lines.push(`version = ${version}`);
  if (description.trim()) lines.push(`description = ${quote(description)}`);
  for (const row of rows) {
    if (!row.name.trim()) continue;
    lines.push(
      "",
      "[[fields]]",
      `name = ${quote(row.name)}`,
      `type = ${quote(row.type)}`,
    );
    if (row.type === "decimal") {
      lines.push(`precision = ${Number(row.precision) || 38}`);
      lines.push(`scale = ${Number(row.scale) || 0}`);
    }
    lines.push(`nullable = ${row.nullable}`);
    if (row.unit.trim()) lines.push(`unit = ${quote(row.unit)}`);
    if (row.minimum.trim()) lines.push(`minimum = ${quote(row.minimum)}`);
    if (row.maximum.trim()) lines.push(`maximum = ${quote(row.maximum)}`);
    if (row.positive) lines.push("positive = true");
    if (row.non_negative) lines.push("non_negative = true");
    if (row.type === "enum" || row.values.trim()) {
      const values = row.values
        .split(",")
        .map((value) => value.trim())
        .filter(Boolean);
      lines.push(`values = [${values.map(quote).join(", ")}]`);
    }
  }
  return lines.join("\n") + "\n";
}

function rowsFromSummary(summary: SchemaSummary): FieldRow[] {
  return summary.fields.map((field) => {
    const [type, shape] = field.type.includes("(")
      ? [
          field.type.slice(0, field.type.indexOf("(")),
          field.type.slice(field.type.indexOf("(") + 1, -1),
        ]
      : [field.type, ""];
    const [precision = "38", scale = "18"] = shape.split(",");
    return {
      name: field.name,
      type: type.startsWith("decimal") ? "decimal" : type,
      nullable: field.nullable,
      precision: precision.trim(),
      scale: scale.trim(),
      unit: field.unit ?? "",
      minimum: field.minimum ?? "",
      maximum: field.maximum ?? "",
      values: (field.values ?? []).join(", "),
      positive: Boolean(field.positive),
      non_negative: Boolean(field.non_negative),
    };
  });
}

function profileTemplate(
  schema: SchemaSummary,
  exchange: string,
  instrument: string,
  market: string,
  format: string,
  container: string,
): string {
  const id = `${exchange}.${instrument}.${market}.${schema.id}`;
  const mapping = schema.fields
    .map((field) => `${field.name} = ${quote(field.name)}`)
    .join("\n");
  const header = format === "csv" ? "\nheader = true" : "";
  return [
    "schema_version = 2",
    'kind = "canonical_profile"',
    `id = ${quote(id)}`,
    `format_code = ${quote(`${exchange}-${schema.id}-v1`)}`,
    `exchange = ${quote(exchange)}`,
    `instrument_type = ${quote(instrument)}`,
    `market_category = ${quote(market)}`,
    "",
    "[source]",
    `container = ${quote(container)}`,
    `format = ${quote(format)}${header}`,
    'ordering = "chronological"',
    "",
    "[normalization]",
    'target = "custom"',
    `canonical_schema = ${quote(`${schema.id}@${schema.version}`)}`,
    'timestamp_encoding = "milliseconds"',
    'null_values = ["", "NULL"]',
    "trim = true",
    "",
    "[normalization.mapping]",
    'event_timestamp_ns = "timestamp"',
    mapping,
    "",
  ].join("\n");
}

function SchemaFields({
  schema,
  readOnly,
}: {
  schema: SchemaSummary;
  readOnly: boolean;
}) {
  return (
    <div className="stack">
      <p className="mono muted">
        {schema.reference} · fingerprint {schema.fingerprint}
      </p>
      {schema.description && <p>{schema.description}</p>}
      <table>
        <thead>
          <tr>
            <th>Field</th>
            <th>Type</th>
            <th>Nullable</th>
            <th>Unit</th>
            <th>Constraints</th>
          </tr>
        </thead>
        <tbody>
          {schema.fields.map((field) => (
            <tr key={field.name}>
              <td className="mono">{field.name}</td>
              <td className="mono">{field.type}</td>
              <td>{field.nullable ? "yes" : "no"}</td>
              <td>{field.unit ?? ""}</td>
              <td className="mono">
                {[
                  field.minimum !== null && field.minimum !== undefined
                    ? `min ${field.minimum}`
                    : "",
                  field.maximum !== null && field.maximum !== undefined
                    ? `max ${field.maximum}`
                    : "",
                  field.positive ? "> 0" : "",
                  field.non_negative ? ">= 0" : "",
                  field.values?.length
                    ? `values ${field.values.join(", ")}`
                    : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <details>
        <summary>Physical Arrow columns ({schema.columns.length})</summary>
        <table>
          <thead>
            <tr>
              <th>Column</th>
              <th>Arrow type</th>
              <th>Nullable</th>
            </tr>
          </thead>
          <tbody>
            {schema.columns.map((column) => (
              <tr key={column.name}>
                <td className="mono">{column.name}</td>
                <td className="mono">{column.type}</td>
                <td>{column.nullable ? "yes" : "no"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {readOnly && (
        <p className="muted">
          Built-in schemas are compiled into the Rust Engine and are read-only.
          Duplicate this definition to create a user-defined schema.
        </p>
      )}
    </div>
  );
}

function SchemaEditor({
  entry,
  context,
  onRegistered,
}: {
  entry: SchemaEntry | null;
  context: Workspace["context"];
  onRegistered: () => void;
}) {
  const [text, setText] = useState(entry?.definition ?? "");
  const [structured, showStructured] = useState(false);
  const [id, setId] = useState(entry?.id ?? "");
  const [version, setVersion] = useState(String(entry?.version ?? 1));
  const [description, setDescription] = useState(entry?.description ?? "");
  const [rows, setRows] = useState<FieldRow[]>([emptyRow()]);
  useEffect(() => {
    setText(entry?.definition ?? "");
    setId(entry?.id ?? "");
    setVersion(String(entry?.version ?? 1));
    setDescription(entry?.description ?? "");
  }, [entry]);
  const validate = useMutation({
    mutationFn: (submitted: string) =>
      post<Validation>("/schemas/validate", { text: submitted }),
  });
  // Evidence counts only for the exact text it validated.
  const diagnostics =
    validate.variables === text ? (validate.data ?? null) : null;
  const register = useMutation({
    mutationFn: () =>
      post<{ reference: string; publication: string; fingerprint: string }>(
        "/schemas/register",
        { registry: context.registry, text },
      ),
    onSuccess: () => onRegistered(),
  });
  function compose() {
    setText(composeSchema(id, Number(version) || 1, description, rows));
  }
  if (!entry) {
    return (
      <div className="stack">
        <h3>Create a canonical schema</h3>
        <div className="row">
          <label>
            Identifier
            <input
              aria-label="Schema identifier"
              placeholder="funding_rate"
              value={id}
              onChange={(event) => setId(event.target.value)}
            />
          </label>
          <label>
            Version
            <input
              aria-label="Schema version"
              type="number"
              min={1}
              value={version}
              onChange={(event) => setVersion(event.target.value)}
            />
          </label>
          <label>
            Description
            <input
              aria-label="Schema description"
              placeholder="What the observation represents"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
        </div>
        <button onClick={() => showStructured(!structured)}>
          {structured ? "Edit TOML directly" : "Edit fields visually"}
        </button>
        {structured ? (
          <div className="stack">
            {rows.map((row, index) => (
              <div className="row" key={index}>
                <input
                  aria-label="Field name"
                  placeholder="value"
                  value={row.name}
                  onChange={(event) => {
                    const next = [...rows];
                    next[index] = { ...row, name: event.target.value };
                    setRows(next);
                  }}
                />
                <select
                  aria-label="Field type"
                  value={row.type}
                  onChange={(event) => {
                    const next = [...rows];
                    next[index] = { ...row, type: event.target.value };
                    setRows(next);
                  }}
                >
                  {FIELD_TYPES.map((type) => (
                    <option key={type}>{type}</option>
                  ))}
                </select>
                {row.type === "decimal" && (
                  <>
                    <input
                      aria-label="Decimal precision"
                      type="number"
                      min={1}
                      max={76}
                      value={row.precision}
                      onChange={(event) => {
                        const next = [...rows];
                        next[index] = { ...row, precision: event.target.value };
                        setRows(next);
                      }}
                    />
                    <input
                      aria-label="Decimal scale"
                      type="number"
                      min={0}
                      max={76}
                      value={row.scale}
                      onChange={(event) => {
                        const next = [...rows];
                        next[index] = { ...row, scale: event.target.value };
                        setRows(next);
                      }}
                    />
                  </>
                )}
                <label>
                  <input
                    type="checkbox"
                    checked={row.nullable}
                    onChange={(event) => {
                      const next = [...rows];
                      next[index] = { ...row, nullable: event.target.checked };
                      setRows(next);
                    }}
                  />
                  Nullable
                </label>
                <input
                  aria-label="Unit"
                  placeholder="unit"
                  value={row.unit}
                  onChange={(event) => {
                    const next = [...rows];
                    next[index] = { ...row, unit: event.target.value };
                    setRows(next);
                  }}
                />
                <button
                  aria-label="Remove field"
                  onClick={() => setRows(rows.filter((_, i) => i !== index))}
                >
                  ×
                </button>
              </div>
            ))}
            <div className="row">
              <button onClick={() => setRows([...rows, emptyRow()])}>
                Add field
              </button>
              <button onClick={compose}>Apply fields to TOML</button>
            </div>
          </div>
        ) : (
          <textarea
            className="mono"
            aria-label="Schema TOML"
            spellCheck={false}
            rows={18}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
            }}
          />
        )}
        <div className="row">
          <button
            disabled={validate.isPending || !text}
            onClick={() => validate.mutate(text)}
          >
            <ShieldCheck />
            Validate in Rust
          </button>
          <button
            className="primary"
            disabled={
              !diagnostics?.valid || !context.registry || register.isPending
            }
            onClick={() => register.mutate()}
          >
            <Check />
            Register schema
          </button>
        </div>
        <ErrorNotice error={validate.error || register.error} />
        {diagnostics && (
          <section className="stack">
            {diagnostics.valid && diagnostics.schema ? (
              <div>
                <Status state="verified" /> {diagnostics.schema.reference}
                <p className="mono muted">
                  Fingerprint {diagnostics.schema.fingerprint}
                </p>
              </div>
            ) : (
              <ul>
                {diagnostics.issues.map((issue, index) => (
                  <li key={index} className="op-warning">
                    {issue.field ? `${issue.field}: ` : ""}
                    {issue.message} ({issue.code})
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
        {register.data && (
          <p role="status">
            Schema {register.data.publication}: {register.data.reference} ·{" "}
            {register.data.fingerprint}
          </p>
        )}
      </div>
    );
  }
  const summary = entry.schema;
  const editable = !entry.builtin;
  return (
    <div className="stack">
      <div className="between">
        <div>
          <h3>
            {entry.reference} {entry.builtin ? "(built-in)" : ""}
          </h3>
          <span className="mono muted">
            {entry.builtin
              ? "Compiled into the Engine · read-only"
              : entry.location}
          </span>
        </div>
        {editable && summary && (
          <div className="row">
            <button
              onClick={() => {
                const next = composeSchema(
                  entry.id,
                  entry.version + 1,
                  entry.description ?? "",
                  rowsFromSummary(summary),
                );
                setText(next);
              }}
            >
              <CopyPlus />
              New version
            </button>
            <button
              onClick={() => {
                const next = composeSchema(
                  entry.id + "_copy",
                  entry.version,
                  entry.description ?? "",
                  rowsFromSummary(summary),
                );
                setText(next);
              }}
            >
              Duplicate definition
            </button>
            <button
              onClick={() => {
                void navigator.clipboard?.writeText(entry.definition ?? "");
              }}
            >
              Copy TOML
            </button>
          </div>
        )}
      </div>
      {summary && <SchemaFields schema={summary} readOnly={entry.builtin} />}
      {editable && (
        <>
          <h3>Edit as a new version</h3>
          <p className="muted">
            Installed versions are immutable. Change the version number to save
            a new definition; validation and registration are performed by the
            Rust Engine.
          </p>
          <textarea
            className="mono"
            aria-label="Schema TOML"
            spellCheck={false}
            rows={18}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
            }}
          />
          <div className="row">
            <button
              disabled={validate.isPending || !text}
              onClick={() => validate.mutate(text)}
            >
              <ShieldCheck />
              Validate in Rust
            </button>
            <button
              className="primary"
              disabled={
                !diagnostics?.valid || !context.registry || register.isPending
              }
              onClick={() => register.mutate()}
            >
              <Check />
              Register version
            </button>
          </div>
          <ErrorNotice error={validate.error || register.error} />
          {diagnostics && (
            <section className="stack">
              {diagnostics.valid && diagnostics.schema ? (
                <div>
                  <Status state="verified" /> {diagnostics.schema.reference}
                  <p className="mono muted">
                    Fingerprint {diagnostics.schema.fingerprint}
                  </p>
                </div>
              ) : (
                <ul>
                  {diagnostics.issues.map((issue, index) => (
                    <li key={index} className="op-warning">
                      {issue.field ? `${issue.field}: ` : ""}
                      {issue.message} ({issue.code})
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          {register.data && (
            <p role="status">
              Schema {register.data.publication}: {register.data.reference}
            </p>
          )}
        </>
      )}
    </div>
  );
}

function ProfileSection({
  schemas,
  onRegistered,
}: {
  schemas: SchemaSummary[];
  onRegistered: () => void;
}) {
  const query = useQueryClient();
  const inventory = useQuery({
    queryKey: ["canonical-profiles"],
    queryFn: ({ signal }) =>
      api<{ profiles: Profile[] }>("/canonical/profiles", signal),
  });
  const [selected, choose] = useState("");
  const [text, setText] = useState("");
  const [exchange, setExchange] = useState("bybit");
  const [instrument, setInstrument] = useState("perpetual");
  const [market, setMarket] = useState("linear");
  const [format, setFormat] = useState("csv");
  const [container, setContainer] = useState("plain");
  const profiles = inventory.data?.profiles ?? [];
  const current = profiles.find((profile) => profile.id === selected);
  const validate = useMutation({
    mutationFn: (submitted: string) =>
      post<Record<string, unknown>>("/canonical/profiles/validate", {
        text: submitted,
      }),
  });
  const diagnostics =
    validate.variables === text ? (validate.data ?? null) : null;
  const register = useMutation({
    mutationFn: () =>
      post<{ publication: string; id: string; fingerprint: string }>(
        "/canonical/profiles/register",
        { text },
      ),
    onSuccess: async () => {
      await query.invalidateQueries({ queryKey: ["canonical-profiles"] });
      onRegistered();
    },
  });
  return (
    <section className="panel stack pad">
      <div className="between">
        <div>
          <h2>Normalization profiles</h2>
          <p className="muted">
            Map one provider layout into an installed canonical schema. Each
            profile pins a schema version and its own compiled fingerprint.
          </p>
        </div>
        <button onClick={() => inventory.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <ErrorNotice
        error={inventory.error || validate.error || register.error}
      />
      <div className="row">
        <select
          aria-label="Installed custom profile"
          value={selected}
          onChange={(event) => {
            choose(event.target.value);
            const profile = profiles.find(
              (item) => item.id === event.target.value,
            );
            setText(profile ? JSON.stringify(profile.definition, null, 2) : "");
          }}
        >
          <option value="">Select an installed profile</option>
          {profiles.map((profile) => (
            <option key={profile.id} value={profile.id}>
              {profile.id}
            </option>
          ))}
        </select>
        {current && (
          <span className="mono muted">
            {current.schema_id}@{current.schema_version} · {current.exchange} ·{" "}
            {current.instrument_type}.{current.market_category}
          </span>
        )}
      </div>
      <details>
        <summary>Start a new profile from a schema</summary>
        <div className="row">
          <select
            aria-label="Target canonical schema"
            value=""
            onChange={(event) => {
              const schema = schemas.find(
                (item) => `${item.id}@${item.version}` === event.target.value,
              );
              if (schema)
                setText(
                  profileTemplate(
                    schema,
                    exchange,
                    instrument,
                    market,
                    format,
                    container,
                  ),
                );
            }}
          >
            <option value="">Choose schema…</option>
            {schemas.map((schema) => (
              <option key={schema.reference} value={schema.reference}>
                {schema.reference}
              </option>
            ))}
          </select>
          <input
            aria-label="Exchange code"
            value={exchange}
            onChange={(event) => setExchange(event.target.value)}
          />
          <select
            value={instrument}
            onChange={(event) => setInstrument(event.target.value)}
          >
            {["spot", "perpetual", "future", "option", "equity"].map(
              (value) => (
                <option key={value}>{value}</option>
              ),
            )}
          </select>
          <select
            value={market}
            onChange={(event) => setMarket(event.target.value)}
          >
            {["spot", "linear", "inverse", "option", "equity"].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
          <select
            value={format}
            onChange={(event) => setFormat(event.target.value)}
          >
            {["csv", "jsonl"].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
          <select
            value={container}
            onChange={(event) => setContainer(event.target.value)}
          >
            {["plain", "gzip", "zip", "tar_gzip"].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </div>
      </details>
      <textarea
        className="mono"
        aria-label="Custom profile TOML"
        spellCheck={false}
        rows={16}
        placeholder="Select a profile or compose one from a schema"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
        }}
      />
      <div className="row">
        <button
          disabled={!text || validate.isPending}
          onClick={() => validate.mutate(text)}
        >
          <ShieldCheck />
          Validate profile
        </button>
        <button
          className="primary"
          disabled={!diagnostics || register.isPending}
          onClick={() => register.mutate()}
        >
          <Check />
          Register profile
        </button>
      </div>
      {diagnostics && (
        <div>
          <Status state="verified" /> Profile fingerprint{" "}
          <span className="mono">{String(diagnostics.fingerprint ?? "")}</span>
        </div>
      )}
      {register.data && (
        <p role="status">
          Profile {register.data.publication}: {register.data.id}
        </p>
      )}
    </section>
  );
}

/** The full identity a recording was registered for, never its ticker alone. */
function recordingInstrument(recording: Recording) {
  return recording.symbol
    ? instrumentLabel({
        id: String(recording.instrument_id),
        symbol: recording.symbol,
        exchange: recording.exchange,
        market_category: recording.market_category ?? "",
        instrument_type: recording.instrument_type ?? "",
      })
    : `Unknown instrument ${recording.instrument_id}`;
}

function RecordingSection({ onRegistered }: { onRegistered: () => void }) {
  const query = useQueryClient();
  const inventory = useQuery({
    queryKey: ["canonical-recordings"],
    queryFn: ({ signal }) =>
      api<{ recordings: Recording[] }>("/canonical/recordings", signal),
  });
  const [path, setPath] = useState("");
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [format, setFormat] = useState("csv");
  const [container, setContainer] = useState("plain");
  const [member, setMember] = useState("");
  const [header, setHeader] = useState(true);
  const [delimiter, setDelimiter] = useState(",");
  const interpretation = {
    path,
    format,
    container,
    member: member || null,
    header: format === "csv" ? header : null,
    delimiter: format === "csv" && delimiter ? delimiter : null,
  };
  const signature = JSON.stringify(interpretation);
  const inspect = useMutation({
    mutationFn: (submitted: string) =>
      post<Record<string, unknown>>(
        "/canonical/recordings/inspect",
        JSON.parse(submitted) as typeof interpretation,
      ),
  });
  const evidence = inspect.variables === signature ? inspect.data : undefined;
  const register = useMutation({
    mutationFn: () =>
      post<{ recording: Recording }>("/canonical/recordings", {
        ...interpretation,
        instrument_id: instrument!.id,
      }),
    onSuccess: async () => {
      await query.invalidateQueries({ queryKey: ["canonical-recordings"] });
      onRegistered();
    },
  });
  return (
    <section className="panel stack pad">
      <div className="between">
        <div>
          <h2>Recordings</h2>
          <p className="muted">
            User-provided CSV or JSONL recordings inside the managed raw
            directory. The Engine produces the digest and structure evidence.
          </p>
        </div>
        <button onClick={() => inventory.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <ErrorNotice error={inventory.error || inspect.error || register.error} />
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Exchange</th>
            <th>Instrument</th>
            <th>Path</th>
            <th>Format</th>
            <th>Columns</th>
          </tr>
        </thead>
        <tbody>
          {(inventory.data?.recordings ?? []).map((recording) => (
            <tr key={recording.id}>
              <td>{recording.id}</td>
              <td>{recording.exchange}</td>
              <td>{recordingInstrument(recording)}</td>
              <td className="mono">{recording.relative_path}</td>
              <td>
                {recording.format}
                {recording.header === false ? " (no header)" : ""}
              </td>
              <td className="mono">{recording.columns.join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row">
        <input
          aria-label="Recording path"
          placeholder="data/raw/recordings/funding.csv"
          value={path}
          onChange={(event) => setPath(event.target.value)}
        />
        <select
          value={format}
          onChange={(event) => setFormat(event.target.value)}
        >
          {["csv", "jsonl"].map((value) => (
            <option key={value}>{value}</option>
          ))}
        </select>
        <select
          value={container}
          onChange={(event) => setContainer(event.target.value)}
        >
          {["plain", "gzip", "zip", "tar_gzip"].map((value) => (
            <option key={value}>{value}</option>
          ))}
        </select>
        {format === "csv" && (
          <>
            <label>
              <input
                type="checkbox"
                checked={header}
                onChange={(event) => setHeader(event.target.checked)}
              />
              Header
            </label>
            <input
              aria-label="Delimiter"
              maxLength={1}
              value={delimiter}
              onChange={(event) => setDelimiter(event.target.value)}
            />
          </>
        )}
        <input
          aria-label="Archive member"
          placeholder="member (zip/tar)"
          value={member}
          onChange={(event) => setMember(event.target.value)}
        />
      </div>
      <InstrumentSelect value={instrument} onChange={setInstrument} />
      <div className="row">
        <button
          disabled={!path || inspect.isPending}
          onClick={() => inspect.mutate(signature)}
        >
          Inspect recording
        </button>
        <button
          className="primary"
          disabled={!path || !instrument || register.isPending}
          onClick={() => register.mutate()}
        >
          Register recording
        </button>
      </div>
      {evidence && (
        <p role="status" className="mono">
          {String(evidence.sha256)} · {String(evidence.size_bytes)} bytes ·{" "}
          {Array.isArray(evidence.columns) ? evidence.columns.join(", ") : ""}
        </p>
      )}
      {register.data && (
        <p role="status">Recording {register.data.recording.id} registered.</p>
      )}
    </section>
  );
}

function PublicationSection({
  refreshKey,
  onChanged,
  registry,
  navigate,
}: {
  refreshKey: number;
  onChanged: () => void;
  registry: string | null;
  navigate: Workspace["navigate"];
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const publications = useQuery({
    queryKey: ["canonical-datasets", refreshKey],
    queryFn: ({ signal }) =>
      api<{ publications: Publication[] }>("/canonical/datasets", signal),
  });
  const [choice, setChoice] = useState<number[]>([]);
  const [operationId, setOperationId] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [resultError, setResultError] = useState<Error | null>(null);
  async function finishMerge(item: Operation) {
    if (!operationId) return;
    if (
      item.state === "failed" ||
      item.state === "interrupted" ||
      item.state === "blocked"
    ) {
      return;
    }
    try {
      const raw = await api<OperationResult>(
        "/canonical/operations/" + encodeURIComponent(operationId),
      );
      if (raw.result?.receipt) setReceipt(raw.result.receipt);
      onChanged();
    } catch (error) {
      setResultError(error instanceof Error ? error : new Error(String(error)));
    }
  }
  const merge = useMutation({
    mutationFn: () =>
      post<{ operation?: { id: string } }>("/canonical/merge", {
        registry,
        dataset_ids: choice,
        execute: true,
        background: true,
      }),
    onSuccess: (result) => {
      setResultError(null);
      setReceipt(null);
      if (result.operation?.id) {
        setChoice([]);
        setOperationId(result.operation.id);
        onChanged();
      }
    },
  });
  async function open(id: number) {
    setSelected(id);
    setDetail(null);
    try {
      setDetail(
        await api<Record<string, unknown>>("/canonical/datasets/" + id),
      );
    } catch (error) {
      setDetail({ error: (error as Error).message });
    }
  }
  const rows = publications.data?.publications ?? [];
  return (
    <section className="panel stack pad">
      <div className="between">
        <div>
          <h2>Custom canonical publications</h2>
          <p className="muted">
            Normalized and merged publications with their Engine evidence,
            integrity outcome and physical files.
          </p>
        </div>
        <button onClick={() => publications.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <ErrorNotice error={publications.error || merge.error || resultError} />
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Schema</th>
            <th>Operation</th>
            <th>Rows</th>
            <th>Integrity</th>
            <th>Storage</th>
            <th>Merge</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((publication) => (
            <tr key={publication.dataset_id}>
              <td>{publication.dataset_id}</td>
              <td className="mono">
                {publication.canonical_schema.id}@
                {publication.canonical_schema.version}
              </td>
              <td>{publication.operation}</td>
              <td>{publication.rows}</td>
              <td>{publication.integrity_status}</td>
              <td className="mono">{publication.storage_root}</td>
              <td>
                <div className="row">
                  <label>
                    <input
                      type="checkbox"
                      checked={choice.includes(publication.dataset_id)}
                      onChange={(event) =>
                        setChoice(
                          event.target.checked
                            ? [...choice, publication.dataset_id]
                            : choice.filter(
                                (id) => id !== publication.dataset_id,
                              ),
                        )
                      }
                    />
                    Include
                  </label>
                  <button onClick={() => void open(publication.dataset_id)}>
                    Inspect
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row">
        <button
          disabled={
            choice.length < 2 || merge.isPending || Boolean(operationId)
          }
          onClick={() => merge.mutate()}
        >
          <Play />
          Merge selected publications
        </button>
        <span className="muted">
          Homogeneous merge requires identical schema fingerprints.
        </span>
      </div>
      {operationId && (
        <InlineOperationMonitor
          id={operationId}
          navigate={navigate}
          onFinished={(item) => void finishMerge(item)}
          onDismiss={() => setOperationId(null)}
        />
      )}
      {receipt && (
        <p role="status">
          Merged {receipt.events_written} rows into dataset{" "}
          {receipt.registration.dataset_id} ({receipt.integrity_status})
        </p>
      )}
      {selected !== null && detail && (
        <section className="stack">
          <h3>Dataset {selected}</h3>
          <pre className="mono" style={{ whiteSpace: "pre-wrap" }}>
            {JSON.stringify(detail, null, 2)}
          </pre>
        </section>
      )}
    </section>
  );
}

export default function CanonicalSchemas({
  context,
  navigate,
}: Pick<Workspace, "context" | "navigate">) {
  const query = useQueryClient();
  const [refreshKey, bump] = useState(0);
  const inventory = useQuery({
    queryKey: ["canonical-schemas", refreshKey],
    queryFn: ({ signal }) => api<Inventory>("/schemas", signal),
  });
  const [selected, setSelected] = useState("");
  const [creating, setCreating] = useState(false);
  const [entryDetail, setDetail] = useState<SchemaEntry | null>(null);
  const entries = [
    ...(inventory.data?.builtin ?? []),
    ...(inventory.data?.custom ?? []),
  ];
  useEffect(() => {
    const match = entries.find((entry) => entry.reference === selected);
    if (!match) {
      setDetail(null);
      return;
    }
    if (match.builtin) {
      setDetail(match);
      return;
    }
    let cancelled = false;
    void api<{ schema: SchemaEntry }>("/schemas/" + match.reference).then(
      (result) => {
        if (!cancelled) setDetail(result.schema);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [selected, inventory.data]);
  const profiles = useQuery({
    queryKey: ["canonical-profiles"],
    queryFn: ({ signal }) =>
      api<{ profiles: Profile[] }>("/canonical/profiles", signal),
  });
  const recordings = useQuery({
    queryKey: ["canonical-recordings"],
    queryFn: ({ signal }) =>
      api<{ recordings: Recording[] }>("/canonical/recordings", signal),
  });
  const [profileId, setProfile] = useState("");
  const [recordingId, setRecording] = useState("");
  const [datasetName, setDatasetName] = useState("");
  const [summary, setSummary] = useState<{
    inputs: string;
    value: Record<string, unknown>;
  } | null>(null);
  const inputs = JSON.stringify([
    context.registry,
    profileId,
    profiles.data?.profiles.find((p) => p.id === profileId)?.definition,
    recordingId,
    datasetName,
  ]);
  const prepared = summary?.inputs === inputs ? summary.value : null;
  const submitted = useRef(inputs);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [operationId, setOperationId] = useState<string | null>(null);
  const [resultError, setResultError] = useState<Error | null>(null);
  async function finishNormalize(item: Operation) {
    if (!operationId) return;
    if (
      item.state === "failed" ||
      item.state === "interrupted" ||
      item.state === "blocked"
    ) {
      return;
    }
    try {
      const raw = await api<OperationResult>(
        "/canonical/operations/" + encodeURIComponent(operationId),
      );
      if (raw.result?.prepared)
        setSummary({ inputs: submitted.current, value: raw.result.prepared });
      if (raw.result?.receipt) setReceipt(raw.result.receipt);
      bump((value) => value + 1);
      void query.invalidateQueries({ queryKey: ["canonical-datasets"] });
    } catch (error) {
      setResultError(error instanceof Error ? error : new Error(String(error)));
    }
  }
  const prepare = useMutation({
    mutationFn: async (requested: string) => ({
      requested,
      ...(await post<{ prepared: Record<string, unknown>; receipt?: Receipt }>(
        "/canonical/normalize",
        {
          registry: context.registry,
          profile_id: profileId,
          recording_id: Number(recordingId),
          dataset_name: datasetName || null,
          execute: false,
        },
      )),
    }),
    onSuccess: (result) => {
      setSummary({ inputs: result.requested, value: result.prepared });
      setReceipt(null);
      setResultError(null);
    },
  });
  const execute = useMutation({
    mutationFn: () =>
      post<{
        prepared?: Record<string, unknown>;
        receipt?: Receipt;
        operation?: { id: string };
      }>("/canonical/normalize", {
        registry: context.registry,
        profile_id: profileId,
        recording_id: Number(recordingId),
        dataset_name: datasetName || null,
        execute: true,
        background: true,
      }),
    onSuccess: (result) => {
      setResultError(null);
      setReceipt(null);
      if (result.operation?.id) {
        setOperationId(result.operation.id);
      } else if (result.receipt) {
        if (result.prepared)
          setSummary({ inputs: submitted.current, value: result.prepared });
        setReceipt(result.receipt);
        bump((value) => value + 1);
        void query.invalidateQueries({ queryKey: ["canonical-datasets"] });
      }
    },
  });
  const schemas = (inventory.data?.custom ?? [])
    .map((entry) => entry.schema)
    .filter((schema): schema is SchemaSummary => Boolean(schema));
  return (
    <div className="stack">
      <div className="between">
        <div>
          <h2>Canonical schemas</h2>
          <p className="muted">
            Define canonical event payloads from configuration, map provider
            recordings into them, and inspect typed Parquet publications. The
            Rust Engine owns validation, normalization and evidence.
          </p>
        </div>
        <button
          onClick={() => {
            bump((value) => value + 1);
            void query.invalidateQueries({ queryKey: ["canonical-datasets"] });
          }}
        >
          <RefreshCw />
          Refresh
        </button>
      </div>
      <ol className="row muted" aria-label="Canonical data steps">
        <li>1. Define a schema</li>
        <li>2. Map a provider format</li>
        <li>3. Register a recording</li>
        <li>4. Prepare and normalize</li>
        <li>5. Inspect the publication</li>
      </ol>
      <ErrorNotice error={inventory.error} />
      <section className="panel stack pad">
        <div className="between">
          <h2>Catalogue</h2>
          <button
            onClick={() => {
              setCreating(true);
              setSelected("");
            }}
          >
            <FilePlus2 />
            New schema
          </button>
        </div>
        <div className="row">
          <select
            aria-label="Canonical schema"
            value={creating ? "" : selected}
            onChange={(event) => {
              setCreating(false);
              setSelected(event.target.value);
            }}
          >
            <option value="">
              {creating ? "New schema…" : "Select a schema"}
            </option>
            {entries.map((entry) => (
              <option key={entry.reference} value={entry.reference}>
                {entry.reference}
                {entry.builtin ? " (built-in)" : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="op-editor op-editor--single panel">
          <section className="op-source stack pad">
            {!creating && selected && entryDetail?.reference !== selected ? (
              <p role="status">Loading {selected}…</p>
            ) : creating || !selected ? (
              <SchemaEditor
                key="new"
                entry={null}
                context={context}
                onRegistered={() => {
                  bump((value) => value + 1);
                  setCreating(false);
                }}
              />
            ) : (
              <SchemaEditor
                key={selected}
                entry={entryDetail}
                context={context}
                onRegistered={() => bump((value) => value + 1)}
              />
            )}
          </section>
        </div>
      </section>
      <ProfileSection
        schemas={schemas}
        onRegistered={() => bump((value) => value + 1)}
      />
      <RecordingSection onRegistered={() => bump((value) => value + 1)} />
      <section className="panel stack pad">
        <h2>Normalize a recording</h2>
        <p className="muted">
          Prepare a pinned job to inspect the mapping and CSV header, then
          execute it through the Engine to publish and register typed Parquet.
        </p>
        {profiles.data?.profiles.length === 0 && (
          <p className="muted">
            No custom profile yet. Map a provider format to a schema above.
          </p>
        )}
        {recordings.data?.recordings.length === 0 && (
          <p className="muted">
            No recording yet. Register one above to choose its instrument.
          </p>
        )}
        <div className="row">
          <select
            aria-label="Normalization profile"
            value={profileId}
            onChange={(event) => setProfile(event.target.value)}
          >
            <option value="">Select a custom profile</option>
            {(profiles.data?.profiles ?? []).map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.id}
              </option>
            ))}
          </select>
          <select
            aria-label="Registered recording"
            value={recordingId}
            onChange={(event) => setRecording(event.target.value)}
          >
            <option value="">Select a recording</option>
            {(recordings.data?.recordings ?? []).map((recording) => (
              <option key={recording.id} value={recording.id}>
                #{recording.id} {recordingInstrument(recording)} ·{" "}
                {recording.relative_path} ({recording.format})
              </option>
            ))}
          </select>
          <input
            aria-label="Dataset name"
            placeholder="Optional dataset name"
            value={datasetName}
            onChange={(event) => setDatasetName(event.target.value)}
          />
        </div>
        <div className="row">
          <button
            disabled={!profileId || !recordingId || prepare.isPending}
            onClick={() => prepare.mutate(inputs)}
          >
            Prepare
          </button>
          <button
            className="primary"
            disabled={
              !profileId ||
              !recordingId ||
              execute.isPending ||
              Boolean(operationId)
            }
            onClick={() => {
              submitted.current = inputs;
              execute.mutate();
            }}
          >
            <Play />
            Normalize and publish
          </button>
        </div>
        <ErrorNotice error={prepare.error || execute.error || resultError} />
        {operationId && (
          <InlineOperationMonitor
            id={operationId}
            navigate={navigate}
            onFinished={(item) => void finishNormalize(item)}
            onDismiss={() => setOperationId(null)}
          />
        )}
        {prepared && (
          <p role="status" className="mono">
            Job {String(prepared.job_id)} · dataset{" "}
            {String(prepared.dataset_id)} · {String(prepared.dataset_root)}
            {Array.isArray(
              (prepared.header_check as { columns?: string[] })?.columns,
            )
              ? " · columns " +
                (
                  (prepared.header_check as { columns?: string[] }).columns ??
                  []
                ).join(", ")
              : ""}
          </p>
        )}
        {receipt && (
          <p role="status">
            Published {receipt.events_written} rows in {receipt.files_written}{" "}
            files · integrity {receipt.integrity_status} · registry dataset{" "}
            {receipt.registration.dataset_id} (
            {receipt.registration.publication})
          </p>
        )}
      </section>
      <PublicationSection
        refreshKey={refreshKey}
        registry={context.registry}
        navigate={navigate}
        onChanged={() => bump((value) => value + 1)}
      />
    </div>
  );
}
