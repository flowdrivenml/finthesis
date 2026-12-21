# Research & Analysis

Start with a research question and a project. In [Studio](../workflows/studio.md), open **Projects** to create a project, or return to **Notebooks** to continue an analysis. Each project keeps its notebooks and settings together. [Upgrading an existing checkout?](migration.md) Check your project UUIDs and saved results after installation.

## Choose a starting point

- **An existing publication.** Open [Datasets](../workflows/inspection/datasets.md), select a stream and interval, then choose **Use in Research**. Review the exact inputs before creating a notebook.
- **A new analysis.** Choose a [template](templates.md) and a [Python environment](environments.md). Studio recommends [marimo](marimo.md). Use [JupyterLab](notebooks.md) for `.ipynb` notebooks.
- **Historical market data.** Run the [Bybit Quick Start](../getting-started/quickstart.md), [register an external recording](../workflows/acquisition/external-data.md), or use [Python workflows](../python/index.md) to plan data preparation.

## Work with data in Python

`forge.datasets.MarketData` provides read-only access to normalized, merged and converted Parquet data.

1. [Set up Python](getting-started.md) and preview the output of the historical Quick Start.
2. [Explore the Jupyter notebooks](notebooks.md) or [discover and open datasets](discovery.md).
3. [Inspect metadata and schemas](inspection.md), [select logical streams](streams.md), and [inspect physical partitions](partitions.md).
4. [Build a bounded query](querying.md) and choose [Arrow or Polars](arrow-polars.md) for the values you need.
5. [Reopen a reviewed selection](reviewed-selection.md) in a second kernel and compare registered trials.

[Trace a timeline observation](../workflows/explorer.md#inspect-research) to its contributing normalized rows. Use the [Python API reference](python-api.md) for arguments and return types, then [inspect studies and results](studies.md) for the project.
