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
| Merge and conversion | Full support | Homogeneous merge supported; conversion rejected (see below) |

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

## External recordings and their immutable identity

User-provided recordings live inside the managed raw directory (`data/raw/...`) and are registered with `ft schema recording register` (or `Workflows.schemas.register_recording`). The Rust Engine inspects the recording in one pass and returns the complete-stream SHA-256 digest, byte size and a bounded structure sample (CSV header names or JSONL field paths). Forge never opens, parses, scans or hashes recording payloads.

A recording's identity is immutable and covers every property that affects interpretation: storage root, relative path, content digest, exchange, catalogue instrument, format, container, archive member, header configuration and delimiter. Consequences:

- Repeating an identical registration returns the existing recording (idempotent), including under concurrent requests.
- The same bytes registered for a different instrument or with a different format, member, header or delimiter configuration are a distinct recording with its own ID, never a silent reuse of the existing one.
- Registering the same path again after its bytes changed creates a new recording revision; the previous revision keeps its digest.
- Different archive members of one container are separate recordings.
- Financial identity is never reassigned: the stored exchange and instrument of a recording never change.

The existing exchange acquisition and trade/depth import registries are unchanged and remain limited to `trades` and `order_book_l2`. Custom canonical normalization consumes registered `canonical_recordings`; no exchange download connector was added.

## Normalization, publication and evidence

`ft schema normalize run` (or `Workflows.schemas.normalize`) prepares and executes the job through the managed Engine binary:

1. Forge resolves the installed profile, the pinned schema version, the registered instrument and the registered recording, and verifies that exchange, instrument type, market category, format, container and header agree. Job and dataset identities are allocated internally unless supplied.
2. Forge compiles and pins the job document (schema document and fingerprint, profile fingerprint, recording digest and size, stream identity, output paths, runtime resources and integrity policy) and asks the Engine to validate the plan.
3. The Engine authenticates the input bytes in the same single streaming pass that normalizes them: the digest and size computed while reading must match the registered pins, otherwise the job fails. No separate input hashing pass exists.
4. The Engine compiles the typed plan, streams records into Arrow column builders, enforces field constraints and the integrity policy, and writes typed Parquet files into a staging directory. File digests are computed incrementally through the output sink while writing; manifest assembly never re-reads completed files.
5. The Engine fsyncs, atomically renames staging to the dataset path, then performs exactly one independent verification pass over the committed files: physical schema, row counts, row groups, timestamp bounds, chronological file order and digests. That single pass produces the authoritative registration evidence.
6. Forge binds that evidence to the pinned schema, profile, recording and stream, and persists it in one SQLite transaction: `canonical_datasets`, `canonical_dataset_files`, `canonical_dataset_inputs` (or merge lineage) and the shared execution run history.

Accepted rows are written as typed columns. Rejected rows are never silently coerced. The Engine reports `records_read`, `accepted_records`, `rejected_records`, per-category observation counts (eligible observations and violations) for `parse_failure`, `invalid_record`, `transformation_failure` and `timestamp_regression`, plus bounded diagnostics. Non-monotonic event timestamps count as timestamp regressions. Trade- or depth-specific rules (sequence continuity, snapshots, book invariants, quantity conversion) are never recorded or applied to custom schemas.

Integrity evaluation reuses the shared `ScopedIntegrityMetrics` and `evaluate_integrity_policy` infrastructure, so custom jobs support the same rule structure as built-in processing: `action` (`fail` or `degrade`), `max_count`, `max_rate`, `minimum_samples`, and event-time `hourly`/`daily` window thresholds. Exceeding a threshold records a policy violation and fails the publication; tolerated violations mark it `degraded`. With `action = "fail"` any violation fails the job and no dataset directory remains.

Interrupted registration recovers from retained evidence: `ft schema normalize recover` (or `Workflows.schemas.recover`) asks the Engine to re-verify the committed directory and registers it without re-running normalization. Registration is idempotent by publication identity. Changed or missing physical files fail verification. A stale staging directory left by an interrupted run is owned scratch and is cleared on recovery.

## Homogeneous merge

Compatible custom canonical publications can be merged chronologically with `ft schema merge` (or `Workflows.schemas.merge`). Requirements:

- Every input is a registered custom canonical publication sharing the identical canonical schema fingerprint and physical Arrow layout. Incompatible fingerprints are rejected explicitly; there is no implicit schema evolution, column casting or dropping.
- Each input is verified independently against its pinned manifest digest before merging; a changed or corrupted input fails before any output is written.
- Rows from all input files are k-way merged by `event_timestamp_ns`; equal timestamps break deterministically by input ordinal, then committed file order, then row order. Nullable fields and exact `Decimal128`/`Decimal256` values are preserved; the envelope carries each row's own instrument and stream identity, so one merged publication can span several instruments and recordings.
- Memory stays bounded: one buffered batch per open input file plus the writer's row-group buffer. Existing row-group, file-size and scratch budgets apply.
- The output is published atomically, verified once, registered with merge lineage (`canonical_dataset_merge_inputs`) and the shared execution history. Recovery (`ft schema merge recover`) registers a committed merge without remerging.
- Chronological consistency is enforced: with the default failing policy any out-of-order row fails the merge; a degraded policy records the count and publishes deterministically ordered rows.

