# Getting Started

Try the [Workflow Explorer](../workflows/explorer.md) before installing FinThesis. Start with exchange archives, local recordings or an existing dataset and see which outputs you can open in Python.

- [Installation](installation.md) sets up FinThesis and initializes its market catalogue.
- [Quick Start](quickstart.md) runs a historical Bybit pipeline and inspects the resulting dataset.
- [FinThesis Studio](../workflows/studio.md) takes you from a registered publication to a notebook in your browser.
- [Interactive Workspace](../workflows/forge-tui.md) explains how to run recipes and browse datasets in Forge's terminal interface.
- [Research in Python](../research/getting-started.md) opens a published dataset and previews its records.

## Choose your starting point

The [Bybit example](quickstart.md) uses public archives and writes managed raw copies, normalized files and a merged publication. It needs network access and free disk space. If you already have local recordings, start by [declaring the venue and instrument](../workflows/catalogue/index.md), then [register the files](../workflows/acquisition/external-data.md).

For an offline introduction to the reader, open the [dataset inspection notebook](../research/notebooks.md) with its fixture builder. The notebook creates a small synthetic dataset. Compare its schema, logical streams and partitions before reading a bounded sample. A successful read establishes that the selected records are accessible. Check coverage and ordering separately before drawing conclusions about the market.
