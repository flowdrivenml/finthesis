# Quick Start

Build a merged Parquet dataset from three UTC days of Bybit BTCUSDT linear perpetual trades and Level 2 order book updates. You finish with data you can preview and open in a notebook.

If you already have a dataset, [open your data](../research/getting-started.md#preview-a-publication) directly.

## Before you start

You need network access and free disk space. Order book archives are large, and FinThesis does not check free space before downloading.

<a id="1-install-marketforge"></a>

## 1. Install FinThesis

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

The [installer](installation.md) prepares the local registry and opens Studio on a desktop. Later, start or reopen it from the checkout with `ft studio`.

## 2. Run your first pipeline

1. On **Home**, select **Review the Bybit recipe**. It opens `bybit_quickstart` under **Workflows → Pipeline**.
2. Check the period. It covers 27 to 30 October 2026, with the end excluded.
3. Select **Validate**. This checks the recipe without downloading anything.

> [!WARNING]
> **Run** starts downloading and processing immediately, without asking you to confirm.

4. Select **Run** and follow the progress on the **Output** tab.

The pipeline runs these stages.

1. **Acquire.** Forge reuses suitable catalogue information or requests missing information for Bybit’s linear market. It discovers and downloads the required archives or verifies matching local copies.
2. **Normalize.** Forge checks the applicable specifications for the selected archives and their dependencies. The [evidence report](../development/metadata-resolution.md) distinguishes historical verification from inference based on catalogue observations. Without a published turnover ranking, preparation uses deterministic stream identity ordering.
3. **Merge.** The Engine combines compatible streams in Parquet. The Engine verifies the files. Forge registers the publication and its primary files in SQLite. This recipe ends at Merge.

You can start with an empty catalogue. The run requests missing Bybit metadata itself. Runtime and storage depend on archive sizes, your network and your hardware.

The run succeeded when the state reads **Complete**.

## 3. Explore your data

1. Check **Production** in the header.
2. Open **Datasets**. **Merged** is the default view.
3. Select your BTCUSDT publication and choose the trades stream under **Selected stream**.
4. Open **Preview** to look at a few rows.
5. Select **Use in Research** to create a notebook. The [Studio guide](../workflows/studio.md#select-one-interval) walks through the time range and notebook choices.

## What next?

[Choose a notebook template](../research/templates.md), or run each stage yourself, starting with [acquisition](../workflows/acquisition/historical-data.md).

## If something goes wrong

| What you see | Likely cause | What to do |
| --- | --- | --- |
| **Run** is disabled | Another operation is running. | Wait for it to finish. |
| A stage stops or is blocked | A download failed, or specification evidence is missing or conflicting. | Read the report to [inspect the run](../workflows/inspection/runs.md), and check [pipeline troubleshooting](../workflows/pipeline.md#troubleshooting). |

After fixing the cause, select **Runs**, open the run and select **Resume** under **Recovery**. Completed downloads are kept.

## Do it manually with TOML

The recipe is [pipeline.toml](../examples/bybit/pipeline.toml). It is already available under the name `bybit_quickstart`. Run these commands from your checkout. They use the default registry.

Check the recipe locally.

```bash
ft pipeline validate bybit_quickstart
```

The validation command reports the following stages for the bundled recipe.

```output
Stage         State   Duration Result
Acquisition   ENABLED —        2 acquisition requests
Normalization ENABLED —        Ranking policy turnover
Merge         ENABLED —        Timeline selected from inputs
```

Then run it.

```bash
ft pipeline run bybit_quickstart
```

> [!WARNING]
> This contacts Bybit and writes files immediately.

Save the **Run ID** and **Merge registry publication** from the summary. To continue a stopped run, use `ft pipeline resume RUN_ID` in the same checkout and registry.

Replace `PUBLICATION_ID` with the Merge registry publication ID to inspect the result.

```bash
ft datasets show --publication-id PUBLICATION_ID
ft datasets streams --publication-id PUBLICATION_ID
```
