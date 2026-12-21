# Quick Start

Build a merged Parquet publication from three UTC days of Bybit BTCUSDT linear perpetual trades and Level 2 order book updates. You need network access and free disk space. To explore the reader without downloading archives, [try synthetic data](../research/notebooks.md#try-synthetic-data).

<a id="1-install-marketforge"></a>

## 1. Install FinThesis

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

The [installer](installation.md) prepares the local registry. If Studio is running, leave it open and use a second terminal in the checkout. Use the **default registry** throughout. Testing has separate records, even when numeric IDs coincide.

Request the Bybit linear catalogue needed by the recipe. A fresh scope is reused. You can also use [Markets in Studio](../workflows/markets/index.md) to review this provider request.

```bash
ft init --exchange bybit --market linear --missing
```

The historical specification checks still apply to this date range. If no turnover ranking exists, normalization can collect current observations to build one. For a provider-specific refresh on a workspace with other markets, see [scope initialization](../reference/cli/maintenance.md#initialize-one-market).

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

Continue to [Datasets](../workflows/inspection/datasets.md) for a file preview, or start a notebook with [marimo](../research/marimo.md) or [JupyterLab](../research/notebooks.md).
