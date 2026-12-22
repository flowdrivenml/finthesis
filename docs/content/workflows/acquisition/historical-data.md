# Acquire historical archives

Exchanges publish past trades and order book updates as archive files. Acquisition downloads the files you choose, keeps their original bytes and records where they are, so you can normalize them and reuse them later.

This guide downloads one day of Bybit BTCUSDT linear perpetual trades.

## Before you start

Start Studio from your FinThesis checkout.

```bash
ft studio
```

Studio opens the production registry, the local database that records your files. You need the [standard installation](../../getting-started/installation.md), an internet connection and free disk space. **Storage** shows the space available on your data volume when it lists archives.

## 1. Create a recipe

A recipe is the saved list of what to download.

1. Open **Workflows** and select **Acquisition**.
2. Select **New recipe**.
3. In **New recipe name**, enter `my_acquisition`. Use another name if you already have that recipe.

## 2. Choose your instrument and day

The new recipe already lists **BTCUSDT** on Bybit, **Linear** **Perpetual**, with **Trades** enabled and **Depth** disabled. Leave the instrument as it is.

Under **Historical period**, enter these UTC values. Set the end first: a start later than the current end is rejected.

1. Set **End (exclusive)** to 28 October 2026 at 00:00:00.
2. Set **Start** to 27 October 2026 at 00:00:00.

The duration should read one day. The start is included and the end is excluded.

## 3. Save the recipe

Select **Save recipe** and wait for the status **Saved**. Studio runs only the saved version.

<a id="2-validate"></a>
<a id="3-discover-archives"></a>

## 4. Check which archives exist

Select **Map**. FinThesis asks Bybit which files cover your day, without downloading them.

On the **Output** tab, look for **Archives discovered**. If it is zero, check the dates and instrument before continuing. The count under **Execution preview** is only an estimate from the dates. **Map** reports what was actually found.

<a id="4-download"></a>

## 5. Download

> [!WARNING]
> **Run** starts downloading immediately, without asking you to confirm. Check the dates and data types first. Long periods and order book depth can use a great deal of disk space, and FinThesis does not check free space for you.

Select **Run**. FinThesis downloads whole archives that overlap your period, checks each file, and registers it. A file can therefore contain records outside your dates.

The **Output** tab counts **Downloaded**, **Reused**, **Failed** and **Remaining**. A file is reused when a verified copy of the same revision is already there.

The download succeeded when the state reads **Complete**, **Failed** is zero, and at least one file was downloaded or reused.

> [!IMPORTANT]
> **Complete** alone does not mean you have data. A run that finds no archives also completes.

<a id="5-inspect"></a>

## 6. Confirm the files

1. Open **Storage**.
2. Find the BTCUSDT trades archive for 27 October. Note its state and interval.
3. Select the archive, then **Review verification**.
4. Select **Confirm verify**.

Verification reads the local file, compares it with its recorded size and checksum, and updates its registry record. It cannot tell you whether the exchange published every trade. The listed interval describes the file's boundaries, not the events inside it.

<a id="next-step"></a>

## What next?

[Normalize this archive](../normalization/index.md) into a dataset you can inspect. Use the same instrument and day.

