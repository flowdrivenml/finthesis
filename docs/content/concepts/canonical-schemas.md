# Canonical event schemas

A canonical event schema is a declarative definition of what a canonical observation represents: an ordered set of named, typed payload fields with units and constraints. FinThesis adds the common event envelope around it. Normalization profiles describe how one provider's records map into that schema.

Built-in schemas (`trade`, `l2_level_update`) are compiled into the Engine and keep their specialized execution paths. User-defined schemas are configuration only: they are validated and fingerprinted by the Rust Engine, and a user-provided recording is normalized into typed Parquet columns without modifying or rebuilding any source code.

## Built-in and custom schemas

| Aspect | Built-in | User-defined |
| --- | --- | --- |
| Identity | Rust event variants: `trade`, `l2_level_update` | TOML documents under `data/.config/engine/normalize/schemas/<id>/<version>.toml` |
| Physical layout | Fixed trade/L2 Arrow columns | Common envelope plus declared payload columns |
| Execution path | Specialized typed workers | Compiled plan writing typed Arrow builders |
| Selection | `ft normalize` recipes and profiles | `ft schema normalize` with a registered recording |
| Editing | Read-only | Versioned; changes require a new version |
| Merge and conversion | Full support | Only compatible homogeneous operations (see below) |

## Common event envelope

Every published custom canonical row begins with the envelope managed centrally by FinThesis. User schemas cannot declare or override it.

| Column | Arrow type | Nullable | Meaning |
| --- | --- | --- | --- |
| `event_timestamp_ns` | `Int64` | No | Source event time in nanoseconds since the Unix epoch |
| `system_timestamp_ns` | `Int64` | Yes | Optional system or receipt time in nanoseconds |
| `exchange` | `Utf8` | No | Venue code of the registered instrument |
| `instrument_id` | `Int64` | No | Catalogue instrument identifier |
| `symbol` | `Utf8` | No | Native instrument symbol |
| `stream_id` | `Utf8` | No | Prepared stream identity |

`event_timestamp_ns` must be mapped explicitly from the source. `system_timestamp_ns` is optional. `exchange`, `instrument_id`, `symbol` and `stream_id` come from the prepared job and cannot be mapped from source records. The field names `stream_rank` and the six envelope names are reserved and rejected as payload fields.

Custom observations are timestamped and instrument-associated: a recording is registered for a real catalogue instrument. Data without a meaningful instrument identity is intentionally not supported in this initial implementation.

## Supported field types

| Schema `type` | Attributes | Arrow / Parquet | Polars | Notes |
| --- | --- | --- | --- | --- |
| `bool` (alias `boolean`) | — | `Boolean` | `Boolean` | |
| `int8`, `int16`, `int32`, `int64` | — | `Int8` … `Int64` | integer | Bounds enforced during decoding |
| `uint8`, `uint16`, `uint32`, `uint64` | — | `UInt8` … `UInt64` | integer | Negative values rejected |
| `float32`, `float64` (alias `float`) | `finite` | `Float32` / `Float64` | float | Finite values enforced by default |
| `decimal` (aliases `decimal128`, `decimal256`) | `precision`, `scale` | `Decimal128` for precision ≤ 38, else `Decimal256` | `Decimal(precision, scale)` | Exact scaled integers; never converted to floating point |
| `string` (alias `utf8`) | optional `values` | `Utf8` | `String` | Allowed values act as a constraint |
| `binary` | — | `Binary` | `Binary` | Source text bytes are preserved verbatim |
| `timestamp_ns` | — | `Timestamp(Nanosecond, None)` | `Datetime("ns")` | Integer nanoseconds since the Unix epoch |
| `enum` | required `values` | `Utf8` | `String` | Declared values are validated per record |

Decimals are parsed exactly from text into a scaled 256-bit integer. A value that would require rounding to fit the declared scale is rejected as an invalid record rather than truncated. `precision` must be between 1 and 76 (up to 38 for `decimal128`), and `scale` between 0 and the precision.

