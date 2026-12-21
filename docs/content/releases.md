# Releases and changelog

[v0.1.0 — Historical Data Infrastructure](https://github.com/flowdrivenml/finthesis/releases/tag/v0.1.0), published November 25, 2026, is the first official source release. It covers historical acquisition, external file registration, normalization, merge, and optional quote conversion. Forge runs the workflow from a recipe, registers and inspects outputs in the CLI and TUI, and exposes Parquet data to Python and Jupyter.

The [standard installer](getting-started/installation.md) supports Ubuntu, Debian, and supported macOS releases on x86-64 and ARM64. The conversion publication step currently requires Linux. Historical coverage varies by provider, instrument, feed, and date.

## Release history

- [Canonical changelog](https://github.com/flowdrivenml/finthesis/blob/main/CHANGELOG.md) records changes and limitations for each version.
- [GitHub Releases](https://github.com/flowdrivenml/finthesis/releases) provides the official notes, source archives, and release tags.
- [Development roadmap](https://github.com/flowdrivenml/finthesis/blob/main/ROADMAP.md) distinguishes delivered historical workflows from proposed research tools. Follow the installation instructions for your own checkout. The registry and toolchain described here follow the main branch and can differ from a tagged release.

Maintainers can follow the [release procedure](development/releases.md).
