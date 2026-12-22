<a id="using-marketforge"></a>

# Using FinThesis

FinThesis prepares historical trades and Level 2 order book updates for quantitative research. You get Parquet datasets on your own computer, with a record of where every row came from.

New here? [Install FinThesis](getting-started/installation.md), then follow the [Quick Start](getting-started/quickstart.md) in [FinThesis Studio](workflows/studio.md). You can also [compose workflows in Python](python/index.md) or run recipes from the command line.

[Explore interactive workflows →](workflows/explorer.md) Compare separate normalized files with a merged timeline, inspect the checks at each stage and trace an event back to its source.

## Start a research project

After [installation](getting-started/installation.md), choose **New project** on Studio’s **Home** page. Give the project a name and choose a [Python environment](research/environments.md). Choose a [template](research/templates.md) to start in [marimo](research/marimo.md) or [JupyterLab](research/notebooks.md). Reopen saved work from **Notebooks** or **Projects**.

If you already have a publication, open **Datasets**, choose a stream and time window, then select **Use in Research**. The notebook keeps references to the selected inputs so you can reopen them without copying the data.

## Get your first dataset

Follow the [Quick Start](getting-started/quickstart.md) for three UTC days of Bybit BTCUSDT trades and Level 2 depth. The pipeline retrieves missing catalogue information and checks historical instrument specifications before normalization. If you have local recordings, [register external data](workflows/acquisition/external-data.md).

Forge tracks runs and registrations in SQLite. The Rust Engine writes historical events to Parquet. [Check the published files](workflows/inspection/datasets.md), then [read Arrow batches or query with Polars](research/arrow-polars.md). To investigate a problem, open **System → Run history** in Studio and [inspect the run](workflows/inspection/runs.md).

<a id="explore-marketforge"></a>

## Explore FinThesis

| Guide | What you can do |
| --- | --- |
| [Historical pipeline](workflows/pipeline.md) | Configure acquisition, normalization, merge, and optional conversion. |
| [Research & Analysis](research/index.md) | Discover datasets and query them with Python, Arrow, or Polars. |
| [Developer documentation](development/index.md) | Set up a contributor environment, test changes, and extend Forge and the Engine. |
| [Releases and changelog](releases.md) | Find official source releases, version history, and platform limitations. |
| [Roadmap](https://github.com/flowdrivenml/finthesis/blob/main/ROADMAP.md) | See completed milestones, current priorities, and planned development. |

Use the [workflow guides](workflows/index.md) for individual operations, the [reference](reference/index.md) for commands and configuration, and the [examples](examples/index.md) for recipes and advanced tutorials.

## What the data establishes

An archive describes what a provider supplied. Normalization interprets those bytes using a profile and instrument metadata. A merged timeline can support a reproducible query without proving that the provider observed every event. Check [time and coverage](concepts/time.mdx), [depth reconstruction](concepts/depth.md) and [ordering](concepts/ordering.md) before treating two observations as contemporaneous.

Keep the original publication identities, specification evidence and effective configuration alongside your analysis. Use [studies and registered results](research/studies.md) to compare experiments and inspect the evidence behind a selected trial.
