<a id="normalize-registered-data"></a>

# Normalize historical data

Exchanges describe trades and order book updates in different formats. Normalization turns a downloaded or registered archive into a Parquet dataset with a consistent format, which you can inspect and use in your research.

This guide uses one day of Bybit BTCUSDT linear perpetual trades.

<a id="select-the-raw-inputs"></a>
<a id="1-check-prerequisites"></a>

## Before you start

Start Studio from your FinThesis checkout.

```bash
ft studio
```

Studio opens the production registry, the local database that records your files. This guide uses it throughout.

Open **Datasets**, select **Raw**, and look for Bybit BTCUSDT linear perpetual trades covering 27 October 2026. A file that is only on disk, or registered in the testing registry, will not be found.

If the archive is missing, download it first. Open **Workflows**, select **Acquisition**, then **New recipe**. Keep the prefilled BTCUSDT trades, set the dates as in [step 2](#2-choose-your-instrument-and-day), name and save the recipe, and select **Run**. This contacts Bybit and writes the archive to your data directory. See [Acquire historical archives](../acquisition/historical-data.md) for details.

The [standard installation](../../getting-started/installation.md) already includes the normalization Engine and the Bybit format profile.

## 1. Create a recipe

A recipe is the saved list of what to process.

1. Open **Workflows** and select **Normalize**.
2. Select **New recipe**.
3. In **New recipe name**, enter `my_dataset`. Use another name if you already have that recipe.

## 2. Choose your instrument and day

The new recipe already lists **BTCUSDT** on Bybit, **Linear** **Perpetual**, with **Trades** enabled and **Depth** disabled. Leave the instrument as it is.

Under **Historical period**, enter these UTC values. Set the end first: the period must stay valid after each field, and a start later than the current end is rejected.

1. Set **End (exclusive)** to 28 October 2026 at 00:00:00.
2. Set **Start** to 27 October 2026 at 00:00:00.

The duration should read one day. The start is included and the end is excluded.

FinThesis processes whole archives. If an archive covers more time than you request, its other records are processed too.

## 3. Save the recipe

Select **Save recipe** and wait for the status **Saved**. Studio runs only the saved version, so save again after any change.

If you see **Save failed** or **Configuration conflict**, the recipe was not updated. See [troubleshooting](#if-something-goes-wrong).

<a id="prepare-and-check-the-batch"></a>
<a id="3-validate-the-recipe"></a>
<a id="4-preview-preparation"></a>

## 4. Check what will be processed

Read the **Execution preview**. It should show BTCUSDT, 27 to 28 October, one day, and one trades request. Its archive count is an estimate from the dates, not a list of the files found.

Leave **Dry run · Prepare only** unchecked and select **Prepare**. FinThesis matches your registered archives to the recipe, saves a report, and checks the planned job with the Engine. It may contact Bybit for missing instrument information.

Look for the state **Prepared**. **Partial** here means something is blocking the plan, so [read the report](#if-something-goes-wrong) before continuing. Preparation does not process the data, and it cannot guarantee that processing will succeed.

<a id="run-and-verify"></a>
<a id="5-execute-normalization"></a>

## 5. Run normalization

> [!WARNING]
> **Run** starts immediately, without asking you to confirm. Check the dates and data types first. **Dry run · Prepare only** affects **Prepare** and does not turn **Run** into a simulation.

Leave **Allow partial registration · Run** unchecked and select **Run**. FinThesis prepares the inputs again, processes them, verifies the output, and registers the files. Registration is what makes them appear in your datasets.

Progress appears on the **Output** tab below the buttons. When the state reads **Complete**, open **Summary** and check for `verification: verified` and `registration: registered`.

If FinThesis already holds a verified result for the same work, it can reuse it instead of processing the archive again.

<a id="6-inspect-normalized-datasets"></a>

## 6. Inspect the result

1. Open **Datasets** and select **Normalized**. The page opens on **Merged** by default.
2. Select your BTCUSDT trades dataset.
3. Open **Preview** to see rows and **Schema** to see the columns.
4. Open **Integrity** and select **Verify file**.

**Verify file** confirms that the selected file and its manifest, the publication's inventory, match their recorded checksums. It cannot tell you whether the exchange supplied every trade.

<a id="next-steps"></a>

## What next?

[Inspect your dataset further](../inspection/datasets.md), including its schema and lineage, then use it in your research.

To go further:

- [Follow one CSV trade](../../concepts/normalization.md#read-one-trade) from its source fields to a normalized record.
- [Test a missing update and change the permitted loss](../explorer.md#inspect-normalize) in the Explorer, without changing your settings.
- [Merge datasets](../merge.md) to combine compatible streams. Quote currency [conversion](../conversion.md) works on an eligible merge publication.

<a id="recover-from-a-failure"></a>
<a id="troubleshooting"></a>

## If something goes wrong

| What you see | Likely cause | What to do |
| --- | --- | --- |
| **Prepare** and **Run** are disabled | The recipe is not saved, or another operation is running. | Save the recipe, or wait for the other operation. |
| **Save failed** | Studio could not write the recipe. Your draft is kept. | Resolve the message shown, then select **Save recipe** again. |
| **Configuration conflict** | The saved recipe changed elsewhere. | Copy any edits you need. Select **Refresh**, then **Discard**, and review the saved version. |
| **Partial** after Prepare, or **Blocked** after Run | An input, instrument specification or profile did not pass preparation. | Read the retained report, described below. |
| No archives selected | No eligible registered archive matches the recipe. | Check the instrument and dates, and look under **Datasets → Raw**. |
| **Failed** after processing started | The Engine or output verification reported an error. | Open the **Errors** tab and the run report. |
| Output committed but not registered | Registration did not finish. | Recover registration, described below. Do not rerun first. |

### Read the preparation report

Select **Runs** on the Workflows page. Under **Registry history**, open the run. The report shows which archives matched, which were selected, and why any were rejected. An Engine batch validation failure appears as its own stage.

For a missing specification, check the exchange, market and symbol named in the report. Restore access to the exchange, or [register a historical specification](../catalogue/specifications.md) that covers the missing period. For a missing or incompatible profile, see [profile troubleshooting](profile-troubleshooting.md).

### Recover registration

The output files can be complete even when registration fails.

1. Select **Runs** and open the failed run.
2. Check that its output passed verification.
3. Under **Recovery**, select **Register**.

This checks the saved execution record and registers the existing output without processing the archive again. Studio also shows **Recovery** for runs that stopped before processing. Those have nothing to register, so fix the cause and run the recipe again.

By default, if any job fails, FinThesis registers none of the batch automatically, even jobs that succeeded. See [partial results](../../reference/cli/normalize.md#execution-status-and-partial-results) before changing this.

## How normalization works

| Item | What it is |
| --- | --- |
| Raw archive | The original bytes you downloaded or registered. Normalization leaves them unchanged. |
| Normalization profile | The description of a source format: timestamps, fields, and trade or order book operations. |
| Recipe | Your choice of inputs and time period. |
| Normalized dataset | Parquet files with the information needed to inspect them and use them later. |

### When FinThesis contacts the exchange

**Prepare** and **Run** resolve missing market information for recipes that select markets and dates. They check that instrument specifications cover each selected archive's full period. A new archive can need new information even if you processed the same instrument yesterday.

To use only information you already hold, set the environment variable `FINTHESIS_OFFLINE=1` before starting. Recordings you registered yourself keep the specification and profile chosen at registration.

Validation and dry runs leave your registry unchanged. A dry run writes no preparation report and fetches nothing. It can therefore report missing information that a normal **Prepare** would find.

<a id="optional-advanced-execution"></a>

## Advanced options

**More instruments.** Select **Add instruments** to add other markets or exchanges. You can enable trades, depth or both. Each selection needs its own registered archives and a matching profile.

**Order book depth.** Enable **Depth** for an instrument after acquiring its depth archives. Depth files and processing can be much larger than trades.

**Reuse a download recipe.** Select **From recipe**, choose a saved acquisition recipe, then **Replace draft from recipe**. The copy is independent. Review and save it.

**Choose exact archives.** This is available only in the testing registry, started with `ft studio --testing`. Select **Raw archives**. Turn on **Resolve missing specifications when adding archives** if new copies need it. The recipe records a fingerprint of each selection. If that no longer matches the current information, review a new selection.

**Separate preparation and execution.** A successful **Prepare** run can be executed later from **Runs**. From the terminal, see [manual batch submission](../../reference/data-formats/prepared-normalization.md#manual-batch-submission).

**Resources and integrity rules.** See [runtime configuration](../../reference/configuration/normalization-runtime.md). The [publication reference](../../reference/data-formats/publication-normalized.md) describes manifests and integrity records.

## Do it manually with TOML

Use this to automate normalization or keep the recipe under version control. The commands use the production registry. To use testing, add `--testing` to every `download`, `prepare`, `execute`, `register`, `storage` and `datasets` command.

### Before you run the commands

You need a registered Bybit BTCUSDT linear perpetual trades archive for 27 October 2026. Check for it from your FinThesis checkout.

```bash
ft storage list --exchange bybit --instrument BTCUSDT --data-type trades
ft engine status
```

If the archive is missing, [acquire it](../acquisition/historical-data.md) for that period, or [register your own data](../acquisition/external-data.md).

### Create the recipe file

```bash
ft normalize new my_dataset
```

This creates `data/.config/workflows/data_engineering/normalization/my_dataset.toml`, opens it in your editor and checks its structure when you exit. It will not overwrite a recipe. If you created `my_dataset` in Studio, run `ft normalize edit my_dataset` instead.

<a id="2-create-a-normalization-recipe"></a>

Replace the contents with this complete recipe.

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

`interval` includes its start and excludes its end. It selects whole overlapping archives. Each `[[requests]]` block selects one market and data type. See the [recipe reference](../../reference/configuration/normalization.md) for every field, including the older format that lists archive IDs.

To start from a saved acquisition recipe instead, use `ft normalize new my_dataset --from-acquisition SOURCE`, replacing `SOURCE` with its name. Later changes to either recipe do not affect the other.

### Validate and preview

```bash
ft normalize validate my_dataset
ft normalize prepare my_dataset --dry-run
```

Validation checks TOML syntax, required fields and local rules. It does not look for archives.

The dry run resolves the plan. Check the selected archives, job, task and stream counts, ranking, and any input, specification, profile or coverage messages. `prepared` means the plan resolved. Its file paths are not created, and the Engine has not checked the batch. If a matched archive is missing from the selected inputs, find its local archive ID in the blockers. Archive dates describe file boundaries, not whether every event is present.

### Run it

```bash
ft normalize execute my_dataset
```

> [!WARNING]
> This starts processing immediately. It prepares the inputs, runs the Engine, verifies the output and registers it.

Check the final execution, verification and registration results. If registration failed after the output was committed, use `ft normalize register` with the `execution-intent.json` path shown in the result. See [registration and recovery](../../reference/cli/normalize.md#registration-and-recovery).

### Inspect the dataset

```bash
ft datasets list --operation normalize --status complete --view files
```

Copy the primary-file ID of your dataset and use it in place of `DATASET_ID`.

```bash
ft datasets show DATASET_ID
ft datasets verify DATASET_ID
```

FinThesis uses several IDs. A primary-file ID identifies one registered file, which is what these commands take. An Engine dataset ID identifies Engine output, a publication ID identifies a registered group of files, and an execution ID identifies one attempt. See the [dataset guide](../inspection/datasets.md) and the [command reference](../../reference/cli/normalize.md).
