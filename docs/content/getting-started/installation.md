# Installation

## Standard installation

On Ubuntu, Debian, or a Homebrew-supported macOS release, clone the repository and run:

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

On an interactive desktop the installer reports completion, starts FinThesis Studio in the foreground and opens your default browser. Save notebooks before pressing Ctrl+C to stop the session. Later, run `ft studio` to start or reopen it. Check the registry on **Overview** before creating data. The [Studio guide](../workflows/studio.md) takes a merged publication through to a notebook in FinThesis Research.

The installer supports x86-64 and ARM64. Run it as your regular user. Ubuntu and Debian may request `sudo` for packages. On macOS, finish the Apple command-line tools installation and rerun if prompted. The installer asks before bootstrapping Homebrew. It does not run Homebrew as root.

The installer verifies or installs Neovim, Python 3.12 or newer, uv, and Rust/Cargo. The Python interpreter must link against SQLite 3.45 or newer for ordered JSON aggregates. If the selected interpreter lacks that support, the installer tries a uv-managed Python 3.13 and checks again. The current locked Engine requires Rust 1.89 or newer. It synchronizes Forge in `.install/runtime` and builds and checksums the managed normalize, merge, and convert binaries through Forge. The installer creates a new Forge configuration with `presentation.editor = "nvim"` when there is no existing configuration. Existing editor settings, Neovim configuration, and plugins are preserved. Conversion’s atomic publication step currently requires Linux.

The standard installation includes Studio, marimo and managed JupyterLab. The installer uses a pinned Node.js toolchain to build the browser assets and can provision it temporarily from a verified archive. Running Studio needs no separate Node server. The installer creates missing Engine runtime files for normalization, merge, conversion and pipeline under `data/.config/engine/`. It preserves existing files.

It installs the `ft` and `finthesis` entry points under `~/.local/bin`. If they are missing from your PATH, add that directory using your shell’s setup or run `~/.local/bin/ft` directly. An occupied launcher path is reported and left alone. Installed launchers work outside the checkout. To choose another workspace explicitly, pass `--project-root PATH` before the command.

When upgrading, run the installer in your existing checkout. It retires obsolete launcher links owned by this installation. Update scripts and shell profiles to use `ft` or `finthesis` and `FINTHESIS_PROJECT_ROOT`. Python notebooks still import `forge`. Check the registry UUID and the configured data root before running any processing. Preserve retained reports, publication manifests and reviewed notebooks unchanged.

For the development installer and testing registry, see [contributor setup](../development/setup.md).

## Installer options and results

| Option | Behavior |
| --- | --- |
| Default | Install Studio, marimo, JupyterLab, CLI, [Python workflows](../python/index.md) and Engine under the standard profile. Set up production. |
| `--dev` | Include Studio, both editors and contributor tools in `.install/dev`. Set up testing. Launch with `ft studio --testing`. |
| `--minimal` | Set up production with the CLI, core Python workflow API and Engine in `.install/minimal`. Excludes Studio and both notebook editors. |
| `--dry-run` | Inspect the platform and available executables, then print planned stages without making changes. |
| `--no-launch` | Finish installation without starting Studio. CI, noninteractive, headless and minimal installations skip launch automatically. |
| `--desktop` | Add a FinThesis Studio application menu entry on Linux. Use `--remove-desktop` to remove the managed entry. |
| `--init-markets` | Explicitly collect the full catalogue, enrich specifications and publish rankings. Requires network access. |
| `--skip-market-init` | Finish local setup and database migrations without collecting provider metadata or building rankings. |
| `--help` | Show usage. |

Use one profile per invocation. Run `./install.sh` again to upgrade a minimal installation. The installer refuses to redirect full launchers to a minimal profile. A development installation initializes testing, but commands still default to production.

Local installation and catalogue readiness are independent. Standard installation defers market synchronization. Studio can open existing datasets offline. Use **Markets** or initialize the scope needed for the Bybit example.

```bash
ft init --exchange bybit --market linear --missing
```

With `--missing`, Forge checks full-scope observations for this registry, including membership, collection version and freshness. A successful scope less than 24 hours old can be reused. Omit `--missing` to refresh it explicitly. Run `ft init` for the full catalogue and rankings. A partial or failed `--init-markets` exits with status 3 while leaving the local installation usable. Do not combine the two market options.

