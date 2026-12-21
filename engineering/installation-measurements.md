# FinThesis installation and launch measurements

Ubuntu 26.04 x86-64, Python 3.13.12, uv 0.13.7, Node 24.22, Rust 1.100. Disposable Git archives, isolated user homes, pre-populated offline uv, npm and Cargo dependency caches. Fresh runs created a new virtual environment, build output and SQLite registry. Each install row is one wall-clock sample in seconds on a shared host with other concurrent builds. The baseline explicitly skipped market initialization. The new installer deferred provider synchronization and used --no-launch or a noninteractive shell.

| Checkout | State | Startup | Forge and CLI | Studio and Lab | Engine | SQLite | Verification | Total |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 77d34b5a | Fresh | 0.048 | 4.825 | 5.127 | 38.332 | 0.355 | 1.405 | 50.092 |
| 77d34b5a | Warm | 0.054 | 2.821 | 4.944 | 0.913 | 0.311 | 1.420 | 10.463 |
| Installer only, baseline application | Fresh | 0.046 | 4.712 | 5.406 | 38.344 | 0.389 | 1.562 | 50.459 |
| Installer only, baseline application | Warm | 0.047 | 2.620 | 0.191 | 0.116 | 0.303 | 1.401 | 4.678 |
| 621de7b4 | Fresh | 0.746 | 6.473 | 6.360 | 42.056 | 0.398 | 1.622 | 57.655 |
| 621de7b4 | Warm | 0.051 | 3.274 | 0.206 | 0.120 | 0.347 | 1.519 | 5.517 |
| 621de7b4 | Upgrade from monitor-enabled build | 0.069 | 3.417 | 4.566 | 34.940 | 0.352 | 1.643 | 44.987 |
| 621de7b4 | After upgrade | 0.052 | 3.293 | 0.205 | 0.118 | 0.348 | 1.636 | 5.652 |
| 621de7b4 | Minimal fresh venv, cached Engine | 0.048 | 0.877 | 0 | 0.128 | 0.375 | 1.506 | 2.934 |

Cold installs showed no speedup. Warm verification reused Studio, JupyterLab theme and all three Engine binaries without npm ci or Rust compilation. Upgrading from a monitor-enabled installation rebuilt all three binaries, preserved the registry identity and refreshed the launchers. The integrated upgrade rebuilt Studio and reused the verified JupyterLab theme. Installer-only development checks included Studio source change (8.137 s), damaged index repair (8.271 s), checkout relocation (12.001 s), --dev (7.894 s) and private launcher repair (11.368 s). Edited desktop entries and unrelated launchers were preserved. Desktop entry validation passed.

The installer made zero provider requests by default. A separate outage fixture using --init-markets reached all 14 catalogue scopes and reported failures with exit 3. The installed Studio doctor remained usable afterwards. Provider, enrichment and ranking measurements belong to the separate market service benchmarks.

## Browser launch

The actual CLI used the BROWSER dispatch hook in a pseudo-terminal to launch a fresh headless Playwright browser process each time. The measured interval ends when authenticated Overview and Try synthetic data are visible. Each sample then navigated to Datasets and shut down with Ctrl+C. Empty isolated SQLite registries only.

| Checkout | Browser | CLI to usable samples (s) | Median (s) |
|---|---|---|---:|
| 77d34b5a | Chromium | 1.225, 0.993, 0.942 | 0.993 |
| 621de7b4 | Chromium | 0.934, 0.982, 0.920 | 0.934 |
| 77d34b5a | Firefox | 2.127, 1.835, 1.886 | 1.886 |
| 621de7b4 | Firefox | 1.740, 1.747, 1.763 | 1.747 |

For 621de7b4, one warm interactive installer sample per browser reached a usable page 1.072 s after local installation completed in Chromium and 1.963 s in Firefox (6.307 s and 7.556 s from invocation). Baseline lacked automatic launch. These timings include browser startup. Native desktop dispatch, Firefox Snap and macOS remain unverified.

## Integrated environment verification

uv pip check passed for 153 installed packages in standard mode and 20 in minimal mode. Both launchers worked outside the checkout. Both environments loaded Workflows and MarketData, found bybit_quickstart, and listed five providers. The retired command, forge.tui and Textual were absent. Minimal mode excluded FastAPI, Uvicorn, marimo and JupyterLab. Studio doctor smoke testing passed. The managed finthesis-research Jupyter kernel ran imports, recipe lookup and a top-level await registry check.

A separate warm-browser comparison held an already running Chromium instance constant and created a new context per launch. Across seven alternating pairs after warmup, median invocation to usable Overview went from 722 ms to 754 ms at `60cc5c66`. Dispatch took 439 ms and 421 ms respectively. These samples do not establish a general browser speedup. They test the authenticated handoff under different browser startup conditions.

## Market initialization

These timings measure the underlying market services independently of installation. Each side ran once on a fresh migrated SQLite registry with the normal provider request limits and durable transactions. The HTTP transport returned deterministic provider-shaped responses covering 240 synthetic spot instruments per venue and empty derivatives markets. The real parsers, validation, metadata enrichment, rank calculation and publication ran across 14 scopes. There was no Internet traffic. The comparison covers `77d34b5a` and the market changes in `e70d0664` and `a4191efa`.

| Stage | Before (s) | After (s) |
| --- | ---: | ---: |
| Catalogue collection | 22.716 | 15.134 |
| Historical metadata enrichment | 0.195 | 0.161 |
| Ranking observation collection | 21.306 | 15.122 |
| Ranking calculation and publication | 0.358 | 0.201 |
| Total | 44.575 | 30.618 |

Instrument and observation transformations inside those totals took 44 and 24 ms before, 14 and 7 ms after. Ranking evaluation alone measured 15 and 14 ms. Combined HTTP requests fell from 34 to 30. Sharing OKX results within a collection avoided four requests. Batching reduced explicit SQLite commits from 2,437 to 57. Counts refer to application calls. A bulk write can affect many records. Provider request time includes rate limiting. The fixture cannot measure DNS, connection setup or real exchange latency. Parsing, validation and SQLite I/O were not timed individually.

### Individual catalogue collections

Each row is a separate catalogue-only request for that exchange across its market categories. Concurrent initialization across all venues overlaps work, so these rows do not sum to the preceding total.

| Provider | Before (s) | After (s) | Requests before → after |
| --- | ---: | ---: | ---: |
| Bybit | 10.101 | 10.119 | 3 → 3 |
| Binance | 10.101 | 10.160 | 3 → 3 |
| OKX | 20.123 | 10.124 | 5 → 3 |
| Gate.io | 15.194 | 15.106 | 4 → 4 |
| Bitget | 5.116 | 5.091 | 2 → 2 |

The full CLI fixture took 30.852 s. With current local metadata, `ft init --missing` took 0.231 s and the Bybit spot scope took 0.202 s, both with zero provider requests. The missing-scope operation checks local catalogue readiness. Use the full command for a new statistics and ranking publication.
