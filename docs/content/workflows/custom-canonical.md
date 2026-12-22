# Normalize a custom canonical schema

This tutorial defines a funding-rate canonical schema from configuration alone, maps a local CSV recording into it, publishes typed Parquet, and reads the result through Arrow and Polars. No Rust, Python or TypeScript source code is modified or recompiled. Tracked schema and profile examples live under `docs/content/examples/canonical-schemas/`; the small sample recordings in this tutorial are written inline so the steps work from a clean checkout.

Concepts, the type system, the compatibility matrix and limitations are described in [Canonical event schemas](../concepts/canonical-schemas.md).

<a id="prepare-the-workspace"></a>

## 1. Prepare the workspace

Use an installed Engine (`./install.sh --dev --no-launch` or `ft engine build normalize`) and a disposable testing database. This experiment also accepts `FINTHESIS_ENGINE_BINARY=/path/to/finthesis-normalize` to direct Forge at a locally compiled binary.

```bash
ft --project-root . database migrate --testing
```

Custom observations are associated with a catalogue instrument. Register a Bybit BTCUSDT linear perpetual instrument once:

```bash
cat > btcusdt.toml <<'EOF'
exchange = "bybit"
symbol = "BTCUSDT"
instrument_type = "perpetual"
market_category = "linear"
base_asset = "BTC"
quote_asset = "USDT"
status = "active"
EOF

ft catalog instrument add --from btcusdt.toml --testing
```

Note the instrument ID reported by `ft --json catalog instrument list --testing`; the commands below use `1`.

<a id="define-the-schema"></a>

## 2. Define the canonical schema

Copy the example schema and inspect it:

```bash
cp docs/content/examples/canonical-schemas/funding_rate.toml .
ft schema validate --file funding_rate.toml
```

The Rust Engine validates the document and returns its deterministic fingerprint:

```text
VALID funding_rate@1
fingerprint: ece49fcead96b457084358903c30ae672bfe499380aedae30e91f111117f0478
fields: 4
  funding_rate: Decimal128(38, 18) (nullable=false)
  mark_price: Decimal128(38, 18) (nullable=true)
  index_price: Decimal128(38, 18) (nullable=true)
  next_funding_timestamp_ns: Int64 (nullable=true)
```

The common event envelope (`event_timestamp_ns`, `system_timestamp_ns`, `exchange`, `instrument_id`, `symbol`, `stream_id`) is added automatically and cannot be declared by the schema. Invalid definitions report each offending field and an issue code and exit non-zero:

```bash
ft schema register --file funding_rate.toml --testing
ft schema show funding_rate
ft schema versions funding_rate
```

Registration is versioned and conflict-safe: identical content is reused, and changed content for `funding_rate@1` is rejected until it is declared as a new version. `ft schema export funding_rate@1` returns the installed TOML.

<a id="create-a-source-profile"></a>

## 3. Create a source profile

A profile describes how one provider's records map into the schema. Register the Bybit CSV profile:

```bash
cp docs/content/examples/canonical-schemas/bybit.perpetual.linear.funding_rate.toml .
ft schema profile validate --file bybit.perpetual.linear.funding_rate.toml
ft schema profile register --file bybit.perpetual.linear.funding_rate.toml
```

The Engine compiles the profile into a plan and prints its profile fingerprint. Start a new profile from a template with `ft schema profile new bybit.perpetual.linear.my_schema`. The example directory also includes a JSONL Binance profile targeting the same `funding_rate@1` schema with different field names and ISO timestamps.

<a id="register-a-recording"></a>

## 4. Register the local recording

Recordings must live inside the managed raw directory:

```bash
mkdir -p data/raw/recordings
cat > data/raw/recordings/funding.csv <<'EOF'
fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime
1700000000000,0.000100000000000000,65000.50,64990.25,1700028800000
1700003600000,-0.000237500000000000,,64981.75,1700032400000
1700007200000,0.000125000000000000,65012.25,65005.00,1700036000000
EOF

ft schema recording inspect --file data/raw/recordings/funding.csv --format csv --header
ft --json schema recording register \
  --file data/raw/recordings/funding.csv \
  --instrument 1 \
  --format csv \
  --header \
  --testing
```

The Engine inspects the recording in one pass and returns its complete-stream SHA-256 digest, size and header columns; Forge never hashes or parses the payload itself. Registration is idempotent for an identical interpretation and immutable: the same bytes registered for a different instrument, format, archive member, header or delimiter configuration create a distinct recording ID. `ft schema recording list --testing` lists registered recordings.

<a id="inspect-the-interpretation"></a>

## 5. Inspect the prepared interpretation

Preparation compiles the pinned job without reading records for normalization:

```bash
ft schema normalize prepare \
  --profile bybit.perpetual.linear.funding_rate \
  --recording 1 \
  --save prepared.json
```

Internal job and dataset identities are allocated automatically when `--job-id` and `--dataset-id` are omitted. The prepared job pins the schema fingerprint, profile fingerprint, recording digest and size, instrument, stream identity and source layout, and reports the compiled columns and the CSV header columns found in the recording. Change any mapping or add an unmapped non-nullable field and preparation fails before processing begins.

<a id="normalize-and-publish"></a>

## 6. Normalize and publish

```bash
ft schema normalize execute --plan prepared.json --testing
```

