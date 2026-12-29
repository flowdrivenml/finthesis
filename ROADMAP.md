# FinThesis Roadmap

FinThesis is a local, configuration-driven framework for quantitative financial research. Its goal is to provide a reproducible environment for acquiring, processing, analyzing, and experimenting with financial market data.

The project focuses on historical market data, market microstructure, financial feature engineering, statistical analysis, machine learning, and backtesting.

## Project restructuring

Live market connectivity, static trading instance composition, execution infrastructure and deployment moved to [Latensia](https://github.com/flowdrivenml/latensia). FinThesis retains the offline components needed by the research examples.

On `main`, the installer initializes local SQLite registries. Parquet remains the primary storage format for historical events. The [installation guide](https://flowdrivenml.github.io/finthesis/getting-started/installation/) explains registry selection. Initializing SQLite does **not** import previous PostgreSQL registrations. Keep the original registry and its corresponding files together.

## Completed historical milestones

| Milestone | Status |
| --- | --- |
| Local metadata | SQLite replaced PostgreSQL for catalogue, historical processing, orchestration and registered research metadata. Installation initializes and verifies the registry. |
| Market catalogue and archive acquisition | Operational across Binance, Bybit, OKX, Bitget, and Gate.io, with provider-dependent coverage |
| External data registration | Operational for supported formats and profiles |
| Historical normalization and merge | Operational for supported sources and profiles, with canonical event data, specification evidence, and ordered Parquet outputs |
| Historical pipeline orchestration | Operational from one recipe through archive discovery, managed raw registration, normalization, merge, output verification, and publication registration |
| Optional quote conversion | Operational on Linux for supported routes and reference inputs, with verified output indexing |
| Workflow and dataset inspection | CLI and Studio for recipe execution, retained run reports, and publication inspection |
| Research access | Dataset discovery, exact Arrow reads, and lazy Polars queries for compatible fields |

The [historical pipeline guide](https://flowdrivenml.github.io/finthesis/workflows/pipeline/) describes the operational workflow and its prerequisites.

## Existing research capabilities

These local tools remain available on `main`. Experimental examples establish behavior for their supplied workloads only.

| Area | Existing implementation |
| --- | --- |
| Spectra | Experimental [trade bar replay](https://flowdrivenml.github.io/finthesis/research/replay/) and Rust research components for imbalances, candle geometry, price grids, liquidity changes, cross-market prices and causal arrival estimates |
| Research | [Studio](https://flowdrivenml.github.io/finthesis/workflows/studio/), [marimo](https://flowdrivenml.github.io/finthesis/research/marimo/) and [Jupyter projects](https://flowdrivenml.github.io/finthesis/research/getting-started/), reusable templates, dataset selections, [persistent Optuna studies and explicit registration](https://flowdrivenml.github.io/finthesis/research/studies/) |
| Simulation | [Local replay and simulated execution](https://flowdrivenml.github.io/finthesis/research/replay/) for a bounded spot order fixture with supplied observations |
| Workspace | [Studio](https://flowdrivenml.github.io/finthesis/development/studio/) for projects, datasets, studies, results, and execution history |

## Development roadmap

### Deribit is switched off

Section 11.1(h) of [Deribit's Terms of Service](https://statics.deribit.com/files/TermsofServiceDeribit.pdf)
forbids systematic or automated data collection. Permission has been asked for. Until it is
given, Deribit is not shown, cannot be used and is never asked: not for downloads, the
Instruments list, News, or notebooks made through OpenBB or CCXT. The code is kept.

To switch it on again, take `deribit` out of `forge/shared/switched_off.json` and rebuild
the Studio. The browser tests then need their Deribit examples back, and
`forge/tests/integration/test_switched_off.py` goes.

### M01 — Architectural restructuring

**Status** · Live separation and SQLite migration complete. Follow-up work remains.

- Review compatibility with earlier historical datasets and registry records.
- Simplify repository structure and dependency management.
- Refine installation, configuration, CLI and Studio workflows.
- Extend documentation and regression coverage.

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

## Code in projects

Rust, SQL, Python scripts and your own commands run beside notebooks today. Not yet there:

- **C++.** A starter needs CMake, a compiler and a way to read Parquet. With Arrow that means the `libarrow-dev` and `libparquet-dev` system packages, installed with administrator rights and not offered by every system. It was not tried on a fresh system, so no starter is shown. A C++ program runs today as **Something else**.
- **Go, Julia and R starters.** These also run as **Something else**.
- **A profiling page.** `perf` and Hotspot are listed in **Apps**.
- **Editor plugins.**
- **Windows and macOS.** Running and stopping programs rely on Linux.
- **Remember this.** After a fixed mistake, opening **Add to study** with the code and the reason. Practice joined the main branch while this was being built, so it is not connected yet.

## Community

People who research the same thing find each other through GitHub Discussions. Details and the steps to set it up are in the [developer note](docs/content/development/community.md).

**Works** · Forms for four kinds of posts with ten topics. A job that labels posts and publishes the list of them. **Share this research** in a project: the post is checked, shown, copied and opened in GitHub's form. **Others on this topic**: the whole list is downloaded after a click and searched on the computer, with one switch to turn it off.

**Left** · Set up the categories and labels, and try the form and the job on the real repository. **Try it yourself** is not built yet, though projects can now be run. Describing the data of notebooks made with **Use in Research**.

**Decided** · No server, accounts, profiles, likes, rankings or private messages. Studio sends nothing itself. Data is described and never shared. A key cannot be passed over.

**Open** · Whether GitHub fills a discussion form from its address, and how it writes the chosen topic into a post. Both show only after merging.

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

- Expand on existing local Optuna studies with additional workload integrations.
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

- Extend bounded offline replay to general event-driven historical simulation.
- Bar-based backtesting.
- Transaction costs, fees, and slippage.
- Configurable execution assumptions.
- Portfolio and risk modeling.
- Performance attribution and evaluation.
- Walk-forward analysis.

### Research workspace

- Extend the existing project and notebook templates to additional research workflows.
- Dataset and feature exploration.
- Experiment management.
- Extend existing study and result comparisons across research projects.
- Interactive visualization and reporting.

## Practice

Practice keeps a map of what you know, worked out only from your own answers. These are not built.

- **Notion.** For reading and writing notes, not for practising. Decided: notes go there and back over your own connection, and a line marked "learn this" becomes an idea. Open: which side wins when both changed.
- **Phone.** Decided: Anki first. An app of its own only if that is not enough.
- **Other systems.** Try it on Windows, macOS, Linux, iPhone and Android. The rules about states and dates do not depend on the page, so another app could use them.
- **More languages** for Studio. The texts of Practice stand in one file.
- **Looking in your notebooks**, to suggest "you use `argmin` in three notebooks, do you want to check it?". Decided: only after a click, only as a suggestion, never changing a state. Open: how to tell real use from a name that merely appears.
- **Reading a formula from a picture** of a paper. Today it can be pasted as LaTeX.
- **Sharing cards** with other people.
- **A server for coding agents** (MCP). Today they use `ft practice`, which cannot answer, grade or keep a card.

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