Backend compatibility: Arrow, Parquet, PyArrow and Polars read every supported physical type, including `decimal128` and `decimal256`. Python readers see `decimal.Decimal` values for decimal columns, preserving exact representation. If a consumer cannot project a physical type, the existing exact-read behavior applies: read the decimal column and convert explicitly in the reader.

## Field validation and constraints

Each field supports:

| Key | Applies to | Meaning |
| --- | --- | --- |
| `nullable` | all | `false` (the default) requires a value in every accepted record |
| `unit` | all | Declared unit label recorded in schema metadata and evidence |
| `description` | all | Optional documentation string |
| `minimum`, `maximum` | numeric, decimals, timestamps | Inclusive bounds parsed in the declared type |
| `positive` | numeric | Strictly greater than zero |
| `non_negative` | numeric | Greater than or equal to zero |
| `finite` | floats | Defaults to `true`; `false` permits non-finite values |
| `values` | `enum`, `string` | Allowed values |
| `default` | all | Literal that must satisfy the field's own type and constraints |

Schema validation reports every problem with an actionable code and field name, for example `duplicate_field`, `reserved_field`, `unsupported_type`, `invalid_decimal_precision`, `invalid_decimal_scale`, `invalid_enum`, `invalid_constraint`, `invalid_default`, `invalid_schema_id`, `reserved_schema_id`, `invalid_schema_version` and `empty_schema`. Invalid schemas fail before any recording is read; they are never repaired silently.

A schema may declare at most 256 fields. Identifiers must match `[a-z][a-z0-9_]*`.

## Schema versions and fingerprints

Every installed schema has a stable identity: `id`, `version` and a deterministic SHA-256 fingerprint. The fingerprint is computed over one normalized canonical representation of the validated document, so formatting differences, omitted defaults and type aliases such as `decimal` versus `decimal128` produce the same fingerprint. Changing fields, types, units, constraints, defaults, the description or the schema version changes the fingerprint.

Multiple versions coexist. Registering different content for an already installed version is rejected; incompatible changes require a new version. Registered schema definitions are immutable in SQLite. Publications record the schema fingerprint they were built with, so changing an installed schema never reinterprets published datasets, and historical publications remain readable with their retained evidence.

Normalization profiles carry their own fingerprint computed by the Engine from the compiled plan: profile identity, schema fingerprint and every mapping, conversion, multiplier, null token and timestamp encoding. A prepared job pins both the schema fingerprint and the profile fingerprint; the Engine rejects a job whose pins do not match the compiled plan.

## Source profiles and mappings

A custom normalization profile is a TOML document in `data/.config/engine/normalize/profiles/custom/` with identity `exchange.instrument_type.market_category.<schema_id>`. Several profiles can target the same canonical schema, for example `bybit.perpetual.linear.funding_rate` and `binance.perpetual.linear.funding_rate`.

```toml
schema_version = 2
kind = "canonical_profile"
id = "bybit.perpetual.linear.funding_rate"
format_code = "bybit-funding-rate-v1"
exchange = "bybit"
instrument_type = "perpetual"
market_category = "linear"

[source]
container = "plain"        # plain, gzip, zip, tar_gzip
format = "csv"             # csv or jsonl
header = true              # CSV only
ordering = "chronological" # chronological or timestamp_sortable

[normalization]
target = "custom"
canonical_schema = "funding_rate@1"
timestamp_encoding = "milliseconds"
null_values = ["", "NULL"]
trim = true

[normalization.mapping]
event_timestamp_ns = "fundingTime"
funding_rate = "fundingRate"

[normalization.mapping.next_funding_timestamp_ns]
source = "nextFundingTime"
encoding = "milliseconds"
```

Mapping entries are either a source name string or a table with exactly one of `source`, `position` (CSV only, zero-based) or `constant`, plus optional:

