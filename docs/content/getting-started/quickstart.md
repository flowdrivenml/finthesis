# Quick Start

Build a merged Parquet publication from three UTC days of Bybit BTCUSDT linear perpetual trades and Level 2 order book updates. You need network access and free disk space. If you already have a publication, [open your data](../research/getting-started.md#preview-a-publication) directly.

<a id="1-install-marketforge"></a>

## 1. Install FinThesis

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

The [installer](installation.md) prepares the local registry. If Studio is running, leave it open and use a second terminal in the checkout. Use the **default registry** throughout. Testing has separate records, even when numeric IDs coincide.

You can start with an empty catalogue. The run requests missing Bybit metadata automatically. A separate `ft init` is unnecessary.

## 2. Run your first pipeline

Check the included [recipe](../examples/bybit/pipeline.toml) locally before downloading anything.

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

Validation checks only the recipe structure. Run the pipeline when you’re ready to contact Bybit and write managed files.

```bash
ft pipeline run bybit_quickstart
```

Forge requests October 27–29, 2026 UTC. The end boundary, midnight UTC on October 30, is exclusive. Runtime and storage depend on archive sizes, network availability and local hardware.

1. **Acquire.** Forge reuses suitable catalogue information or requests missing information for Bybit’s linear market. It discovers and downloads the required archives or verifies matching local copies.
2. **Normalize.** Forge checks the applicable specifications for the selected archives and their dependencies. The [evidence report](../development/metadata-resolution.md) distinguishes historical verification from inference based on catalogue observations. Without a published turnover ranking, preparation uses deterministic stream identity ordering.
3. **Merge.** The Engine combines compatible streams in Parquet. The Engine verifies the files. Forge registers the publication and its primary files in SQLite. This recipe ends at Merge.

On success, save the **Run ID** and **Merge registry publication** from the summary.

If a stage stops, [inspect the run](../workflows/inspection/runs.md) and check [pipeline troubleshooting](../workflows/pipeline.md#troubleshooting). Missing or conflicting specification evidence can block preparation. After resolving the blocker, use `ft pipeline resume RUN_ID` in the original checkout and registry. A completed acquisition retains its selection for reuse.

## 3. Explore your data

Replace `PUBLICATION_ID` with the numeric Merge registry publication ID. Confirm that the publication covers the requested market and contains trades and depth.

```bash
ft datasets show --publication-id PUBLICATION_ID
ft datasets streams --publication-id PUBLICATION_ID
```

Start or reopen [FinThesis Studio](../workflows/studio.md) from the same checkout.

```bash
ft studio
```

1. Check **Production** in the header and find the publication under **Datasets → Merged**. Select the BTCUSDT trade stream and [preview a few rows](../workflows/inspection/datasets.md).
2. Choose a time window and **Use in Research**. Select or create a project. A requested range alone cannot establish that every hour has observations.
3. Choose a [template](../research/templates.md) and [Python environment](../research/environments.md), then review the stream identity and interval. Open the notebook in [marimo](../research/marimo.md) or [JupyterLab](../research/notebooks.md). Run the setup cell to reopen the selected data.
