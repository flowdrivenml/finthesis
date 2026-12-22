# Normalize a custom canonical schema

This tutorial defines a funding-rate canonical schema from configuration alone, maps a local CSV recording into it, publishes typed Parquet, and reads the result through Arrow and Polars. No Rust, Python or TypeScript source code is modified or recompiled. Copy each file from the checkout at `docs/content/examples/canonical-schemas/`.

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
cp docs/content/examples/canonical-schemas/funding_rate_bybit.csv data/raw/recordings/funding.csv

ft --json schema recording register \
  --file data/raw/recordings/funding.csv \
  --instrument 1 \
  --format csv \
  --header \
  --testing
```

The command prints the registered recording ID (for example `1`) and its SHA-256 digest. Registration is idempotent for identical bytes. `ft schema recording list --testing` lists registered recordings.

<a id="inspect-the-interpretation"></a>

## 5. Inspect the prepared interpretation

Preparation compiles the pinned job without reading records for normalization:

```bash
ft schema normalize prepare \
  --profile bybit.perpetual.linear.funding_rate \
  --recording 1 \
  --job-id 101 \
  --dataset-id 202 \
  --save prepared.json
```

The prepared job pins the schema fingerprint, profile fingerprint, instrument, stream identity and source layout, and reports the compiled columns and the CSV header columns found in the recording. Change any mapping or add an unmapped non-nullable field and preparation fails before processing begins.

<a id="normalize-and-publish"></a>

## 6. Normalize and publish

```bash
ft schema normalize execute --plan prepared.json --testing
```

The Engine reads the recording, writes typed Parquet columns into a staging directory, fsyncs and publishes atomically, then verifies schema, row counts, row groups, timestamp bounds and digests. Forge binds the returned evidence to the pinned job and registers the publication. The summary reports `rows 3`, `files 1`, `integrity ok` and the registry dataset ID.

Equivalently, `ft schema normalize run --profile ... --recording ... --job-id ... --dataset-id ...` prepares and executes in one step. `ft --json schema datasets --schema funding_rate --testing` lists registered custom publications, their schema and profile fingerprints and their physical files.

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
        job_id=103,
        dataset_id=203,
    )
    print(receipt["events_written"], receipt["integrity_status"])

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

cp docs/content/examples/canonical-schemas/open_interest_bybit.csv data/raw/recordings/open_interest.csv
ft schema recording register --file data/raw/recordings/open_interest.csv \
  --instrument 1 --format csv --no-header --testing
ft schema normalize run --profile bybit.perpetual.linear.open_interest \
  --recording 2 --job-id 104 --dataset-id 204 --testing
```

The open-interest profile uses positional CSV columns and a constant `quantity_unit`. The liquidation example uses JSONL, an explicit enum value mapping and an exact decimal multiplier. No code was added for any of them.

<a id="studio"></a>

## 9. Studio API

The Studio server exposes the canonical schema catalogue on its loopback API: `GET /api/v1/schemas`, `GET /api/v1/schemas/{reference}`, `POST /api/v1/schemas/validate`, `POST /api/v1/schemas/register`, and `/api/v1/canonical/profiles`, `/api/v1/canonical/recordings`, `/api/v1/canonical/datasets`. The browser interface for authoring schemas is not implemented in this experimental branch; authoring uses the CLI or Python API.