- `encoding`: timestamp interpretation (`seconds`, `milliseconds`, `microseconds`, `nanoseconds`, `iso8601_nanoseconds`) for `timestamp_ns`, `int64` or `uint64` targets.
- `multiplier`: exact decimal multiplier applied before schema scaling (decimal or signed integer targets). Results are never rounded.
- `conversion = "abs"`: absolute value for decimal or signed integer targets.
- `conversion = "map"` with `values = { "Buy" = "buy", ... }`: explicit value translation for `string` or `enum` targets.
- `null_values`: record-level null tokens overriding the profile list.

Every non-nullable canonical field must be mapped; otherwise plan compilation fails before any record is read. Unsupported transforms, unknown mapping keys, conflicting choices and JSONL positions are rejected. There is no scripting language: only the declared primitives are interpreted.

## External recording registration

User-provided recordings live inside the managed raw directory (`data/raw/...`) and are registered with `ft schema recording register` (or `Workspaces.schemas.register_recording`). Registration records the exchange, catalogue instrument, relative path, byte size, SHA-256 digest, format, container, optional archive member, header flag and delimiter. Recordings are immutable; re-registering identical bytes returns the existing row.

The existing exchange acquisition and trade/depth import registries are unchanged and remain limited to `trades` and `order_book_l2`. Custom canonical normalization consumes registered `canonical_recordings`; no exchange download connector was added.

## Normalization, publication and evidence

`ft schema normalize run` (or `Workflows.schemas.normalize`) prepares and executes the job through the managed Engine binary:

1. Forge resolves the installed profile, the pinned schema version, the registered instrument and the registered recording, and verifies that exchange, instrument type, market category, format, container and header agree.
2. Forge compiles and pins the job document (schema document and fingerprint, profile fingerprint, stream identity, output paths, runtime resources and integrity policy) and asks the Engine to validate the plan.
3. The Engine copies no configuration: it authenticates the input bytes, compiles the typed plan, streams records into Arrow column builders, enforces field constraints, applies the integrity policy, and writes typed Parquet files into a staging directory.
4. The Engine fsyncs, atomically renames staging to the dataset path, then re-reads the publication to verify schema, row counts, row groups, timestamp bounds and digests. It returns registration evidence.
5. Forge binds that evidence to the pinned schema, profile, recording and stream, and persists it in one SQLite transaction: `canonical_datasets`, `canonical_dataset_files` and `canonical_dataset_inputs`.

Accepted rows are written as typed columns. Rejected rows are never silently coerced. The Engine reports `records_read`, `accepted_records`, `rejected_records`, and per-category counts for `parse_failure`, `invalid_record`, `transformation_failure` and `timestamp_regression`, plus bounded diagnostics. Non-monotonic event timestamps count as timestamp regressions. Trade- or depth-specific rules (sequence continuity, snapshots, book invariants, quantity conversion) are never applied to custom schemas.

The integrity policy follows the existing rule structure (`action`, `max_count`, `max_rate`, `minimum_samples`). With `action = "fail"` a violation fails the job and no dataset directory remains. With `action = "degrade"` accepted rows are published and the publication is marked `degraded`. Windowed (`hourly`/`daily`) thresholds are rejected for custom schemas; use job-scope counts or rates.

Interrupted registration recovers from retained evidence: `ft schema normalize recover` asks the Engine to re-verify the committed directory and registers it without re-running normalization. Registration is idempotent by publication identity. Changed or missing physical files fail verification.

## Discovery and research access

Publications use the standard manifest layout with `content_type = "custom"`, `canonical_schema` identity and `streams`/`resolved_instruments` metadata. `MarketData.discover()` finds them next to trade, depth and merged datasets; `Dataset.schema()`, `.head()`, `.batches(columns=...)` and `.scan(...)` provide Arrow and lazy Polars access. `MarketData.canonical_datasets()` and `Workflows.schemas.publications()` browse the registry without reading Parquet.

