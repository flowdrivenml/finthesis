| Repository | License | Purpose |
|---|---|---|
| [OpenBB V5](https://github.com/openbq-org/OpenBB) | Apache 2.0 | Financial data providers |
| [OpenBB 0xArchive](https://github.com/0xArchiveIO/openbb-0xarchive) | MIT | Hyperliquid and Lighter |
| [Hyperliquid Python SDK](https://github.com/hyperliquid-dex/hyperliquid-python-sdk) | Verify before integration | Native exchange acquisition |


OPENBB

| # | Provider | Source directory | Data |
|---|---|---|---|
| 1 | Deribit | `deribit/` | Crypto derivatives, options, volatility |
| 2 | Cboe | `cboe/` | Equities, options, VIX |
| 3 | CFTC | `cftc/` | Positioning, swaps, derivatives |
| 4 | Nasdaq | `nasdaq/` | Equities, ETFs, crypto, Nordic trades |
| 5 | TMX | `tmx/` | Equities, derivatives, bonds |
| 6 | FINRA | `finra/` | OTC activity, short interest |
| 7 | SEC | `sec/` | Filings, ownership, fundamentals |
| 8 | FRED | `fred/` | Economic time series |
| 9 | Federal Reserve | `federal_reserve/` | Monetary policy, liquidity, banking |
| 10 | ECB | `ecb/` | European monetary data, FX |
| 11 | BLS | `bls/` | Employment, inflation |
| 12 | IMF | `imf/` | International economics, maritime activity |
| 13 | OECD | `oecd/` | Economic indicators and forecasts |
| 14 | Fama-French | `famafrench/` | Academic factors and portfolios |
| 15 | US Government | `government_us/` | Treasury, Congress, agriculture |
| 16 | EIA | `eia/` | Energy and commodity statistics |
| 17 | JODI | `jodi/` | Oil and natural gas |




| Exchange | Markets |
|---|---|
| Hyperliquid | Perpetuals |
| Hyperliquid Spot | Spot |
| Hyperliquid HIP-3 | Builder-deployed perpetuals |
| Hyperliquid HIP-4 | Outcome markets |
| Lighter | Mainnet |
| Lighter Robinhood Chain | Perpetuals and spot |




| Project | What to take | License | Priority |
|---|---|---|---|
| [CCXT](https://github.com/ccxt/ccxt) | Unified API for 100+ cryptocurrency exchanges | MIT | 🔴 Essential |
| [FinanceToolkit](https://github.com/JerBouma/FinanceToolkit) | Financial statements, macroeconomic data, multi-provider acquisition | MIT | 🔴 Essential |
| [FinanceDatabase](https://github.com/JerBouma/FinanceDatabase) | Database of 300,000+ financial instruments | MIT | 🔴 Essential |
| [findatapy](https://github.com/cuemacro/findatapy) | Bloomberg, Eikon, Yahoo and other data connectors | Apache 2.0 | 🔴 Essential |
| [AKShare](https://github.com/akfamily/akshare) | Chinese equities, futures, commodities, bonds and macroeconomics | MIT | 🟠 High |
| [yfinance](https://github.com/ranaroussi/yfinance) | Yahoo Finance historical prices, financials and options | Apache 2.0 | 🟠 High |
| [FinMind](https://github.com/FinMind/FinMind) | Taiwanese financial markets | Apache 2.0 | 🟡 Medium |
| [Dukascopy Python](https://github.com/theorycraft-trading/dukascopy) | Forex and multi-asset tick downloads | Apache 2.0 | 🔴 Essential |
| [QuantConnect LEAN](https://github.com/QuantConnect/Lean) | Data readers, instrument mapping and provider architecture | Apache 2.0 | 🟠 High |
| [FinceptTerminal](https://github.com/Fincept-Corporation/FinceptTerminal) | Extensive financial provider catalogue | AGPL 3.0 | Reference |
| [Cryptofeed](https://github.com/bmoscon/cryptofeed) | Cryptocurrency exchange feed implementations | AGPL 3.0 | Reference |



| Provider | Available data | Delivery | Access |
|---|---|---|---|
| [CryptoHFTData](https://www.cryptohftdata.com/) | Trades, L2, funding, OI, liquidations, mark and index prices | Parquet, REST, S3 | 🟢 Free ([CryptoHFTData][1]) |
| [Lighter AWS](https://docs.lighter.xyz/developers/integration-guides/historical-data) | Trades, hourly OI, mark prices | Daily Parquet | 🟢 Free ([docs.lighter.xyz][2]) |
| [Kraken](https://support.kraken.com/articles/360047543791-downloadable-historical-market-data-time-and-sales-) | Historical trades and OHLCVT | ZIP / CSV | 🟢 Free ([Kraken Support][3]) |
| [Coinbase Exchange](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-trades) | Spot trades and candles | REST | 🟢 Public API ([Coinbase Developer Documentation][4]) |
| [Coinalyze](https://api.coinalyze.net/v1/doc/) | Funding, OI, liquidation aggregates, OHLCV | REST / JSON | 🟢 Free, limited intraday history ([api.coinalyze.net][5]) |
| [CryptoDataDownload](https://www.cryptodatadownload.com/data/) | Multi-exchange spot and derivatives OHLCV | CSV | 🟢 Free, noncommercial ([CryptoDataDownload][6]) |
| [Coin Metrics Community](https://github.com/coinmetrics/data) | Daily blockchain and asset metrics | CSV / ZIP | 🟢 Free, noncommercial ([GitHub][7]) |
| [DefiLlama](https://api-docs.defillama.com/) | TVL, stablecoins, protocol metrics, prices | REST / JSON | 🟡 Free + paid ([DefiLlama][8]) |
| [CoinGecko](https://www.coingecko.com/en/api/pricing) | Asset prices, market capitalization, volume, token metadata | REST / JSON | 🟡 10,000 free calls/month ([Coingecko][9]) |
| [Hyperliquid AWS](https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data) | L2 snapshots, asset contexts, fills, blockchain events | S3 / LZ4 | 🟡 Transfer costs ([hyperliquid.gitbook.io][10]) |

[1]: https://www.cryptohftdata.com/docs?utm_source=chatgpt.com "API Documentation"

[2]: https://docs.lighter.xyz/developers/integration-guides/historical-data?utm_source=chatgpt.com "https://docs.lighter.xyz/developers/integration-guides/historical-data"

[3]: https://support.kraken.com/articles/360047543791-downloadable-historical-market-data-time-and-sales-?utm_source=chatgpt.com "Downloadable Historical Market Data"

[4]: https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-trades?utm_source=chatgpt.com "Get product trades"

[5]: https://api.coinalyze.net/v1/doc/?utm_source=chatgpt.com "Coinalyze API documentation. Free crypto data API."

[6]: https://www.cryptodatadownload.com/data/?utm_source=chatgpt.com "Free Cryptocurrency Historical Data — OHLCV CSV Downloads Since 2017"

[7]: https://github.com/coinmetrics/data?utm_source=chatgpt.com "GitHub - coinmetrics/data: Archives of data produced by coinmetrics.io"

[8]: https://api-docs.defillama.com/?utm_source=chatgpt.com "API Docs"

[9]: https://www.coingecko.com/en/api/pricing?utm_source=chatgpt.com "Crypto API Pricing Plans"

[10]: https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data?utm_source=chatgpt.com "https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data"



| # | Provider | Specialization | Priority |
|---|---|---|---|
| 1 | [Databento](https://databento.com/) | Equities, futures, options, L1/L2/L3, MBO, tick data | 🔴 Essential |
| 2 | [Tardis.dev](https://tardis.dev/) | Historical cryptocurrency trades, order books and market replay | 🔴 Essential |
| 3 | [Massive (Polygon.io)](https://massive.com/) | US equities, options, trades, quotes, bulk files | 🔴 Essential |
| 4 | [ThetaData](https://www.thetadata.net/) | Options tick data, Greeks, open interest, equities | 🔴 Essential |
| 5 | [CoinAPI](https://www.coinapi.io/) | Multi-exchange cryptocurrency trades, L2/L3 | 🟠 High |
| 6 | [Kaiko](https://www.kaiko.com/) | Institutional cryptocurrency market data | 🟠 High |
| 7 | [Crypto Lake](https://crypto-lake.com/) | High-frequency cryptocurrency data in Parquet | 🟠 High |
| 8 | [CoinGlass](https://www.coinglass.com/) | Liquidations, funding, open interest and derivatives | 🟠 High |
| 9 | [CME DataMine](https://www.cmegroup.com/market-data/datamine-historical-data.html) | Exchange-native futures and options microstructure | 🟠 High |
| 10 | [LOBSTER](https://lobsterdata.com/) | Nasdaq order-level academic research datasets | 🟠 High |
| 11 | [LSEG Tick History](https://www.lseg.com/en/data-analytics/market-data/data-feeds/tick-history) | Institutional global tick and packet-level data | 🟡 Enterprise |
| 12 | [Sharadar](https://sharadar.com/) | Point-in-time fundamentals and historical equities | 🟡 Medium | ([databento.com][1])

[1]: https://databento.com/tick-data?utm_source=chatgpt.com "Real-Time & Historical Tick Data with Nanosecond Precision"



## Canonical Data Conversion

### Objective

Introduce a standardized conversion layer that transforms provider-native
historical market data into versioned canonical Parquet datasets.

All downstream components should consume canonical datasets without requiring
provider-specific parsers, decompression logic or additional wrappers.

### Architectural reference

Study NautilusTrader's implementation for architectural inspiration.

- Repository: https://github.com/nautechsystems/nautilus_trader
- Domain models: crates/model
- Provider adapters: crates/adapters
- Arrow serialization: crates/serialization
- Parquet persistence: crates/persistence

Develop an independent implementation aligned with FinThesis and Spectra.
Any direct source-code reuse must undergo a separate LGPL-3.0 license review.

### Processing stages

1. Download original provider archives.
2. Preserve raw archives and acquisition metadata.
3. Decompress and decode provider-specific records.
4. Map records into canonical financial event types.
5. Validate structural and numerical integrity.
6. Serialize into Apache Arrow record batches.
7. Write compressed canonical Parquet files.
8. Register converted datasets and provenance in SQLite.

### Canonical dataset families

- Trades
- Quotes and BBO
- L2 order book snapshots
- L2 incremental updates
- L3 individual order events
- OHLCV candles
- Funding rates
- Open interest
- Liquidations
- Mark prices
- Index prices
- Settlement prices
- Options Greeks
- Instrument specifications
- Corporate actions
- Economic observations

### Design principles

- Implement the conversion layer in Rust.
- Establish explicit, versioned Parquet schemas.
- Preserve exact numerical precision.
- Preserve original timestamp precision and semantics.
- Distinguish exchange timestamps from reception timestamps.
- Preserve sequence numbers and logical message boundaries.
- Support snapshot, incremental and book-clearing semantics.
- Preserve provider, venue and instrument identities separately.
- Support bounded-memory streaming conversion.
- Detect missing, malformed and overlapping data.
- Preserve incomplete segments with appropriate quality flags.
- Maintain source-to-output provenance and checksums.
- Support deterministic and repeatable conversion.
- Keep physical storage schemas independent of computational representations.

### Storage

- Raw archives in their original formats.
- Canonical datasets in Apache Parquet.
- Apache Arrow for intermediate columnar representation.
- Zstandard compression by default.
- SQLite for dataset registration, coverage and provenance.

