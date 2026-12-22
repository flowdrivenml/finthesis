# Historical pipeline

A pipeline downloads historical data, normalizes it and merges it into one timeline from a single recipe. Use it when you want a research-ready dataset without running each step yourself.

This guide processes one day of Bybit BTCUSDT linear perpetual trades. To run a ready-made example with trades and order book depth instead, follow the [Quick Start](../getting-started/quickstart.md).

If you only need downloaded files or separate normalized datasets, use [acquisition](acquisition/historical-data.md) or [normalization](normalization/index.md) on their own.

## Before you start

Start Studio from your FinThesis checkout.

```bash
ft studio
```

Studio opens the production registry, the local database that records your files. You need the [standard installation](../getting-started/installation.md), an internet connection and free disk space for downloads and processed files.

## 1. Create a recipe

1. Open **Workflows** and select **Pipeline**.
2. Select **New recipe**.
3. In **New recipe name**, enter `my_pipeline`.

## 2. Choose your instrument and day

The new recipe already lists **BTCUSDT** on Bybit, **Linear** **Perpetual**, with **Trades** enabled and **Depth** disabled. Leave the instrument as it is.

Under **Historical period**, set **End (exclusive)** first, to 28 October 2026 at 00:00:00. Then set **Start** to 27 October 2026 at 00:00:00. Both are UTC. The start is included and the end is excluded.

## 3. Save and check the recipe

Select **Save recipe** and wait for **Saved**. Then select **Plan**.

**Plan** reads what you already hold and shows which work is still pending. It downloads nothing. Archives that have not been discovered yet appear as later work.

## 4. Run the pipeline

> [!WARNING]
> **Run** starts downloading and processing immediately, without asking you to confirm. Check the dates and data types first. Order book depth and long periods need much more time and disk space.

If you open the **Normalize** stage card, leave **Run full pipeline** selected. Then select **Run**.

The stages run in order.

| Stage | What you get |
| --- | --- |
| Acquire | The original Bybit archive, saved and registered |
| Normalize | A Parquet dataset in the common format |
| Merge | One registered timeline built from the normalized files |
| Convert | Target-currency values, only if you added conversion |

Each stage shows its state at the top of the page. Progress appears on the **Output** tab. The run succeeded when the state reads **Complete**.

## 5. Inspect the result

Open **Datasets**. **Merged** is the default view. Select your BTCUSDT publication, then use **Preview**, **Schema** and **Integrity**.

The individual normalized files are under **Normalized**, and the original archive is under **Storage**.

## What next?

[Inspect your dataset](inspection/datasets.md) and use it in your research. To see how each stage can also run alone, try the [Workflow Explorer](explorer.md).

## If something goes wrong