Registered custom datasets keep the generic `custom` data category. They are not part of the legacy `historical_datasets` views used for trade/L2 timeline browsing, which keep their existing constraints and behavior.

## Merge and conversion compatibility

| Operation | Built-in trade/L2 | Custom canonical |
| --- | --- | --- |
| Homogeneous chronological merge of compatible schema versions | Supported | Not implemented in this experiment |
| Mixed-schema event timelines | Not applicable | Rejected at planning: schemas are not merged or cast |
| Order-book reconstruction, causal L2 semantics | Supported | Rejected: custom events carry no book semantics |
| Quote conversion and financial quantity conversion | Supported | Rejected: custom fields have no declared conversion contract |
| Trade aggregation | Supported | Rejected: custom rows are never cast into trades |
| Physical verification and recovery | Supported | Supported |
| Research discovery, Arrow batches, Polars scans | Supported | Supported |

Every unsupported combination is rejected with an explicit explanation; custom columns are never dropped and integrity checks are never disabled to permit a combination.

## Performance considerations

Schema resolution, type validation, mappings, constants, multipliers and conversions are compiled once per job into a typed plan. The record loop performs no per-event schema lookup, no `HashMap<String, Value>` allocation and no JSON round trip; values are appended directly to typed Arrow builders. Decimal fields use scaled integers in `Decimal128`/`Decimal256` buffers.

Built-in trade and L2 paths are untouched: their event types keep their sizes (`CanonicalEvent` 320 bytes, `Trade` 320 bytes, `L2LevelUpdate` 216 bytes, `EventEnvelope` 120 bytes on the measured platform) and their workers, writers and manifests were not modified.

Measured on 100,000 synthetic records per case, 3 iterations, median of a release build (`rustc 1.100.1`, AMD Ryzen 9 9950X, Linux, ZSTD level 3, 64 MiB row-group and 256 MiB file targets):

| Case | Records/s | Input MB/s | Output MB/s | Peak RSS MB | Plan compile ms | Verification ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `narrow` (1 decimal) | 2,904,104 | 96.9 | 13.3 | 30.5 | 0.028 | 0.3 |
| `decimal_heavy` (5 decimals) | 996,387 | 108.3 | 13.5 | 56.1 | 0.055 | 0.7 |
| `numeric_heavy` (mixed numerics) | 1,696,948 | 87.9 | 39.3 | 49.3 | 0.056 | 1.1 |
| `nullable_fields` (half empty) | 1,488,867 | 70.1 | 7.5 | 42.1 | 0.060 | 0.3 |
| `string_fields` (4 strings) | 1,933,071 | 151.2 | 18.7 | 52.3 | 0.043 | 0.5 |
| `wide_schema` (12 mixed fields) | 805,022 | 110.4 | 14.4 | 62.0 | 0.102 | 0.9 |
| `multi_source_mapping` (8 mapped fields) | 969,360 | 116.5 | 10.5 | 58.3 | 0.073 | 0.6 |
| `baseline_trade` (built-in trade writer) | 1,414,568 | 50.6 | 16.2 | 101.7 | — | — |

The baseline parses the same CSV, builds `Trade` values and writes the built-in trade schema through `ParquetTradeWriter`; the custom cases include CSV decoding, constraint checking, integrity accounting, fsync, atomic publication and physical verification inside the measured time. These are single-host synthetic measurements, not production guarantees; output throughput depends on schema width and compressibility.

## Known limitations

- Recordings must be timestamped and associated with a catalogue instrument.
- Windowed integrity thresholds are not supported for custom schemas.
- Homogeneous merge of custom canonical datasets, conversion and mixed timelines are not implemented; see the compatibility matrix.
- Studio exposes the canonical schema API routes only; the browser interface for authoring schemas is not implemented in this experimental branch.
- An Engine binary override (`FINTHESIS_ENGINE_BINARY`) directs Forge to a compiled `finthesis-normalize`; the ordinary path resolves the managed installation under `.bin`.
