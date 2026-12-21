[![FinThesis — Every thesis begins with data.](docs/content/assets/branding/banner.png)](https://flowdrivenml.github.io/finthesis/)

# FinThesis

FinThesis turns historical trades and Level 2 order book updates into reproducible Parquet datasets. Process the events locally in Rust, then explore them with Python, Apache Arrow and Polars.

[Documentation](https://flowdrivenml.github.io/finthesis/) · [Studio](https://flowdrivenml.github.io/finthesis/workflows/studio/) · [Quick Start](https://flowdrivenml.github.io/finthesis/getting-started/quickstart/) · [Installation](https://flowdrivenml.github.io/finthesis/getting-started/installation/) · [Examples](https://flowdrivenml.github.io/finthesis/examples/) · [Jupyter notebooks](https://flowdrivenml.github.io/finthesis/research/notebooks/) · [Python research](https://flowdrivenml.github.io/finthesis/research/getting-started/) · [Bring your own data](https://flowdrivenml.github.io/finthesis/examples/bring-your-own-data/) · [Contributing](CONTRIBUTING.md)

[![Documentation workflow](https://github.com/flowdrivenml/finthesis/actions/workflows/docs.yml/badge.svg?branch=main)](https://github.com/flowdrivenml/finthesis/actions/workflows/docs.yml)
[![License Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-805204)](LICENSE)

[**Explore interactive workflows →**](https://flowdrivenml.github.io/finthesis/workflows/explorer/)

Compare exchange archives, local recordings and existing datasets. See which streams you can query separately or combine in a single timeline.

[![Workflow Explorer showing five Bybit, Binance and OKX streams feeding a merged timeline for research in marimo](docs/content/assets/screens/workflow-explorer.webp)](https://flowdrivenml.github.io/finthesis/workflows/explorer/)

<a name="getting-started"></a>

## Run the Bybit example

The included recipe requests trades and order book updates for the **Bybit BTCUSDT linear perpetual** over October 27–29, 2026 UTC. To explore the file format without downloading exchange archives, [start with synthetic data](#query-three-synthetic-events).

### Installation

Use Ubuntu, Debian or a Homebrew-supported macOS release on x86-64 or ARM64. Run as your regular user. The installer checks the toolchain, builds the Rust Engine, sets up a local SQLite registry and contacts providers for market metadata.

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
ft studio
```

[FinThesis Studio](https://flowdrivenml.github.io/finthesis/workflows/studio/) opens in your browser. Choose **Try synthetic data** to register three example events locally. Select a stream and UTC interval, then choose **Use in Research** to create a [marimo notebook](https://flowdrivenml.github.io/finthesis/research/marimo/) or open a project in [JupyterLab](https://flowdrivenml.github.io/finthesis/research/notebooks/). Review the generated cells before running them.

![Studio showing the synthetic ETHUSDT stream and an exact event interval in a testing registry](docs/content/assets/screens/studio-dataset.webp)

*The Studio explorer with a disposable testing registry. Select an interval to preview one stream before opening a notebook. The commands below use the default production registry.*

Keep Studio running and use a second terminal for the commands below. Save notebooks before pressing Ctrl+C to stop Studio and its managed sessions. Use `ft studio doctor` to check the installation. For just the command line, terminal workspace and Engine, install with `./install.sh --minimal`.

Continue once market initialization succeeds. If the shell cannot find `ft`, add `~/.local/bin` to your path. See the [installation guide](https://flowdrivenml.github.io/finthesis/getting-started/installation/) for dependencies and recovery.

<a name="run-your-first-pipeline"></a>

### Acquire, normalize and merge

From the checkout, run the [historical pipeline](https://flowdrivenml.github.io/finthesis/workflows/pipeline/) and find its run ID in the default registry.

```bash
ft pipeline run bybit_quickstart
ft runs list --operation pipeline --recipe bybit_quickstart --limit 5
```

The pipeline downloads available archives, verifies managed copies and normalizes both streams. A successful merge produces a registered publication with a manifest and ordered Parquet data. The recipe ends at Merge. Check observed coverage before treating the requested three days as complete.

<a name="launch-the-interactive-workspace"></a>

Take the **Merge registry publication** ID from the pipeline summary and find it under **Datasets → Merged** in Studio. In a terminal, run `ft tui` and open **Data → Merged** to inspect the publication and its streams. If the dataset is missing, use `ft runs report RUN_ID` with the pipeline ID from the list. [Inspect the run](https://flowdrivenml.github.io/finthesis/workflows/inspection/runs/) to distinguish Engine execution, physical verification and registration. Keep the same registry throughout. The testing registry has independent IDs.

<a name="research-in-python"></a>

## Query three synthetic events

To run this example outside a research project, launch JupyterLab at the checkout root after a standard installation.

```bash
.install/runtime/bin/python -m jupyterlab
```

Create a notebook at the repository root and select **FinThesis Research**. This example uses the [dataset inspection notebook’s fixture builder](https://flowdrivenml.github.io/finthesis/research/notebooks/) to write a tiny dataset in a temporary directory. It needs no registry or market connection.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.content.examples.notebooks.dataset_fixtures import build
from forge.datasets import MarketData

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    build(root)
    catalog = MarketData(data_root=root).discover(scope="committed")
    merged = catalog.find(operation="merge").one()
    columns = ["event_timestamp_ns", "exchange", "symbol", "event_kind"]
    print(merged.scan(columns=columns).limit(3).collect())
```

The Polars query returns these rows. Timestamps are nanoseconds since the Unix epoch. Two Binance trades (`0`) surround one OKX depth event (`1`).

| event_timestamp_ns | exchange | symbol | event_kind |
| ---: | --- | --- | ---: |
| 1793059200000000001 | binance | ETHUSDT | 0 |
| 1793059200000000002 | okx | BTC-USDT-SWAP | 1 |
| 1793059200000000003 | binance | ETHUSDT | 0 |

### Discover datasets

After a successful Bybit run, use the checkout’s data directory to find merged publications. If you changed the storage root, pass that path to `MarketData(data_root=...)`.

```python
from forge.datasets import MarketData

market = MarketData()
matches = market.discover(metadata_only=True).find(
    operation="merge", exchange="bybit", symbol="BTCUSDT"
)
display(matches.summary())
```

### Inspect market events

Match the results to your run. In **Data → Merged**, find the directory containing that publication’s `manifest.json`. Enter its absolute path below.

```python
publication = market.open(input("Publication directory: ").strip())
display(publication.streams())
trades = publication.query(data_type="trades")
display(trades.head(10, columns=["event_timestamp_ns", "instrument_id"]))
```

Use the [merged notebook](https://flowdrivenml.github.io/finthesis/research/notebooks/) to [find the matching publication](https://flowdrivenml.github.io/finthesis/research/discovery/) and [query a specific stream](https://flowdrivenml.github.io/finthesis/research/querying/). Use [Arrow](https://flowdrivenml.github.io/finthesis/research/arrow-polars/) for exact Decimal256 prices and quantities. A lazy Polars scan can project compatible columns before reading the files.

<a name="architecture"></a>

## From archive to notebook

```mermaid
flowchart LR
    A[Acquire archives] --> S[Managed files]
    R[Register recordings] --> S
    S -->|Normalize| N[Per-stream Parquet]
    N --> Q[Python research]
    N -->|Merge| M[Ordered publication]
    M --> Q
    M -->|Convert| C[Indexed valuations]
    C --> Q
```

- **Studio** presents local datasets, workflow evidence and notebook projects in a browser. FinThesis Research opens reviewed inputs in marimo or JupyterLab.
- **Forge** resolves recipes, prepares jobs, checks outputs and records results. Use the `ft` CLI or the [terminal workspace](https://flowdrivenml.github.io/finthesis/workflows/forge-tui/) to discover markets, configure processing and inspect history.
- **The Rust Engine** applies format-specific normalization profiles and merges events under explicit [ordering rules](https://flowdrivenml.github.io/finthesis/concepts/ordering/). Optional [quote conversion](https://flowdrivenml.github.io/finthesis/workflows/conversion/) requires reference inputs and Linux for atomic publication. Verified conversion outputs have their own index.
- **Parquet and SQLite** serve different parts of the [data model](https://flowdrivenml.github.io/finthesis/concepts/data-model/). Parquet files hold market events. A manifest describes a committed publication. SQLite tracks local metadata, including registered publications and primary files, in `data/database/finthesis.sqlite3` by default.

<a name="interactive-workspace"></a>

[![Forge workspace overview with catalogue, storage and recent activity in an isolated testing registry](docs/content/assets/screens/overview.png)](https://flowdrivenml.github.io/finthesis/workflows/forge-tui/)

*The [terminal workspace](https://flowdrivenml.github.io/finthesis/workflows/forge-tui/) after a separate synthetic Binance test that included conversion. Open Runs to follow an operation from its inputs to the recorded outcome.*

<a name="historical-market-data"></a>

## Supported historical data

These are the archive routes listed by `ft acquisition sources`. Check [provider scopes](https://flowdrivenml.github.io/finthesis/reference/acquisition-sources/) and availability for the exact instrument and date.

| Archive | Markets | Trades | L2 depth |
| --- | --- | --- | --- |
| Binance | Spot, perpetuals, dated futures | Yes | No |
| Bybit | Spot, perpetuals, dated futures, options | Yes | Yes |
| Bitget | Spot, perpetuals, inverse dated futures | Yes | Yes |
| Gate.io | Spot, perpetuals, dated futures | Yes | Yes |
| OKX | Spot, perpetuals, dated futures, options | Yes | Yes |

For recordings or purchased files, [register external data](https://flowdrivenml.github.io/finthesis/workflows/acquisition/external-data/) with the appropriate instrument, historical specifications and normalization profile. Registration preserves source provenance and creates a managed copy. Normalization checks the full event data.

<a name="current-capabilities"></a>
<a name="research-directions"></a>

## Research and development

On `main`, you can create notebook projects, reuse templates and save explicit selections. On Linux, [local Optuna studies and registered results](https://flowdrivenml.github.io/finthesis/research/studies/) let you compare experiments. The [offline replay examples](https://flowdrivenml.github.io/finthesis/research/replay/) are experimental. Broader feature generation, machine learning and general strategy backtesting remain on the [roadmap](ROADMAP.md).

The [v0.1.0 release](https://github.com/flowdrivenml/finthesis/releases/tag/v0.1.0) predates the current CLI. Install the `finthesis` distribution to use `ft` or `finthesis`. Python imports continue to use `forge`. Set `FINTHESIS_PROJECT_ROOT` to select a checkout explicitly. Live connectivity and execution infrastructure belong to [Latensia](https://github.com/flowdrivenml/latensia).

<a name="documentation"></a>

[Read the developer guide](https://flowdrivenml.github.io/finthesis/development/), [contribute a change](CONTRIBUTING.md) or [report a security issue privately](SECURITY.md). For publications, use the [citation metadata](CITATION.cff) and identify the revision you ran.

## License

[Apache License 2.0](LICENSE) · Copyright © 2026 FinThesis contributors.

[FinThesis](https://github.com/flowdrivenml/finthesis) was originally developed by Pavlo Vanat.