Rerun the same installer after updating or moving a checkout. It checks managed artifacts, rebuilds changed components and retains existing configuration and data. If a browser cannot open, the installation remains complete. Use `ft studio --no-browser` for a short-lived sign-in link on this machine. Do not share that link. Launch again to get a new link if it expires.

When your shell cannot find the installed command, check `~/.local/bin/ft --version`. For Bash or Zsh, use `export PATH="$HOME/.local/bin:$PATH"` in the current terminal. In Fish, use `fish_add_path ~/.local/bin`. The installer leaves shell configuration alone.

<a id="use-an-existing-postgresql-server"></a>
<a id="postgresql-credentials"></a>

## Select a SQLite registry

Forge stores registry metadata in a local file under the checkout. The default production file is `data/database/finthesis.sqlite3`. Select `--testing` for `data/database/finthesis_test.sqlite3`. These paths are relative to the project root even if you customize the data storage root. The CLI accepts `--project-root PATH` before the command.

Upgrades continue using an existing registry or Forge settings file under its original name in place. If both old and new names exist for the same file, stop all writers and resolve the conflict before retrying. Never rename a running SQLite database or separate it from its write-ahead log. [Compare the old and new names](../maintenance/database.md#identify-the-registry-before-upgrading) before restoring a backup.

Each file carries its own registry UUID, purpose and migration history. Numeric publication and file IDs are local to that identity. Select the same environment throughout a workflow. Testing can still download data and write managed files.

No database service or connection password is required. Preserve any previous PostgreSQL registry and its corresponding artifacts separately. Initializing a new SQLite file does not transfer historical registrations.

### Inspect a database

Use `ft database status` for production or `ft database status --testing` for testing. A missing file is uninitialized. Status inspects the registry without creating it. Review the selected name and purpose before writing. Run `ft database migrate --testing` to initialize or update a testing registry, then repeat the status check. Stop on a purpose or migration checksum mismatch. Never edit identity records to make a check pass.

## Manual installation

These commands set up the CLI, core Python API and Engine. For the browser and managed kernel, use the standard installer above. Install Neovim, Python 3.12 or newer with SQLite 3.45 or newer, uv, Rust 1.89 or newer and the native compiler tools.

```bash
uv sync --project forge --locked --no-default-groups
uv run --project forge --locked --no-default-groups ft engine build normalize
uv run --project forge --locked --no-default-groups ft engine build merge
uv run --project forge --locked --no-default-groups ft engine build convert
```

Use the environment's executable directly or prefix the commands below with
`uv run --project forge --locked --no-default-groups`. For a production registry,
review its status before applying migrations or initializing market data.

```bash
ft database status
ft database migrate --production
```

### Inspection and notebook tools

Standard and development installations include PyArrow for `ft datasets schema` and `ft datasets head`, plus Polars, Optuna, marimo, JupyterLab and the FinThesis Research kernel. After a minimal install, rerun `./install.sh` to add these tools. For an independent manual environment, use the [locked Lab group](../research/getting-started.md#open-a-checkout-notebook).

## Verify and troubleshoot

Run `ft normalize profiles list` to inspect the installed normalization catalogue locally. Before compiling a custom profile, check the managed normalizer with `ft engine status`. The [profile authoring guide](../workflows/normalization/author-profile.md) covers the draft and validation steps.

```bash
ft --help
nvim --version | head -n 1
ft config show
ft engine status
ft database status
```

Check that all three Engine targets are verified. On a full installation run `ft studio doctor` to check the registry, browser bundle, kernel and editor tools. See [Studio recovery](../workflows/studio.md#diagnose-and-repair) for the disposable execution test.

- If `ft` is unavailable, use the absolute launcher path and check which installation your PATH selects.
- If a configured registry is rejected, check the workspace, file permissions, database name, purpose, and migration history before retrying. See [database troubleshooting](../maintenance/index.md#find-the-failing-boundary).
- If a newer toolchain is required, update the active toolchain deliberately, then rerun. A verified binary with an unsupported runtime option needs a managed rebuild using the current checkout.

Continue with the [Quick Start](quickstart.md).
