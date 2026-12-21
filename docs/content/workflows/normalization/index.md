<a id="normalize-registered-data"></a>

# Normalize historical data

Normalization converts acquired or registered historical archives into canonical trade and order-book datasets. FinThesis resolves the registered files, applies source-format profiles, runs the Rust Engine, and verifies and registers the resulting Parquet files.

[Follow one CSV trade](../../concepts/normalization.md#read-one-trade) from its four source fields to a canonical observation.

[Test a missing update and change the permitted loss](../explorer.md#inspect-normalize) without modifying your local policy.

| Input or result | Role |
| --- | --- |
| Raw archive | Preserves the original bytes selected through acquisition or external registration. |
| Normalization profile | Describes the file format, timestamps, raw fields, and trade or order-book operations. |
| Normalization recipe | Selects registered inputs and a time interval. |
| Canonical dataset | Contains normalized Parquet and the evidence needed to inspect it or use it in later processing. |

<a id="select-the-raw-inputs"></a>

## 1. Check prerequisites

- [Acquire historical archives](../acquisition/historical-data.md) or [register external data](../acquisition/external-data.md), then check the [managed copies](../acquisition/managing-acquisitions.md). A file on disk becomes eligible for managed selection through its registry record.
- Check your installed [normalization profiles](author-profile.md) and the [instrument and historical specifications](../catalogue/specifications.md) applicable over the full archive intervals. Preparation and Engine validation check the evidence and the selected source interpretation.
- Use a configured [normalization Engine](../../getting-started/installation.md#verify-and-troubleshoot) and the database that owns the raw records. The commands below use `--testing` throughout.

For the example below, look for a complete Bybit BTCUSDT linear perpetual trades archive for 27 October 2026 in testing storage. If the source format has no applicable profile, use the [profile authoring guide](author-profile.md) before preparing the recipe.

## 2. Create a normalization recipe

In **Workflows → Normalize**, use **Market requests** to define a request or **From recipe** to start with a saved acquisition. In Testing, use **Raw archives** to select registered copies. Review the pinned archive IDs and profiles in the draft. **Prepare** checks the retained inputs, profile and Engine requirements.

```bash
ft normalize new my_dataset
```

This creates a managed TOML draft, opens your editor, and checks the saved recipe when the editor exits successfully. Choose an unused recipe name. For an independent copy of an existing acquisition recipe, use the following command in place of plain `new`. The copy can be edited without affecting the acquisition recipe, and later changes to the original do not propagate.

```bash
ft normalize new my_dataset --from-acquisition getting_started
```

For this walkthrough, save one UTC day of Bybit BTCUSDT linear perpetual trades:

```toml
version = 1

[interval]
start = 2026-10-27T00:00:00Z
end = 2026-10-28T00:00:00Z

[[requests]]
exchange = "bybit"
instrument_type = "perpetual"
market_category = "linear"
data_type = "trades"
scope = { kind = "instrument", identifier = "BTCUSDT" }
```

The interval includes its start and excludes its end. It selects whole overlapping archives, which can contain records outside the requested dates. See the [configuration reference](../../reference/configuration/normalization.md) for source selection and the older explicit archive-ID recipe format.

## 3. Validate the recipe

```bash
ft normalize validate my_dataset
```

Validation checks TOML syntax, required fields, and local recipe constraints. Use preparation to resolve registered archives and instrument metadata, and persisted preparation to check the batch with Rust.

<a id="prepare-and-check-the-batch"></a>

## 4. Preview preparation

```bash
ft normalize prepare my_dataset --testing --dry-run
```

Check the selected archives, job, task and stream counts, ranking resolution, and any input, specification, profile, or coverage diagnostics. A dry run showing `prepared` means Forge resolved the plan. The displayed artifact paths are prospective, and compiled batch validation happens during persisted preparation. A dry run can show missing metadata that persisted preparation will attempt to resolve. If an archive appears among the matches but is missing from the selected inputs, look for its local archive ID in the blockers. Nominal archive intervals describe file boundaries and leave event-level completeness unknown.

<a id="run-and-verify"></a>

## 5. Execute normalization

```bash
ft normalize execute my_dataset --testing
```

This resolves inputs, writes and validates the prepared batch, runs the Rust Engine, verifies committed output, and registers eligible primary files. Check the final execution, verification, and registration statuses. A run can commit Parquet and still need registration recovery before those files appear in the dataset list.

## 6. Inspect normalized datasets

```bash
ft datasets list --testing
ft datasets show DATASET_ID --testing
ft datasets verify DATASET_ID --testing
```

Use a registry primary-file ID from the list or the normalization result. Engine dataset IDs identify Engine output, publication IDs identify registered groups of files, and execution IDs identify retained attempts. See the [dataset guide](../inspection/datasets.md) for schema, row previews, and lineage.

## Optional advanced execution

Use [manual batch submission](../../reference/data-formats/prepared-normalization.md#manual-batch-submission) when preparation and execution need to happen separately. The [CLI reference](../../reference/cli/normalize.md) compares the execution modes.

<a id="recover-from-a-failure"></a>

## Troubleshooting

| Problem | First check |
| --- | --- |
| No selected inputs | Recipe scope, interval, and registered archive status. |
| Missing specification or incompatible profile | Applicability across the archive and the registered source interpretation. |
| Rust validation or execution failed | Preparation diagnostics or retained execution report. |
| Output committed but registration failed | Retained execution intent and [registration recovery](../../reference/cli/normalize.md#registration-and-recovery). |

Validation and dry runs leave metadata unchanged. Persisted preparation of a
request-based recipe resolves missing catalogue information for the selected
provider markets and checks the applicable specifications for the full
archive intervals. With `FINTHESIS_OFFLINE=1`, it can use local observations
only. A new archive can require additional evidence even for an instrument
you processed yesterday. External recordings retain the specification and
profile bound at registration.

In Studio’s testing registry, open **Normalize → Raw archives** and select
**Resolve missing specifications when adding archives** before adding fresh
copies to an exact selection. Binding an exact recipe records fingerprints.
If an existing pin disagrees with current evidence, review a new selection.

If preparation still lacks evidence, check the selected exchange, market
and symbol in the report. Restore provider access or [register a historical
specification](../catalogue/specifications.md) covering the missing interval.

If **Run** is blocked at preparation, open the retained report in **Run history**. It shows the matched and selected inputs, prepared job counts, and the archive-specific diagnostic. An Engine batch validation failure has its own stage.

## Next steps

Use registered primary files in [dataset inspection](../inspection/datasets.md) or [merge](../merge.md). See [runtime configuration](../../reference/configuration/normalization-runtime.md) for resource and integrity settings. See the [publication reference](../../reference/data-formats/publication-normalized.md) for manifests and integrity evidence.

For quote-currency valuation, first create an eligible [merge publication](../merge.md), then [convert it](../conversion.md).
