# FinThesis

An open-source framework for quantitative financial research, historical market data processing, and experimentation.

FinThesis provides a local, configuration-driven environment for transforming raw market data into reproducible research datasets. It combines a high-performance Rust processing engine with a Python research environment, allowing researchers to move from historical exchange archives to interactive analysis in Jupyter notebooks.

The project focuses on market microstructure, financial feature engineering, statistical analysis, machine learning, and systematic strategy research.

## Philosophy

- **Reproducibility** — Define data processing workflows through reusable configuration files.
- **Performance** — Delegate computationally intensive data processing to Rust.
- **Research flexibility** — Use Python and the scientific computing ecosystem for experimentation.
- **Data integrity** — Preserve event ordering, source provenance, and processing evidence.
- **Local ownership** — Keep datasets, configurations, and research artifacts under your control.
- **Modularity** — Reuse intermediate datasets across independent experiments.

## Current capabilities

### Historical market data

- Discover and acquire historical market data from supported exchange archives.
- Register external recordings in supported formats.
- Manage instrument catalogues and historical market coverage.
- Process individual trades and Level 2 order book updates.

### Data processing

- Normalize exchange-specific market data into consistent representations.
- Order and merge multiple market event streams.
- Perform quote currency conversion on supported platforms.
- Store processed datasets in Apache Parquet.
- Inspect processing results, dataset metadata, and execution history.

### Research environment

- Discover and query datasets through a Python API.
- Access selected market events using Apache Arrow and Polars.
- Explore datasets interactively in Jupyter notebooks.
- Reuse processed datasets across research projects.

### Interactive workspace

A terminal-based interface brings together market discovery, data acquisition, pipeline execution, dataset inspection, configuration, and run history.

## Architecture

FinThesis separates computationally intensive data processing from interactive research.

```mermaid
flowchart TD
    A[Exchange Archives] --> C[Data Acquisition]
    B[External Recordings] --> D[Data Registration]

    C --> E[Normalization]
    D --> E

    E --> F[Ordering and Merge]
    F --> G[Parquet Datasets]

    G --> H[Python Research API]

    H --> I[Jupyter]
    H --> J[Polars]
    H --> K[Apache Arrow]
```

| Component | Responsibility |
|---|---|
| Engine | High-performance market data processing in Rust |
| Forge | Python orchestration, configuration, and dataset management |
| Workspace | Interactive terminal interface |
| Research API | Dataset discovery, querying, and scientific computing integration |
| Storage | Local, columnar Parquet datasets |

## Getting started

### Installation

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

See the [installation guide](docs/content/getting-started/installation.md) for requirements and supported platforms.

### Run your first pipeline

```bash
mf pipeline run bybit_quickstart
```

The included recipe downloads historical trades and Level 2 order book updates for the Bybit BTCUSDT linear perpetual, normalizes the records, and produces a merged dataset.

### Launch the interactive workspace

```bash
mf tui
```

Open **Data → Merged** to inspect the resulting dataset, its metadata, and available market event streams.

## Research in Python

Install the research dependencies and launch JupyterLab.

```bash
uv sync --project forge --locked --no-default-groups --group lab
uv run --project forge --locked --no-default-groups --group lab jupyter lab
```

### Discover datasets

```python
from forge.datasets import MarketData

market = MarketData()

catalog = market.discover(metadata_only=True)

matches = catalog.find(
    exchange="bybit",
    symbol="BTCUSDT",
    operation="merge",
)

display(matches.summary())
```

### Inspect market events

Select a publication from the previous results and provide the directory containing its `manifest.json`.

```python
publication = market.open(
    input("Publication directory: ").strip()
)

display(publication.streams())

trades = publication.query(data_type="trades")

display(
    trades.head(
        10,
        columns=[
            "event_timestamp_ns",
            "instrument_id",
        ],
    )
)
```

## Research directions

FinThesis is being developed to support a broader quantitative research workflow.

| Area | Focus |
|---|---|
| Market microstructure | Order book dynamics, liquidity, trade flow, and price formation |
| Feature engineering | Reusable financial features and parameterized indicators |
| Statistical analysis | Hypothesis testing, distributions, and temporal relationships |
| Optimization | Parameter exploration and systematic experimentation |
| Machine learning | Feature selection, model training, and evaluation |
| Backtesting | Historical event replay and strategy evaluation |
| Research management | Experiment organization, reproducibility, and result comparison |

Historical data processing and dataset access are operational. The remaining research capabilities are under development or planned.

Live market connectivity, order execution, and production trading infrastructure are maintained in a separate repository.

## Documentation

[Read the FinThesis documentation](https://flowdrivenml.github.io/finthesis/)

- [Installation](docs/content/getting-started/installation.md)
- [Quick Start](docs/content/getting-started/quickstart.md)
- [Interactive Workspace](docs/content/workflows/forge-tui.md)
- [Historical Pipelines](docs/content/workflows/pipeline.md)
- [Python Research Environment](docs/content/research/getting-started.md)
- [Dataset Discovery](docs/content/research/discovery.md)
- [Dataset Querying](docs/content/research/querying.md)
- [Jupyter Notebooks](docs/content/research/notebooks.md)

## License

FinThesis is distributed under the [Apache License 2.0](LICENSE).
