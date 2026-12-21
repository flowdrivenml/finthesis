# Quick Start

Build a merged Parquet publication from three UTC days of Bybit BTCUSDT linear perpetual trades and Level 2 order book updates. You need network access and free disk space. To explore the reader without downloading archives, [try synthetic data](../research/notebooks.md#try-synthetic-data).

<a id="1-install-marketforge"></a>

## 1. Install FinThesis

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

Continue after installation and market initialization succeed. See the [installation guide](installation.md) for supported platforms and setup.

Stay in the checkout and use the **default registry** throughout. The testing registry has separate records, even when numeric IDs coincide.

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

Validation checks the recipe structure. The run contacts the provider and writes managed files.

```bash
ft pipeline run bybit_quickstart
```

Forge requests October 27–29, 2026 UTC. The end boundary, midnight UTC on October 30, is exclusive. Runtime and storage depend on archive sizes, network availability and local hardware.

On success, save the **Run ID** and **Merge registry publication** from the summary. Merge is the final stage. Conversion is optional and absent from this recipe. The event data lives in Parquet files. SQLite records the publication and its primary files. If processing stops, [inspect the run](../workflows/inspection/runs.md) and check [pipeline troubleshooting](../workflows/pipeline.md#troubleshooting) before retrying.

## 3. Explore your data

Replace `PUBLICATION_ID` with the numeric Merge registry publication ID. Confirm that the publication covers the requested market and contains trades and depth.

```bash
ft datasets show --publication-id PUBLICATION_ID
ft datasets streams --publication-id PUBLICATION_ID
```

For a browser view, start [FinThesis Studio](../workflows/studio.md) in a second terminal. Check the registry, then find this publication under **Datasets → Merged**. Select the BTCUSDT trade stream before you preview rows or create a notebook. Requesting the entire date range cannot establish that every hour has observations.

```bash
ft studio
```

Continue to [Datasets](../workflows/inspection/datasets.md) for a file preview, or open the terminal workspace.

```bash
ft tui
```

Open **Data → Merged** and choose the publication identified in the run summary. See the [interactive workspace guide](../workflows/forge-tui.md) or continue with [Python](../research/getting-started.md) and [Jupyter notebooks](../research/notebooks.md).