The Engine reads the recording once: the digest computed while streaming must match the registered pin, typed Parquet columns are written into a staging directory while file digests are computed incrementally, the directory is fsynced and published atomically, and one independent verification pass checks schema, row counts, row groups, timestamp bounds and digests. That pass produces the registration evidence Forge binds to the pinned job. The summary reports `rows 3`, `files 1`, `integrity ok` and the registry dataset ID.

Equivalently, `ft schema normalize run --profile ... --recording ...` prepares and executes in one step. `ft --json schema datasets --schema funding_rate --testing` lists registered custom publications with filters for schema version, fingerprint, instrument, exchange, profile, operation and time interval; add `--lineage` for merge inputs.

If registration was interrupted after the Engine published the directory, `ft schema normalize recover --plan prepared.json --testing` re-verifies the committed directory with the Engine and registers it without renormalizing. Changed physical files fail verification.

<a id="open-the-dataset-in-python"></a>

## 7. Open it in Python and query in Polars

```python
import asyncio

from forge.datasets import MarketData
from forge.workflows import Workflows


async def main() -> None:
    workflows = Workflows.open(testing=True)
    schemas = workflows.schemas

    # Discover installed canonical schemas (built-in and custom).
    print([item["reference"] for item in schemas.available()])

    # Register or select an external recording, then normalize through the Rust Engine.
    recording = await schemas.register_recording(
        path="data/raw/recordings/funding.csv",
        instrument_id=1,
        format="csv",
        header=True,
    )
    receipt = await schemas.normalize(
        profile_id="bybit.perpetual.linear.funding_rate",
        recording_id=recording["id"],
    )
    print(receipt["events_written"], receipt["integrity_status"])

    # Merge compatible publications chronologically (same schema fingerprint).
    merged = await schemas.merge(
        dataset_ids=[receipt["registration"]["dataset_id"]]
        + [item["dataset_id"] for item in await schemas.publications(operation="normalize")][:1]
    )
    print(merged["events_written"], merged["operation"])

    # Browse the registry without reading Parquet.
    publications = await schemas.publications(schema_id="funding_rate")
    print(publications[0]["canonical_schema"]["fingerprint"])

    # Discover the publication and read typed columns.
    market = MarketData()
    dataset = market.discover(scope="all").find(symbol="BTCUSDT", data_type="custom").one()
    print(dataset.schema())

    batch = next(dataset.batches(columns=["funding_rate", "mark_price"], batch_size=2))
    print(batch.to_pydict())

    frame = (
        dataset.scan(columns=["instrument_id", "funding_rate", "mark_price"])
        .filter(__import__("polars").col("funding_rate") > 0)
        .collect()
    )
    print(frame)


asyncio.run(main())
```

Decimal columns arrive as exact `decimal.Decimal` values and Polars types of `Decimal(38, 18)`; nullable fields remain null where the recording had an empty value.

<a id="publish-another-schema"></a>

## 8. Add another schema without recompiling

The examples include two more schemas and profiles:

```bash
cp docs/content/examples/canonical-schemas/open_interest.toml .
cp docs/content/examples/canonical-schemas/bybit.perpetual.linear.open_interest.toml .
ft schema register --file open_interest.toml --testing
ft schema profile register --file bybit.perpetual.linear.open_interest.toml

cat > data/raw/recordings/open_interest.csv <<'EOF'
1700000000000,123456.789000000000000000,8029310200.500000000000000000
1700000600000,123500.000000000000000000,8032000500.250000000000000000
EOF
ft schema recording register --file data/raw/recordings/open_interest.csv \
  --instrument 1 --format csv --no-header --testing
ft schema normalize run --profile bybit.perpetual.linear.open_interest \
  --recording 2 --testing
```

The open-interest profile uses positional CSV columns and a constant `quantity_unit`. The liquidation example uses JSONL, an explicit enum value mapping and an exact decimal multiplier. No code was added for any of them.

<a id="merge-compatible-publications"></a>

## 9. Merge compatible publications

Normalize a second funding-rate recording (a different provider profile or another instrument), then merge both registered publications:

```bash
ft schema merge prepare \
  --dataset 1 --dataset 2 \
  --save merge.json
ft schema merge execute --plan merge.json --testing
```

Merge inputs must share the canonical schema fingerprint and are verified against their pinned manifest digests. Every committed input is physically verified before any staging directory is created: manifest digests, file sizes and SHA-256 digests, physical Parquet schemas, row counts, row groups and timestamp bounds must all match the manifest and its declared stream inventory. Rows are ordered by `event_timestamp_ns`; equal timestamps break by input order, then file order, then row order (a deterministic ordering, not a claim of real-world causality). Selection uses a bounded k-way merge that honors the configured open-file and memory budgets and uses bounded fan-in multi-pass merging through scratch space when inputs exceed one pass. The merged publication keeps every row's instrument and stream identity, preserves exact decimals and nullable fields, propagates degraded input integrity so a degraded input never yields an `ok` publication, and records complete direct and transitive merge lineage. `ft schema merge recover --plan merge.json` registers a committed merge without merging again.

<a id="studio"></a>

## 10. Studio

Open Studio and choose **Data → Schemas**. The page lists built-in and user-defined schemas, inspects fields, types, precision, scale, nullability, units, constraints, versions, fingerprints and Arrow columns, creates schemas with a structured field editor or direct TOML editing, creates new versions and duplicates, validates and registers definitions, manages custom profiles with mapping editing, inspects and registers recordings, prepares and executes normalization, merges selected publications and inspects publication integrity and lineage. Every validation uses the Rust Engine through the Studio API.
