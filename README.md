[![FinThesis — Every thesis begins with data.](docs/content/assets/branding/banner.png)](https://flowdrivenml.github.io/finthesis/)

# FinThesis

FinThesis turns historical trades and Level 2 order book updates into reproducible Parquet datasets. Process the events locally in Rust, then explore them with Python, Apache Arrow and Polars.

[Documentation](https://flowdrivenml.github.io/finthesis/) · [Studio](https://flowdrivenml.github.io/finthesis/workflows/studio/) · [Quick Start](https://flowdrivenml.github.io/finthesis/getting-started/quickstart/) · [Installation](https://flowdrivenml.github.io/finthesis/getting-started/installation/) · [Examples](https://flowdrivenml.github.io/finthesis/examples/) · [Python workflows](https://flowdrivenml.github.io/finthesis/python/) · [Jupyter notebooks](https://flowdrivenml.github.io/finthesis/research/notebooks/) · [Python research](https://flowdrivenml.github.io/finthesis/research/getting-started/) · [Bring your own data](https://flowdrivenml.github.io/finthesis/examples/bring-your-own-data/) · [Contributing](CONTRIBUTING.md)

[![Documentation workflow](https://github.com/flowdrivenml/finthesis/actions/workflows/docs.yml/badge.svg?branch=main)](https://github.com/flowdrivenml/finthesis/actions/workflows/docs.yml)
[![License Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-805204)](LICENSE)

[**Explore interactive workflows →**](https://flowdrivenml.github.io/finthesis/workflows/explorer/)

Follow trades and depth from source to publication. Test how FinThesis handles a missing update or stale reference, trace an event to its source rows and inspect the evidence needed to reproduce a result.

[![Workflow Explorer showing five streams, a causal merge and the integrity checks for a missing book update](docs/content/assets/screens/workflow-explorer.webp)](https://flowdrivenml.github.io/finthesis/workflows/explorer/)

<a name="getting-started"></a>

## Run the Bybit example

The included recipe requests trades and order book updates for the **Bybit BTCUSDT linear perpetual** over October 27–29, 2026 UTC.

### Installation

Use Ubuntu, Debian or a Homebrew-supported macOS release on x86-64 or ARM64. Run as your regular user. The installer checks the toolchain, builds the Rust Engine, sets up a local SQLite registry and defers market synchronization.

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

[FinThesis Studio](https://flowdrivenml.github.io/finthesis/workflows/studio/) opens in your browser on an interactive desktop. Run `ft studio` to reopen it. Choose **New project** and start a [marimo](https://flowdrivenml.github.io/finthesis/research/marimo/) or Jupyter notebook. Select a [template](https://flowdrivenml.github.io/finthesis/research/templates/) and a [Python environment](https://flowdrivenml.github.io/finthesis/research/environments/). If you have existing projects, [check the migration guide](https://flowdrivenml.github.io/finthesis/research/migration/) before upgrading.

![Studio Home with recent notebooks, projects, datasets and Python environments](docs/content/assets/screens/studio-home.webp)

*The Studio home page with a local project in a disposable testing registry. The commands below use the default production registry.*

Use `./install.sh --no-launch` for setup only or `./install.sh --minimal` for the CLI, core Python workflows and Engine. The [installation guide](https://flowdrivenml.github.io/finthesis/getting-started/installation/) covers prerequisites, upgrades and PATH. Save notebooks before pressing Ctrl+C to stop Studio.

### Plan from Python

In a managed notebook, review the same recipe without downloading archives. [Python workflows](https://flowdrivenml.github.io/finthesis/python/) also run in scripts without a browser or server.

```python
from forge.workflows import Workflows

ft = Workflows.open()
recipe = ft.load("pipeline", "bybit_quickstart")
plan = await recipe.plan()
print(plan.status, plan.blockers)
```

<a name="run-your-first-pipeline"></a>

### Acquire, normalize and merge

From the checkout, run the [historical pipeline](https://flowdrivenml.github.io/finthesis/workflows/pipeline/) and find its run ID in the default registry.

```bash
ft pipeline run bybit_quickstart
ft runs list --operation pipeline --recipe bybit_quickstart --limit 5
```

For a live view of Engine activity, add `--tui` to the pipeline run in an interactive terminal. In Studio, select **Open native execution monitor** when reviewing the run. Press **q** to close the viewer while processing continues.

The pipeline fetches missing market metadata, verifies downloaded archives and resolves the historical specifications needed by those archives. Check the [evidence source](https://flowdrivenml.github.io/finthesis/development/metadata-resolution/) before relying on an inferred specification. A successful merge produces a registered publication with a manifest and ordered Parquet data. The recipe ends at Merge. Check observed coverage before treating the requested three days as complete.

<a name="launch-the-interactive-workspace"></a>

Take the **Merge registry publication** ID from the pipeline summary and find it under **Datasets → Merged** in Studio. If the dataset is missing, use `ft runs report RUN_ID` with the pipeline ID from the list. [Inspect the run](https://flowdrivenml.github.io/finthesis/workflows/inspection/runs/) to distinguish Engine execution, physical verification and registration. Keep the same registry throughout. The testing registry has independent IDs.

<a name="research-in-python"></a>

## Inspect a publication

Open the publication directory containing the merged manifest. This preview reads a bounded input prefix, so it can return fewer than five trades.

```python
from forge.datasets import MarketData

market = MarketData()
publication = market.open(input("Merged publication directory: ").strip())
print(publication.info())
print(publication.query(data_type="trades").head(5, input_rows=100_000))
```

In Studio, select a stream in **Datasets**, set the time bounds and choose **Use in Research** to create a notebook with the exact input references.

After a successful run, use `await ft.datasets.open(publication_id=publication_id)` to read the selected publication. See the [workflow notebooks](https://flowdrivenml.github.io/finthesis/python/notebooks/) and [Arrow and Polars guide](https://flowdrivenml.github.io/finthesis/research/arrow-polars/).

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
- **Forge** resolves recipes, prepares jobs, checks outputs and records results. Use the `ft` CLI or `forge.workflows` to discover markets, configure processing and inspect history.
- **The Rust Engine** applies format-specific normalization profiles and merges events under explicit [ordering rules](https://flowdrivenml.github.io/finthesis/concepts/ordering/). Optional [quote conversion](https://flowdrivenml.github.io/finthesis/workflows/conversion/) requires reference inputs and Linux for atomic publication. Verified conversion outputs have their own index.
- **Parquet and SQLite** serve different parts of the [data model](https://flowdrivenml.github.io/finthesis/concepts/data-model/). Parquet files hold market events. A manifest describes a committed publication. SQLite tracks local metadata, including registered publications and primary files, in `data/database/finthesis.sqlite3` by default.

<a name="interactive-workspace"></a>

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
