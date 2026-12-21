# Local development

Set up a checkout and verify the Python and Rust toolchains before using providers or the testing registry. All commands here start at the repository root unless shown in a subshell.

## Install the toolchains

On a supported Linux or macOS installation, set up the contributor environment. Use the installed launchers for Studio. Keep the `uv run` commands below in their own environment so syncing a subset of dependency groups leaves Studio intact.

```bash
./install.sh --dev --no-launch --skip-market-init
ft studio doctor --testing
```

The development installer selects testing for registry setup, migrations, and local verification. It verifies Rustfmt and Clippy. The development and standard installations can coexist. Forge commands still default to production. Pass `--testing` for testing registry commands, including `ft studio --testing`. The installed browser bundle is built from the checkout. Rerun the same installer after changing Studio assets.

For manual setup, use Python 3.12 or newer linked against SQLite 3.45 or newer, uv, Neovim, and Rust/Cargo 1.89 or newer. The repository has no checked-in Rust toolchain pin or declared Cargo minimum Rust version. The repository root contains the Cargo workspace manifest and shared `Cargo.lock`. Engine remains a package with its own `engine/Cargo.toml`. Managed Engine builds target the host and reject a configured foreign target. Conversion's atomic no-replace publication implementation is Linux-only.

```bash
uv sync --project forge --locked --group dev --group studio
uv run --project forge --no-sync ft --version
rustc --version
cargo --version
```

Check the SQLite library that the project actually loads with `uv run --project forge --no-sync python -c "import sqlite3; print(sqlite3.sqlite_version)"`. The version reported by a standalone SQLite shell can differ.