## Discovery and research access

Publications use the standard manifest layout with `content_type = "custom"`, `canonical_schema` identity and `streams`/`resolved_instruments` metadata. Single-instrument publications are verified through constant footer statistics; multi-instrument merge publications are discovered through their declared streams, each exposing its own instrument identity and an `instrument_id` selector for per-stream reads.

`MarketData.discover()` finds custom publications next to trade, depth and merged datasets; `Dataset.schema()`, `.head()`, `.batches(columns=...)` and `.scan(...)` provide Arrow and Polars access. `MarketData.canonical_datasets()` and `Workflows.schemas.publications()` browse the registry without reading Parquet, filtering by schema id, schema version, fingerprint, instrument, exchange, profile, operation (`normalize` or `merge`) and half-open time interval. `Workflows.schemas.integrity()` returns the retained integrity evaluation and `Workflows.schemas.lineage()` returns the recording or merge lineage.

Registered custom datasets keep the generic `custom` data category. They are not part of the legacy `historical_datasets` views used for trade/L2 timeline browsing, which keep their existing constraints and behavior. `dataset_publications_unified` exposes one browsing view over built-in and custom publications for future unified tooling.

## Merge and conversion compatibility

| Operation | Built-in trade/L2 | Custom canonical |
| --- | --- | --- |
| Homogeneous chronological merge of identical schema fingerprints | Supported | Supported (deterministic ordering, multi-instrument, lineage) |
| Merge across incompatible schema fingerprints or versions | Not applicable | Rejected explicitly |
| Mixed-schema event timelines | Not applicable | Rejected: no implicit schema evolution or casting |
| Order-book reconstruction, causal L2 semantics | Supported | Rejected: custom events carry no book semantics |
| Quote conversion and financial quantity conversion | Supported | Rejected (see below) |
| Trade aggregation | Supported | Rejected: custom rows are never cast into trades |
| Physical verification and recovery | Supported | Supported |
| Research discovery, Arrow batches, Polars scans | Supported | Supported |

Every unsupported combination is rejected with an explicit explanation; custom columns are never dropped and integrity checks are never disabled to permit a combination.

### Conversion safety

A decimal field is not necessarily a financial price or quantity. Funding rates, ratios, volatility, probabilities, percentages, timestamps, contract quantities, base quantities and quote quantities are all decimals, and a `unit` annotation alone never establishes a conversion contract. Custom canonical fields therefore have no automatic quote conversion or quantity conversion: a conversion request targeting a custom schema is rejected with a clear diagnostic. Future conversion support requires explicit financial semantics, declared reference inputs and validated transformation contracts in the schema itself; nothing in the current implementation implies them from names or units.

## Heterogeneous event replay contract

FinThesis will eventually support chronological research across several event types: trades, order-book updates, funding rates, liquidations, open interest and user-defined observations. The current design preserves the contract needed for that without introducing a heterogeneous replay framework yet:

- **Common envelope**: every event type, built-in or custom, carries the same envelope columns and semantics. Timestamp units are nanoseconds since the Unix epoch; `system_timestamp_ns` is the optional availability or receipt time.
- **Stable identity**: each event type is identified by canonical schema id, version and fingerprint. Built-in types are `trade` and `l2_level_update`; custom types carry their declared identity in every manifest and registration evidence.
- **Independent typed payloads**: payloads remain separate typed Parquet columns per schema. No universal sparse table containing every field of every schema is created, and custom rows are never cast into trade or depth events.
- **Deterministic ordering**: within one publication, ordering is chronological with deterministic tie-breaking. A future heterogeneous timeline can order events by `(event_timestamp_ns, schema ordinal, stream ordinal, row ordinal)` without changing existing per-schema publications.
- **Causality and look-ahead**: availability is represented by `system_timestamp_ns`; a future replay reader must use availability time to avoid look-ahead bias, never the event time alone. Nothing in custom normalization fills availability times from event times.
- **Integration boundary for Spectra**: a replay consumer reads each schema's typed columns through the existing dataset discovery and Arrow reader contracts, dispatches by schema identity and keeps payloads independent. No current publication embeds another schema's fields or drops envelope semantics, so adding a heterogeneous reader later requires no change to stored custom datasets.

## Performance considerations

Schema resolution, type validation, mappings, constants, multipliers and conversions are compiled once per job into a typed plan. The record loop performs no per-event schema lookup, no `HashMap<String, Value>` allocation and no JSON round trip; values are appended directly to typed Arrow builders. Decimal fields use scaled integers in `Decimal128`/`Decimal256` buffers. Input digests and output file digests are incremental during the single read/write pass; verification is a separate, deliberate audit pass and runs exactly once per publication.