| What you see | Likely cause | What to do |
| --- | --- | --- |
| **Run** is disabled | The recipe is not saved, or another operation is running. | Save it, or wait. |
| Stopped at Acquire | A file or provider request failed. | Read the run report, fix the cause and resume. |
| Blocked at Normalize | A specification or profile is missing for an archive. | See [troubleshooting](#troubleshooting). |
| Published but not registered | Registration did not finish. | Resume the run. It registers the existing output. |

To continue a stopped run, select **Runs**, open the run, and under **Recovery** select **Resume**. Completed downloads are kept.

## How the pipeline works

```flow
pipeline
```

This sequence belongs to the pipeline. The individual workflows do not require it.

<a id="recipe"></a>

## Recipe options

**More data.** Select **Add instruments** to add markets, or enable **Depth**.

**Conversion.** Open the **Convert** stage card and select **Add conversion** to choose a target currency and reference policy. **Remove conversion** returns the recipe to a merged result. Converted output currently requires Linux.

**Stop before processing.** Open the **Normalize** stage card and choose **Stop after normalization preparation**. You can then inspect the planned jobs and resume.

Save named recipes under `data/.config/workflows/data_engineering/pipeline/`. The version 2 recipe uses
the acquisition request schema and one half-open UTC interval `[start, end)`.
Use the existing scopes and feed options for each exchange. Forge resolves
archive, instrument, job, dataset, and registry identities.

Omitting the `[normalize]` or `[merge]` settings table keeps the corresponding stage and uses its defaults. Normalization defaults to turnover
ranking. Merge accepts `causal` and `chronological`. When omitted, the existing
merge planner picks the ordering required by the selected inputs. It derives
trade, depth, or mixed processing from registered files.

An optional `[convert]` table takes a target quote and conversion policy. The
pipeline uses the exact merge registered by the preceding stage. Install the
managed converter with `ft engine build convert` and configure its base runtime
before running this stage. See [pipeline recipe options](../reference/configuration/pipeline.md#optional-conversion)
and [reference-trade requirements](../concepts/conversion.md#how-references-become-eligible).

The default in version 2 is automatic reference selection. Planning shows the
configured policy. Once Merge registers the source, Conversion discovers trade
streams in that exact publication and retains the selection, ranking evidence,
and Rust validation in the preparation report. An explicit
`convert.reference_stream_ids` array overrides automatic selection. Version 1
recipes keep their existing defaults.

The run checks the requested instruments and interval against the selected
registry. It reuses applicable local metadata and requests missing catalogue
information only from the relevant provider markets. A provider may return its
entire market. After acquisition, Forge resolves historical evidence for the
selected managed copies and checks each full archive interval. A current tick
size used under the inference policy remains labelled as inferred.

Set `FINTHESIS_OFFLINE=1` before starting the process to prevent provider
requests. The run can reuse retained listings, verified copies and local
observations. Missing required inputs still block processing. Local metadata
resolution can write evidence in offline mode.

Forge runs processing stages sequentially to preserve their configured engine
budgets. Acquisition uses the usual HTTP concurrency and source rate limits.
Preparation and validation are distinct phases. A processing stage completes
only once Forge records the required Engine evidence. Normalization and Merge register their publications. Conversion indexes a verified output reference. This can come from a new execution or [verified reuse](../reference/cli/merge.md#completed-work-reuse). Archive discovery, nominal archive intervals, verified
local files, and observed event extents describe different evidence.

Acquisition passes its exact verified local archive IDs, paths, checksums, and
source revision evidence to normalization. Normalization keeps its existing
coverage and readiness checks, and uses only those inputs. After normalization
registers every required publication, merge takes the exact registered
primary-file dataset IDs in that receipt. Engine job and publication IDs stay
distinct from registry publication and primary-file IDs.

## Inspect a preparation and resume

```bash
ft pipeline run my_pipeline --stop-after normalize.prepare
```

This stops with validated normalization jobs before execution. The command
prints the retained run ID and the resume command.

```bash
set -o pipefail
ft pipeline status RUN_ID
ft --json pipeline status RUN_ID
```

```bash
ft pipeline resume RUN_ID
```

Resume uses the original workspace, storage root and registry. It
checks retained TOML, settings, profile and executable hashes, prepared jobs,
and acquisition evidence. Retained jobs preserve the ranking and stream
ordering selected during preparation. Completed acquisition scans and verified
archives from an interrupted acquisition are retained. A request whose
discovery never finished may still need discovery. Changed or missing pinned
inputs require investigation. A new selection belongs to a fresh run.

If processing committed a valid publication but registration failed, resume
verifies that publication and retries registration through the existing
registration service. It keeps failed attempts and any published outputs. A
processing retry allocates fresh output identities. A fresh pipeline run also
allocates fresh outputs and may reuse verified raw archives.

For a reused merge, keep both the requested submission and the original
execution intent. Resume checks the requested job against its preparation
and verifies the existing publication again. If a previously registered
merge disappears, resume stops. Investigate the missing publication
before starting any new processing.

## Progress and reports

In an interactive terminal, add `--tui` to `ft pipeline run` or `ft pipeline resume` to watch the [native execution monitor](../reference/cli/engine.md#native-execution-monitor). It follows normalization, merge and conversion as they execute. A resumed run can skip already completed stages. Leave off the flag when stopping at preparation, redirecting output or using `--json`.

Press Ctrl+C to request cancellation in the CLI. Forge uses the retained result to
decide whether the work completed. If the outcome is uncertain, the pipeline
stops and retains its evidence for reconciliation. Resume the same run to
verify a prior commit before starting more processing.

```bash
ft runs show RUN_ID
ft runs report RUN_ID
```

The parent report lists stage outcomes and relevant publication references.
Acquisition counts during discovery can be provisional. Detailed Engine
diagnostics can be retained with the attempt. Use the run report to find the failed stage and its evidence.

Run artifacts live under `<storage>/runs/<run-id>/`. Start with `report.json`
and `events.jsonl`. The run also retains `submitted.toml`,
`resolved-plan.json`, frozen engines, and historical settings and profiles.
`steps/` links execution attempts and stores the exact acquisition selection.
The report points to the existing child preparation, execution, verification,
and registration receipts. Each engine attempt retains separate diagnostic
logs and its structured result when available.

Read the reported child error before retrying. Build missing managed engines,
verify access to the selected registry, and supply missing catalogue or profile
evidence as indicated. Preserve existing outputs and staging when inspecting
interrupted attempts. Use a fresh run when the recipe, data selection, or
interpretation needs to change.

To inspect an indexed conversion result, follow [Conversion output inspection](conversion.md#6-inspect-the-result).

## Data flow and identities

Conversion binds the exact merge from this run using its registry and Engine
publication IDs, registry UUID, committed interval, and retained fingerprints.
The [four-stage Bybit example](../reference/configuration/pipeline.md#four-stage-bybit-spot-recipe)
requests BTCUSDT trades and depth plus BTCUSDC trades. It demonstrates identity
valuation and a possible USDC → BTC → USDT path. Reference availability is
evaluated against the causal timeline during conversion.

## Processing and execution history

Run and status output show the retained processing result and the execution
index separately. A stage can publish verified output before a failure updating
run history. Forge retains the terminal outcome before finalizing its original
SQLite attempt. The outcome includes the attempt, run, registry, resource
identities and a fingerprinted report snapshot. Acquisition has its own
logical child run. Processing stages link their retained Engine executions and
prepared artifacts, even when they have no separate logical child run.

Inspect a run and its outputs using the IDs printed in its summary. The reconciliation commands further down write to run history, so these examples use the testing registry.

```bash
ft runs list --testing --operation pipeline
ft runs show RUN_ID --testing
ft runs report RUN_ID --testing
ft datasets list --testing --operation merge --view publications
ft datasets list --testing --operation convert --view publications
ft datasets show --publication-id MERGED_PUBLICATION_ID --testing
ft datasets show --output-ref CONVERTED_OUTPUT_REF --testing
```

If processing is complete and the run-history index needs reconciliation,
preview the exact retained attempt, then apply that selection. Verify the
same attempt in `runs show`. Repeated apply reports that the attempt is
already reconciled. This operation never starts an Engine or rewrites outputs.

```bash
ft runs reconcile --run-id RUN_ID --testing
ft runs reconcile --run-id RUN_ID --testing --apply
ft runs show RUN_ID --testing
```

The selected registry needs current Forge schema migrations to index
four-stage resources. Installation or database administrators can check
`ft database status --testing` before applying pending testing migrations.
[Execution and recovery concepts](../concepts/execution.mdx)

## Troubleshooting

If acquisition completed and normalization is blocked, open **Run history → Report**.
**Market catalogue** identifies reused, fetched and unresolved scopes.
**Historical specifications** identifies the evidence selected for each
instrument. Check the original registry before retrying. The instrument
namespace in a file is a stable identity shared across installations. The
registry UUID and environment in the report identify where the run belongs.

Restore provider access or [declare applicable historical evidence](catalogue/specifications.md)
when the instrument or interval remains unresolved. Resume the original run
to recheck prerequisites against its retained archive selection. Completed
acquisition stays complete. For an explicit [market refresh](../reference/cli/maintenance.md#initialize-one-market)
of the Quick Start scope, use `ft init --exchange bybit --market linear --symbol BTCUSDT --missing`
and add `--testing` for a testing run.

| Observation | What to inspect or do |
| --- | --- |
| TOML invalid or provider rejects a request | Run `pipeline validate` and compare with `acquisition sources`. Fix the scope or feed declaration before starting |
| No registered raw evidence | `pipeline plan` reports recorded local evidence. Discovery and physical readiness are checked in Acquisition |
| Missing profile or historical specification | Inspect normalization preparation diagnostics, the installed profile catalogue and the instrument’s applicable historical specification |
| Missing or incompatible Engine | Check `engine status` and `engine runtime pipeline`. Conversion also requires `engine runtime convert` |
| Merge selection blocked | Inspect the exact upstream file IDs and their publication membership in the normalization receipt. Resolve missing evidence before changing the request |
| Missing reference stream or stale price | Inspect the merged streams and reference decisions in preparation. Confirm the trade stream ID, route, causal eligibility and maximum age |
| Stopped at normalization preparation | Resume the retained run to execute the pinned batch |
| Normalization or Merge published, registration pending | Resume so the stage can verify the preserved commit and retry registration |
| Conversion committed, indexing pending | Resume with the retained converter job and outputs. Forge uses its verification and work-index recovery path. Inspect the report if recovery remains blocked |
| Run interrupted | Inspect the retained stage outcome. Resume the same run if the pins and registry identity still match |
| Stdout is piped or redirected | The human summary uses the shared theme with plain output under automatic color detection. The CLI regression suite covers the former missing-style failure |
| Processing complete, index incomplete | Inspect the retained result and reconcile the exact run. Preserve the output and attempt evidence |

<a id="inspect-and-run"></a>

## Do it manually with TOML

Use this to script the pipeline or keep the recipe under version control. The commands use the production registry. Add `--testing` to every `plan`, `run`, `resume`, `runs` and `datasets` command to use testing.

You need the standard installation, an internet connection and free disk space. The installer builds the Engines. For a manual installation, build them first with `ft engine build normalize` and `ft engine build merge`.

### Create the recipe file

```bash
ft pipeline new my_pipeline
```

The file is created under `data/.config/workflows/data_engineering/pipeline/`. Replace its contents with this complete recipe.

```toml
version = 2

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

A fuller example is the [four-stage recipe](../reference/configuration/pipeline.md#four-stage-bybit-spot-recipe). See the [recipe reference](../reference/configuration/pipeline.md) for every field.

### Validate, plan and run

```bash
ft pipeline validate my_pipeline
ft pipeline plan my_pipeline
ft pipeline run my_pipeline
```

> [!WARNING]
> `run` downloads and processes immediately.

### Check the result

Use the run ID printed by the command.

```bash
ft pipeline status RUN_ID
ft runs report RUN_ID
ft datasets list --operation merge --view publications
```
