<a id="using-marketforge"></a>

# Using FinThesis

FinThesis turns historical market-data archives into research-ready trade and order-book datasets. Run the historical pipeline from the command line or use the interactive Forge workspace to run recipes, inspect outputs, and review execution history.

## Get your first dataset

[Install FinThesis](getting-started/installation.md) and follow the [Quick Start](getting-started/quickstart.md). The included recipe prepares three UTC days of Bybit BTCUSDT trades and L2 depth. Use the [interactive Forge workspace](workflows/forge-tui.md) to run the recipe and inspect the merged publication.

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

Live trading and production execution belong to Latensia. The [archive](workflows/offline-live.md) preserves the former workspace procedures for historical context.

The broader research agenda includes statistical methods, machine learning, backtesting and strategy research. The workflow documented here ends with data access and inspection. The [research guides](research/index.md) also describe the specific local notebook and study tools available in the checkout.