You can also [check archive reuse](../explorer.md#inspect-acquire) in the Explorer: see what happens when a file's size matches but its checksum differs.

<a id="troubleshooting"></a>

## If something goes wrong

| What you see | Likely cause | What to do |
| --- | --- | --- |
| **Map** and **Run** are disabled | The recipe is not saved, or another operation is running. | Save the recipe, or wait for the other operation. |
| No archives discovered | The symbol, market or dates have no published files, or an earlier empty result is still cached. | Check them, then turn on **Refresh provider metadata** and **Map** again. |
| Unsupported request | The exchange, market and data type combination is not available. | Check the [supported sources](../../reference/acquisition-sources.md). |
| **Failed** run or files | A discovery, network or file check failed. | Open the **Errors** tab, fix the cause, then **Run** again. |
| Rate limit or network errors | The exchange is refusing or dropping requests. | Wait, then retry with a lower **Requests per second**. |
| Invalid recipe | A field or interval is wrong. | Read the message, or see [common validation errors](../../reference/configuration/acquisition.md#common-validation-errors). |

Running again keeps the files already verified. A file that was only partly transferred starts again from the beginning.

To stop a download, select **Cancel**, then **Confirm cancel**. For interrupted or damaged copies, see [recover partial or failed runs](managing-acquisitions.md#recover-partial-or-failed-runs).

## How acquisition works

```flow
acquisition
```

| Step | What happens to your data |
| --- | --- |
| Map | Archive names and intervals are recorded. No files are downloaded. |
| Download | Original bytes are saved under `raw/` in your data directory and registered. |
| Later discovery | A changed provider revision is saved as a separate copy. |

Successful discovery results, including empty ones, are reused for six hours. A file on disk is not eligible for managed processing until the registry records it. See [managing acquisitions](managing-acquisitions.md) for archive identity and cache rules.

<a id="optional-operations"></a>

## Advanced options

**More instruments.** Select **Add instruments** or **Paste symbols**. All requests share one period unless a request has its own dates. Each extra instrument or data type adds downloads.

**Order book depth.** Enable **Depth** for an instrument. Depth archives can be much larger than trades.

**Family and base coin scopes.** Some sources select a whole product family or base coin. Studio's instrument picker adds individual instruments, so write these recipes [in TOML](../../reference/configuration/acquisition.md).

**Plan from cache.** After **Map**, select **Plan** to see which files you already hold. It contacts no one. Turn on **Verify local archives** to check them too. **Result limit** sets how many are sampled.

**Refresh discovery.** Turn on **Refresh provider metadata** to ask the exchange again instead of using a cached result.

**Your own files.** To register recordings or purchased data, see [external data](external-data.md).

## Do it manually with TOML

Use this to script downloads or keep the recipe under version control. The commands use the production registry. To use testing, add `--testing` to `map`, `download` and every `storage` command.

You need the standard installation, an internet connection and free disk space. Run the commands from your FinThesis checkout.

### Create the recipe file

```bash
ft acquisition new my_acquisition
ft acquisition edit my_acquisition
```

`new` creates `data/.config/workflows/data_engineering/acquisition/my_acquisition.toml` and will not overwrite an existing recipe. `edit` opens it in your editor and checks its structure when you exit.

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

The interval includes its start and excludes its end. Every request shares it. Each `[[requests]]` block names an exchange, instrument type, market category, data type and archive scope. Use `ft acquisition sources` to list the combinations available, and the [configuration reference](../../reference/configuration/acquisition.md) for every field.

### Validate and discover

```bash
ft acquisition validate my_acquisition
ft acquisition map my_acquisition
```

Validation checks fields, types and interval order. A valid recipe can still name an unsupported source or a day with no files. `map` records what exists without downloading. An empty result is a successful search.

### Download

```bash
ft acquisition download my_acquisition
```

> [!WARNING]
> This downloads real files immediately. `download` also discovers archives if needed.

### Confirm the files

```bash
ft storage list --exchange bybit --instrument BTCUSDT --data-type trades
```

Copy the local ID of the archive and use it in place of `LOCAL_ID`.

```bash
ft storage show LOCAL_ID
ft storage verify --archive LOCAL_ID
```

To read what a run did, find its run ID and open the report.

```bash
ft runs list --operation acquisition --limit 10
ft runs report RUN_ID
```

### Useful options

| Goal | Command or option |
| --- | --- |
| Inspect cached discovery | `ft acquisition plan my_acquisition --cache-only` |
| Hash a bounded sample of local files | Add `--verify-local` to the plan. |
| Check discovery again | Add `--refresh` to `map` or `download`. |
| Lower request pacing | Add `--requests-per-second 0.5` to `map` or `download`. |
| Get machine-readable results | Put `--json` before `acquisition`. Add `--silent` to hide progress. |
