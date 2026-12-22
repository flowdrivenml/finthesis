# Getting Started

Three steps take you to your first dataset: [install FinThesis](installation.md), run the [Quick Start](quickstart.md), then open the result in [Studio](../workflows/studio.md).

Try the [Workflow Explorer](../workflows/explorer.md) before installing FinThesis. Start with exchange archives, local recordings or an existing dataset and see which outputs you can open in Python.

In the [archive example](../workflows/explorer.md#inspect-acquire), change the bytes without changing the file size. Compare the digest before deciding whether to reuse the copy.

- [Installation](installation.md) sets up FinThesis locally. Open Studio without waiting for a full market synchronization.
- [Quick Start](quickstart.md) runs a historical Bybit pipeline and inspects the resulting dataset.
- [FinThesis Studio](../workflows/studio.md) takes you from a registered publication to a notebook in your browser.
- [Research in Python](../research/getting-started.md) opens a published dataset and previews its records.

## Choose your starting point

- **Start a project.** In Studio, choose **Home → New project**. Select a [Python environment](../research/environments.md) and a [notebook template](../research/templates.md), or begin with a blank notebook. You can add a dataset later.
- **Resume an analysis.** Open **Notebooks** to find a file across projects, or **Projects** to see a single project’s work. If you’re upgrading, [check the migration](../research/migration.md) before creating another project.
- **Use existing data.** Under **Datasets**, inspect the streams, schema and partitions. Select a time window and choose **Use in Research**. You can [read existing files offline](../research/discovery.md). Check [coverage](../concepts/time.mdx) and [ordering](../concepts/ordering.md) separately.
- **Acquire historical data.** The [Bybit example](quickstart.md) downloads public archives and writes managed raw copies, normalized files and a merged publication. It needs network access and free disk space.
- **Bring local recordings.** [Declare the venue and instrument](../workflows/catalogue/index.md), then [register the files](../workflows/acquisition/external-data.md).
