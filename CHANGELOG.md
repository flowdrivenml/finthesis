# Changelog

## Unreleased

- **Get data** takes US stock bars and trades from Massive (formerly Polygon.io) with your own key, for personal use under rules you accept first. One button deletes everything from Massive.
- Get data has a Kalshi source, used under Kalshi's Developer Agreement.
- **Study** in Studio lists a few people and books worth studying, each with a reason you can check, four small notebooks and the study behind it.
- Discover has a **Chart patterns** category. A category can name exact repositories, and a few projects carry dated notes on their license and on signals that use later candles.
- **Apps** replaces **All tools** and **Toolbox** in Studio. It finds installed tools with their icons, recommends tools by goal and for the open project, installs a reviewed command without `sudo`, adds Python tools to any managed environment, and searches Flathub. Sidebar layouts and page pins are under **Edit sidebar**.
- **Add data** in Studio takes a trade or L2 depth file you already have into Datasets without any configuration. It reads CSV, TSV, JSON, JSON lines, Parquet, Arrow, XLSX, Databento DBN and LOBSTER, inside GZ, ZST, BZ2, XZ, LZ4, ZIP and TAR layers.
- Option markets can be normalized.
- Removed custom canonical schemas. Trades and L2 depth are the supported data types.

## 0.1.0 — 2026-11-25

- First source release of the operational historical workflow. Discover and acquire supported archives, register external recordings, normalize and merge events, and optionally convert quote values.
- Run reusable historical recipes from the CLI or Forge workspace. Browse market metadata, registered datasets, and retained execution reports.
- Discover and inspect Parquet datasets in Python and Jupyter. Read exact values with Arrow or query compatible projections with Polars.
- Standard installation supports Ubuntu, Debian, and supported macOS configurations. Conversion publication currently requires Linux.