uv uses the Forge project environment, normally `forge/.venv`. The `dev` group includes pytest, Ruff and Pyright. The `lab` group includes PyArrow, Polars, marimo, JupyterLab and ipykernel. The `studio` group includes `lab`. Keep `--group lab` for inspection or `--group studio` for browser services on commands that sync the environment. Forge installs the `ft` and `finthesis` entry points from the same package. Use `uv run --project forge …` from the checkout to select that environment explicitly. Configuration and paths derive from the checkout or the global `--project-root` argument. [Python project configuration](https://github.com/flowdrivenml/finthesis/blob/main/forge/pyproject.toml) · [Cargo features and targets](https://github.com/flowdrivenml/finthesis/blob/main/engine/Cargo.toml)

Use the [Studio verification guide](studio.md#verify-a-change) to check the frontend, local API and managed editor sessions.

## Check a small baseline

```bash
uv run --project forge --locked --group dev pytest -c forge/pyproject.toml \
  forge/tests/unit/historical/archives/test_source_regressions.py -k observed_bybit_directory_variants
cargo test --locked --manifest-path engine/Cargo.toml \
  --features historical --test historical_normalize depth_boundary::
```

The Python selection exercises three saved Bybit listing variants through an HTTP mock. The Rust selection covers depth boundary checks. Each command should report tests passing with a nonzero number selected. Neither requires provider access nor a registry. Cargo writes to the repository root’s `target/` by default and may download locked dependencies on the first build. See [Testing](testing.md) for wider selections and fixture prerequisites.

## Build the executable Forge will use

```bash
uv run --project forge --locked ft engine build normalize --dry-run
uv run --project forge --locked ft engine build normalize
uv run --project forge --locked ft engine status
```

Use `merge` or `convert` as the explicit target when that stage changes. The default managed build selects normalization. Forge builds approved release targets with `historical,monitor-tui` and installs independent copies under `.bin/`. Cargo's own build output is separate. A direct Cargo test or build leaves Forge's installed executable as it was. `engine status` reports the installed checksum and recorded revision. Compare that revision to the code you intend to exercise, and rebuild after relevant edits. A verified checksum establishes installation integrity. Recorded revision and dirty state are limited source provenance. [Managed Engine implementation](https://github.com/flowdrivenml/finthesis/blob/main/forge/historical/engine/managed.py) · [Engine CLI](../reference/cli/engine.md)

For a headless development build without terminal rendering, run Cargo directly. This example selects the merge binary. Use `finthesis-normalize` or `finthesis-convert` to check the other targets.

```bash
cargo build --locked --manifest-path engine/Cargo.toml --no-default-features \
  --features historical --bin finthesis-merge
```

To include the [native execution monitor](../reference/cli/engine.md#native-execution-monitor), use `--features historical,monitor-tui`. Leave direct builds in Cargo’s target directory. Use the managed build commands above to refresh the installation and its manifest.

### Measure native monitoring

The [monitor benchmark](https://github.com/flowdrivenml/finthesis/blob/main/scripts/benchmark_monitors.py) runs normalization, merge and conversion in a fresh testing registry per trial. Use a Linux development installation with GNU time, built Studio assets, Playwright Chromium and a graphical session with a supported terminal. The test opens real windows. For unattended runs, use a private Xvfb session and a separate D-Bus session.

Build the normalizer, merger and converter twice with the same compiler and release settings. Put the three binaries from each build in separate directories. Pass the `historical` build as `--headless` and the `historical,monitor-tui` build as `--monitor`.

```bash
forge/.venv/bin/python scripts/benchmark_monitors.py \
  --headless HEADLESS_DIR --monitor MONITOR_DIR --rows 25000 --repeat 3
```

The following medians cover three serial trials per mode on a Linux Ryzen 9 9950X, CPUs 8–15, with optimized x86-64 builds, Chromium and Ghostty in Xvfb. Six local fixture archives supplied 150,000 trades per trial. Throughput counts each input trade once across the three passes.

| Mode | Engine elapsed | Engine CPU | Peak Engine RSS | Input rows/s |
| --- | ---: | ---: | ---: | ---: |
| Headless build | 3.39 s | 5.57 s | 167.0 MiB | 44,248 |
| Monitor compiled, off | 3.44 s | 5.60 s | 155.6 MiB | 43,605 |
| Python with native monitor | 3.45 s | 5.65 s | 164.2 MiB | 43,478 |
| Studio | 3.42 s | 5.61 s | 164.4 MiB | 43,860 |
| Studio with native monitor | 3.44 s | 5.66 s | 169.4 MiB | 43,605 |

Elapsed and CPU times sum the three Engine commands. Peak RSS is the largest resident set of any one stage. These measurements exclude acquisition, preparation, registration, browser and terminal emulator resources. The observer process separately used 0.05–0.06 CPU seconds and about 7.2–7.3 MiB. Differences between short runs overlap normal timing variation.

All 15 runs retained 27 pipeline events and reported 75,000 identity valuations, 74,997 conversions and three unavailable valuations. Native runs produced 18 observed frame updates each, including stage boundaries. Studio received a median of six progress snapshots alone and five with the terminal open. Display updates sample the underlying execution and can miss brief phases.

## Local research data

Private projects live under `research/`. On an upgrade, stop notebook and study sessions, back up both trees and [review the migration](../research/migration.md) before running the installer. Keep local research out of Git. Use a disposable checkout for migration tests.

## Set up the testing registry when needed

Use the dedicated [testing registry](../getting-started/installation.md#select-a-sqlite-registry). Run these commands from a disposable checkout when testing changes to registry initialization.

```bash
uv run --project forge --locked ft database migrate --testing
uv run --project forge --locked ft database status --testing
uv run --project forge --locked ft doctor --testing
```

Migration writes to the selected database. Verify purpose `testing` and review pending migrations in the status output. Testing workflows check both the database name and the purpose marker. See [Testing database](testing.md#testing-database-and-artifacts) for fixture behavior. Schema setup needs no provider metadata download. Use the separate [advanced Bybit tutorial](../examples/bybit/manual-normalization.md) when you intend to populate market metadata and acquire archives.

## Verify installer changes

The installer tests use mocked package managers by default. Run them with the
Forge development environment from the checkout:

```bash
uv run --project forge --locked --group dev pytest scripts/install/tests
```

## Build and preview the handbook

Use Node.js 24 and Python 3.12 or newer. Install documentation packages separately from Forge.

```bash
cd docs
npm ci
npx playwright install chromium
npm run verify
npm run dev
```

Open the local preview at `http://localhost:3000/finthesis/` while the development server runs. The production build writes the static export to `docs/out/`. See the [documentation contributor guide](https://github.com/flowdrivenml/finthesis/blob/main/docs/README.md) for navigation, diagrams, validation and publication.

The commands in this handbook work without a clipboard helper. If your shell has `cpout`, use it separately for human-readable output. In Bash or Zsh, enable `set -o pipefail` before piping a check so the check's failure reaches the shell. Keep interactive commands and machine-consumed output in their original form.
