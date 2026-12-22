# Explore historical datasets

Start here when FinThesis has already processed historical market data. A run records an operation, its attempts and its outcome. A publication is an output of that work, with a manifest and one or more primary data files. Use [execution history](runs.md) to investigate the processing and this guide to inspect the output.

Use **Default** for the [Bybit Quick Start](../../getting-started/quickstart.md). The selector resets to **Default** on each page. Select **Testing** again if you ran the pipeline with `--testing`. The two registries can assign the same numeric ID to different objects.

## Open the Quick Start publication

Replace `PUBLICATION_ID` with the **Merge registry publication** from the pipeline summary or [parent report](runs.md#find-the-resulting-dataset).

```bash registry
ft datasets show --publication-id PUBLICATION_ID
ft datasets streams --publication-id PUBLICATION_ID
```

Check for the Bybit BTCUSDT linear perpetual, trades and L2 depth. Compare the observed times with the three requested UTC days, October 27–29, 2026. Save a primary-file ID for [schema and lineage](#inspect-a-primary-file). If you see `No registry publication`, confirm the registry, ID and registration outcome before rerunning any processing.

For a browser view, open **Datasets** in Studio and [find this publication](../studio.md#choose-a-publication). Use the **Streams** table to inspect the individual members and **Set time range** to limit the preview. Check **Schema**, **Partitions** and **Lineage** before using the selection for research.

For direct inspection, open **Storage → Inspect Parquet partitions, rows and lineage** in Studio. Supply the primary-file ID, publication ID or converted output reference from the same registry. Check the selected partition before choosing a file or row group. Partition files count from one and row groups from zero. Limit the time interval and project the columns you need before reading rows.

## Find an instrument and period

```bash registry
ft datasets list
ft datasets list --exchange bybit --instrument BTCUSDT --sort start
```

The default terminal view groups members of available outputs into historical timeline segments. Check the exchange and market alongside the symbol. Bybit spot BTCUSDT and Bybit linear perpetual BTCUSDT are different instruments. Market labels include Spot, Perpetual · Linear, Perpetual · Inverse, Future · Linear, and Equity.

| Stage | What you are browsing |
| --- | --- |
| [Normalized](../normalization/index.md) | Source records transformed into canonical market-data representations |
| [Merged](../merge.md) | Selected normalized streams combined into an ordered [merge publication](../../reference/data-formats/publication-merge.md) |
| [Converted](../conversion.md) | Merged data valued in a target quote using reference observations. Browse it through the conversion index |

A timeline identifies trades or depth (L2) separately. A single publication can contain Trades + Depth and contribute to several timelines across data kinds, instruments or exchanges. Timeline rows point to existing outputs. They share those outputs with other timeline rows.

## Open a timeline and publication

Compare the recorded UTC bounds with the period you need. Separate spans can reflect event silence or limitations in the retained evidence. Recorded first and last events establish observed extent. Check the [coverage reference](../../reference/cli/datasets.md#understanding-dataset-coverage) before treating a span as uninterrupted data.

```bash registry
ft datasets list --exchange bybit --instrument BTCUSDT --limit 5 --wide
ft datasets timeline show TIMELINE_REFERENCE
```

Copy the timeline reference from the command printed by `--wide`. Pick a registry publication ID from the timeline detail and use the [publication commands](#open-the-quick-start-publication) above. Publication inspection shows the output’s recorded scope, size and files. Streams identifies the logical streams within that scope. Multiple streams can share an instrument, and a combined file can contain several streams.

Browse whole outputs in the publications view. For a converted output, copy its indexed work key into `OUTPUT_REF`.

```bash registry
ft datasets list --view publications
ft datasets show --output-ref OUTPUT_REF
```

The numbered parts of a converted output are local to that output. [Identifier reference](../../concepts/identity.md#inspection-identifiers)

<a id="inspect-lineage-and-verify-files"></a>

## Inspect a primary file

Use the file view if the publication summary truncates its list. Replace `FILE_ID` with one primary-file ID from that publication. The schema and row preview commands require [PyArrow in the Forge environment](../../getting-started/installation.md#inspection-and-notebook-tools).

```bash registry
ft datasets list --view files --publication-id PUBLICATION_ID
ft datasets show FILE_ID
ft datasets schema FILE_ID
ft datasets head FILE_ID --limit 5 --column event_timestamp_ns --precise
ft datasets lineage FILE_ID --publication
```

Schema reports stored Arrow types and nullable fields. Head previews stored rows from the selected Parquet file. Repeat `--column` to choose more fields after inspecting the schema. A physical file count can differ from the number of partitions. Stored rows can also include reconstruction records depending on the publication format. [Publication formats](../../reference/data-formats/publications.md)

Lineage separates sources proven to contribute to the selected file from inputs selected at publication scope. For a merged file, follow the returned parent file IDs to their normalized publications. To find the producing run, match the output IDs and paths against [retained run reports](runs.md#from-a-merged-publication-to-its-source).

## Verifying datasets

For the browser workflow, see [Check a dataset in Studio](../../maintenance/publications.md#check-a-dataset-in-studio). Verify the intended file or converted inventory before considering any metadata changes.

Check the selected primary file and shared manifest against their registered fingerprints.

```bash registry
ft datasets verify FILE_ID
```

This checks one file. Repeat it for each primary you intend to use. The recorded processing integrity and the result of this fresh check describe different evidence. To analyze the data, continue with [notebooks](../../research/notebooks.md) or [Python dataset inspection](../../research/getting-started.md).

<a id="migrate-existing-registrations"></a>
<a id="recover-missing-file-registrations"></a>

For older IDs, missing registrations or retired outputs, consult [run and dataset maintenance](../../maintenance/publications.md).

For converted output counters, output references and verification, see [Conversion inspection](../conversion.md#6-inspect-the-result).
