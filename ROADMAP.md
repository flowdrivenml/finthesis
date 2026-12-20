# FinThesis Roadmap

FinThesis is a local, configuration-driven framework for quantitative financial research. Its goal is to provide a reproducible environment for acquiring, processing, analyzing, and experimenting with financial market data.

The project focuses on historical market data, market microstructure, financial feature engineering, statistical analysis, machine learning, and backtesting.

## Project restructuring

FinThesis was previously developed under the name MarketForge. Following a separation of research and production infrastructure, the project is undergoing architectural restructuring.

Live market connectivity, static trading instance composition, execution, runtime optimization, and deployment have been moved to a separate project, **Latensia**.

FinThesis will continue independently, with an emphasis on research infrastructure and scientific experimentation.

The restructuring includes:

- Removing remaining dependencies on live trading infrastructure.
- Reorganizing the repository around historical data processing and research.
- Migrating metadata storage from PostgreSQL to SQLite.
- Preserving Parquet as the primary storage format for market data.
- Simplifying installation and reducing infrastructure requirements.
- Revising the CLI, interactive workspace, and documentation.
- Reviewing existing research components against the revised architecture.

## Completed historical milestones

| Milestone | Status |
| --- | --- |
| Market catalogue and archive acquisition | Operational across Binance, Bybit, OKX, Bitget, and Gate.io, with provider-dependent coverage |
| External data registration | Operational for supported formats and profiles |
| Historical normalization and merge | Operational for supported sources and profiles, with canonical event data, specification evidence, and ordered Parquet outputs |
| Historical pipeline orchestration | Operational from one recipe through archive discovery, managed raw registration, normalization, merge, output verification, and publication registration |
| Optional quote conversion | Operational for supported routes and reference inputs, with verified output indexing |
| Workflow and dataset inspection | CLI and interactive workspace for recipe execution, retained run reports, and publication inspection |
| Research access | Dataset discovery, exact Arrow reads, and lazy Polars queries for compatible fields |

The [historical pipeline guide](docs/content/workflows/pipeline.md) describes the operational workflow and its prerequisites.

## Existing research capabilities

The following capabilities were developed before the project separation and will be reviewed during restructuring.

| Area | Existing implementation |
| --- | --- |
| Spectra | Exact trade bars, imbalances, candle geometry, price grids, liquidity changes, cross-market prices, and causal arrival estimates |
| Research | [Jupyter projects](docs/content/research/getting-started.md), reusable templates, dataset selections, [persistent Optuna studies and explicit registration](docs/content/research/studies.md) |
| Simulation | [Local replay and simulated execution](docs/content/research/replay.md), including reservations, fees, latency, and uncertainty |
| Workspace | [Interactive workspace](docs/content/workflows/forge-tui.md) for projects, datasets, studies, results, and execution history |

## Development roadmap

### M01 — Architectural restructuring

**Status:** Planned

Establish FinThesis as an independent research framework with minimal infrastructure requirements.

- Remove obsolete live trading components and dependencies.
- Replace PostgreSQL with SQLite for local metadata management.
- Review database schemas, migrations, and data integrity guarantees.
- Simplify repository structure and dependency management.
- Preserve compatibility with existing historical datasets.
- Revise installation, configuration, CLI, and interactive workspace workflows.
- Update documentation and regression coverage.

### M02 — polars-finthesis

**Status:** Planned

Develop a minimal, standalone library of financial methods for Polars, maintained in a separate repository.

The initial objective is to establish a small, well-tested collection of reusable financial computations that integrate naturally with Polars expressions and lazy execution.

Initial scope:

- Financial returns and price transformations.
- Rolling and exponentially weighted statistics.
- Volatility and dispersion measures.
- Volume and liquidity measures.
- OHLCV and candlestick-derived calculations.
- Fundamental market microstructure metrics.
- Numerical correctness and reference validation.
- Performance benchmarks and usage examples.

The library will remain independently usable outside FinThesis, with minimal dependencies and a consistent public API.

### M03 — Spectra

**Status:** Planned expansion and restructuring

Develop Spectra into a dedicated financial feature generation framework, building on reusable computational methods provided by `polars-finthesis`.

Spectra will manage the construction, parameterization, execution, and reuse of financial features across historical datasets.

Initial scope:

- Declarative feature definitions.
- Configurable and parameterized feature generation.
- Feature dependency resolution.
- Reusable intermediate computations.
- Parallel execution where computationally beneficial.
- Multi-instrument and multi-timeframe features.
- Trade and order book feature generation.
- Causality and look-ahead bias prevention.
- Feature provenance and reproducibility.
- Materialization and inspection of generated feature datasets.

A primary objective is to reduce redundant computation across large research workloads, particularly when processing order book data and exploring extensive parameter spaces.

## Future research directions

The following areas represent longer-term development objectives. Their implementation order will be determined after the foundational milestones are complete.

### Statistical analysis

- Exploratory data analysis.
- Distributional and temporal properties of financial data.
- Correlation and dependency analysis.
- Stationarity and regime analysis.
- Hypothesis testing and statistical significance.
- Feature stability and predictive relevance.

### Optimization

- Optuna integration and persistent studies.
- Feature parameter optimization.
- Multi-objective optimization.
- Parallel experiment execution.
- Reuse of intermediate computations across trials.
- Experiment comparison and reproducibility.

### Machine learning

- Dataset preparation and labeling.
- Feature selection and dimensionality reduction.
- Time-series cross-validation.
- Model training and evaluation.
- Data leakage prevention.
- Model and experiment tracking.

### Backtesting and simulation

- Event-driven historical simulation.
- Bar-based backtesting.
- Transaction costs, fees, and slippage.
- Configurable execution assumptions.
- Portfolio and risk modeling.
- Performance attribution and evaluation.
- Walk-forward analysis.

### Research workspace

- Reusable research project templates.
- Jupyter notebook integration.
- Dataset and feature exploration.
- Experiment management.
- Study and result comparison.
- Interactive visualization and reporting.

## Development principles

1. Preserve financial identity, data integrity, and chronological consistency throughout the research pipeline.
2. Maintain reproducibility across datasets, feature generation, experiments, and evaluations.
3. Favor composable, independently testable computational methods.
4. Minimize redundant computation through reusable intermediate datasets.
5. Establish numerical correctness before pursuing performance optimization.
6. Support performance claims with reproducible benchmarks and representative workloads.
7. Keep infrastructure requirements minimal and preserve local ownership of research data.
8. Maintain a clear separation between quantitative research and production trading infrastructure.

## Feedback and contributions

Technical feedback, research proposals, and feature requests are welcome through [GitHub Issues](https://github.com/flowdrivenml/finthesis/issues).