Built-in trade and L2 paths are untouched: their event types keep their sizes (`CanonicalEvent` 320 bytes, `Trade` 320 bytes, `L2LevelUpdate` 216 bytes, `EventEnvelope` 120 bytes on the measured platform) and their workers, writers and manifests were not modified. The built-in baseline case therefore exercises code identical to the branch base under identical release settings.

Measured on 100,000 synthetic records per case, 3 iterations, median of a release build (`rustc 1.100.1`, AMD Ryzen 9 9950X, Linux, ZSTD level 3, 64 MiB row-group and 256 MiB file targets):

| Case | Records/s | Input MB/s | Output MB/s | Peak RSS MB | Plan compile ms | Verification ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `narrow` (1 decimal) | 2,221,843 | 74.2 | 10.2 | 31.5 | 0.026 | 0.3 |
| `decimal_heavy` (5 decimals) | 939,668 | 102.2 | 12.7 | 56.5 | 0.054 | 0.7 |
| `numeric_heavy` (mixed numerics) | 1,411,422 | 73.1 | 32.7 | 48.7 | 0.054 | 1.1 |
| `nullable_fields` (half empty) | 1,396,127 | 65.8 | 7.0 | 42.8 | 0.057 | 0.3 |
| `string_fields` (4 strings) | 1,745,018 | 136.5 | 16.9 | 54.0 | 0.042 | 0.5 |
| `wide_schema` (12 mixed fields) | 769,027 | 105.5 | 13.7 | 62.9 | 0.094 | 0.9 |
| `multi_source_mapping` (8 mapped fields) | 923,103 | 110.9 | 10.0 | 59.2 | 0.075 | 0.6 |
| `baseline_trade` (built-in trade writer) | 1,470,816 | 52.6 | 16.8 | 101.9 | — | — |

Stage measurements from the same release build:

| Stage | Throughput | Notes |
| --- | ---: | --- |
| CSV decode + decimal parsing + constraints (`decimal_heavy`, no Arrow/Parquet) | 1,880,979 records/s | 15.5 MB peak |
| JSONL decode + decimal parsing + constraints | 1,077,008 records/s | 20.7 MB peak |
| Integrity observation + policy evaluation | 14,668,648 records/s | 5.1 MB peak |
| Homogeneous merge of two normalized datasets (verify inputs + write + verify output) | 2,086,119 rows/s | 58.9 MB peak |
| Schema TOML parse + validation + fingerprint | 153,071 operations/s | ~6.5 µs per schema |

Forge-side durations on a disposable testing registry with a release Engine (20,000-record recordings, median of 3): recording registration (Engine inspection + SQLite) 4.6 ms, job preparation 5.2 ms, normalization execution 44.5 ms (≈225k records/s end to end through Forge), idempotent registration 1.7 ms, merge execution 63.6 ms. Forge overhead is dominated by process startup and JSON control-plane files, not per-record work.

These are single-host synthetic measurements, not production guarantees; output throughput depends on schema width and compressibility. Reproduce with `finthesis-canonical-benchmark --records 100000 --iterations 3` (release build) and `scripts/benchmark_canonical.py` with `FINTHESIS_ENGINE_BINARY` pointing at the release Engine.

## Studio

Studio exposes a **Schemas** section under Data: read-only built-in schemas, user-defined schemas with fields, types, precision, scale, nullability, units, constraints, versions, fingerprints and Arrow columns; schema creation with a structured field editor and direct TOML editing; new-version and duplicate actions with Rust validation diagnostics and registration; custom profile listing, template composition and mapping editing; recording inspection and registration; normalization preparation and execution; homogeneous merge of selected publications; and publication inspection with integrity and lineage. All validation is performed by the Rust Engine through the Studio API; the browser only composes configuration text and displays diagnostics.

## Known limitations

- Recordings must be timestamped and associated with a catalogue instrument.
- Heterogeneous cross-schema replay and mixed-schema timelines are not implemented; the compatibility contract above is preserved for future integration.
- Custom quote conversion, quantity conversion and trade aggregation are intentionally unsupported.
- Merge requires identical schema fingerprints and the default failing chronological policy rejects out-of-order inputs; there is no cross-schema or cross-version merge.
- Custom publications are browsable through `MarketData.discover()`, `MarketData.canonical_datasets()` and `dataset_publications_unified`, but the legacy `historical_datasets`-based timeline views cover only built-in trade/L2 datasets.
- The integration tests require a compiled Engine binary (`FINTHESIS_TEST_NORMALIZE_BINARY` or `.bin/finthesis-normalize`) and skip otherwise; skipped tests are not evidence of success.
- Migration `0004_recording_identity` preserves existing canonical dataset files, input relationships and recording identities during its table rebuilds even with SQLite foreign keys enabled. Registries that already applied the earlier experimental revision of that migration remain checksum-compatible, but rows of `canonical_dataset_files` or `canonical_dataset_inputs` deleted by that earlier revision cannot be reconstructed by a later migration; those publications must be re-registered from retained Engine evidence and physical output directories.
