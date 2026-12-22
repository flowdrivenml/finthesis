# Shared helpers. Keep compatibility with macOS Bash 3.2.

stage_name="arguments"
stage() { stage_name=$1; printf '\n%s\n' "$1"; }
fail() { printf 'FinThesis installer [%s]: %s\n' "$stage_name" "$*" >&2; exit 1; }
unexpected_failure() {
    printf 'FinThesis installer [%s]: command failed (exit %s). Earlier completed stages are retained. Resolve the error above and rerun.\n' "$stage_name" "$1" >&2
    exit 1
}
have() { command -v "$1" >/dev/null 2>&1; }
need() { have "$1" || fail "Cannot find $1 on PATH. Install it or make it available and retry."; }

usage() {
    cat <<'HELP'
Usage: ./install.sh [--dev | --minimal] [--dry-run] [--no-launch]
                    [--skip-market-init | --init-markets] [--desktop | --remove-desktop]
  Default             Set up local Studio, Python, marimo, JupyterLab, CLI and Engine.
                      Open Studio on an interactive desktop. Defer provider collection.
  --minimal           Install the CLI, core Python API and managed Engine only.
  --dev               Add contributor tools and select the testing registry.
  --no-launch         Finish without starting Studio.
  --desktop           Add a Linux application menu entry for the selected registry.
  --remove-desktop    Remove this installation's Linux application menu entry.
  --dry-run           Inspect executable availability and print the plan.
  --init-markets      Request full provider collection, enrichment and rankings.
  --skip-market-init  Explicitly skip provider collection and rankings.
  --stop-studio       Gracefully stop verified Studio and managed notebook
                      servers before migrations (never force-closes).
  --help              Show this help.
HELP
}

print_plan() {
    for executable in python3 uv rustc cargo nvim git; do
        if have "$executable"; then
            printf '  Found %s; will check compatibility.\n' "$executable"
        else
            printf '  %s is absent; will install it if needed.\n' "$executable"
        fi
    done
    printf '  Plan: native dependencies via %s, locked Forge %s environment, managed normalize/merge/convert.\n' "$native_manager" "$mode"
    if [[ $mode != minimal ]]; then
        printf '  Plan: Studio and Lab groups. Build with Node %s and npm, provisioned temporarily if needed.\n' "$studio_node_version"
    fi
    if [[ $mode == dev ]]; then
        printf '  Plan: dev group, Rust formatting/lint components.\n'
    fi
    printf '  Plan: initialize, migrate and verify the %s SQLite registry in data/database.\n' "$environment"
    if "$init_markets"; then
        printf '  Plan: initialize %s market metadata and rankings.\n' "$environment"
    elif "$skip_market_init"; then
        printf '  Plan: skip market initialization.\n'
    else
        printf '  Plan: defer market synchronization.\n'
    fi
    if [[ $desktop != none ]]; then printf '  Plan: %s.\n' "$desktop"; fi
    if should_launch; then printf '  Plan: open Studio after installation.\n'; fi
    printf 'Dry run complete. No changes made.\n'
}

bootstrap() {
    local script
    script=$(mktemp "${TMPDIR:-/tmp}/finthesis-install.XXXXXXXX")
    # Download separately so a failed transfer cannot pass a partial script to sh.
    if ! curl --proto '=https' --tlsv1.2 -fLsS "$1" -o "$script"; then
        unlink "$script"
        fail "Could not download the tool bootstrap. Check HTTPS access and retry."
    fi
    shift
    if ! "$@" "$script"; then
        unlink "$script"
        fail "Tool bootstrap failed. Resolve its diagnostics and retry."
    fi
    unlink "$script"
    hash -r
}

ensure_uv() {
    if ! have uv; then
        bootstrap https://astral.sh/uv/install.sh env UV_NO_MODIFY_PATH=1 UV_INSTALL_DIR="$HOME/.local/bin" sh
    else
        printf '  Reusing uv.\n'
    fi
    need uv
    uv --version
}

rust_bootstrap() {
    sh "$1" -y --profile minimal --default-toolchain stable --no-modify-path
}

ensure_rust() {
    if ! have rustc && ! have cargo && ! have rustup; then
        bootstrap https://sh.rustup.rs rust_bootstrap
    elif have rustup && ! rustup which rustc >/dev/null 2>&1; then
        local installed
        installed=$(rustup toolchain list --quiet)
        if [[ -z $installed || $installed == "no installed toolchains" ]]; then
            rustup toolchain install stable --profile minimal
            rustup default stable
        else
            fail "Rustup has installed toolchains but none selected here. Select a compatible toolchain and retry."
        fi
    else
        printf '  Reusing Rust toolchain.\n'
    fi
    need rustc
    need cargo
    local version major minor
    version=$(rustc --version) || fail "Rust is not usable. Select a compatible toolchain with rustup and retry."
    [[ $version =~ ^rustc\ ([0-9]+)\.([0-9]+)\. ]] || fail "Cannot determine the Rust version."
    major=${BASH_REMATCH[1]}
    minor=${BASH_REMATCH[2]}
    (( major > 1 || (major == 1 && minor >= 89) )) ||
        fail "Rust 1.89 or later is required by the locked Engine dependencies. Update the selected toolchain and retry."
    command cargo --version
    if [[ $mode == dev ]]; then
        if have rustup && rustup which rustc >/dev/null 2>&1; then
            cargo fmt --version >/dev/null 2>&1 || rustup component add rustfmt
            cargo clippy --version >/dev/null 2>&1 || rustup component add clippy
        fi
        command cargo fmt --version || fail "Install rustfmt for the active toolchain."
        command cargo clippy --version || fail "Install Clippy for the active toolchain."
    fi
}

install_forge() {
    if [[ -L "$root/.install" || ( -e "$root/.install" && ! -d "$root/.install" ) ]]; then
        fail "The checkout's .install path must be a real directory."
    fi
    install_env="$root/.install/$mode"
    ft_path="$install_env/bin/ft"
    install_python="$install_env/bin/python"
    if [[ -L "$install_env" || ( -e "$install_env" && ! -f "$install_env/pyvenv.cfg" ) ]]; then
        fail "The selected installer environment is not a virtual environment owned by this layout."
    fi
    local python
    if [[ -f "$install_env/pyvenv.cfg" ]]; then
        # Switching the Python minor release can recreate a venv, including
        # user-installed kernels. Keep the existing interpreter on upgrades.
        python="$install_python"
        "$python" -I -c 'import sqlite3,sys; sys.exit(sys.version_info < (3,12) or sqlite3.sqlite_version_info < (3,45))' ||
            fail "Preserve or move the incompatible environment at $install_env before reinstalling."
    elif ! python=$(uv python find '>=3.12') || ! "$python" -c 'import sqlite3,sys; sys.exit(sqlite3.sqlite_version_info < (3,45))'; then
        uv python install 3.13
        python=$(uv python find --managed-python 3.13)
    fi
    "$python" -c 'import sys,sqlite3; assert sys.version_info >= (3, 12) and sqlite3.sqlite_version_info >= (3,45)' || fail "Python 3.12+ with SQLite 3.45+ is required."
    local -a groups
    groups=(--no-default-groups)
    if [[ $mode == dev ]]; then
        groups+=(--group dev)
    fi
    if [[ $mode != minimal ]]; then
        groups+=(--group studio)
    fi
    if [[ -f "$install_env/pyvenv.cfg" ]]; then
        local pth
        for pth in "$install_env"/lib/python*/site-packages/_finthesis.pth; do
            if [[ -f $pth && ! -L $pth && $(cat "$pth") != "$root" ]]; then
                printf '  Refreshing entry points after checkout relocation.\n'
                # Older releases recorded their absolute path only in the
                # editable install. Preserve that evidence before uv rewrites it.
                local marker="$root/.install/launcher-root"
                if [[ ! -e $marker && ! -L $marker ]]; then
                    (set -o noclobber; printf '%s' "$(<"$pth")" > "$marker")
                fi
                groups+=(--reinstall)
                break
            fi
        done
    fi
    UV_PROJECT_ENVIRONMENT="$install_env" uv sync --project "$root/forge" --locked --python "$python" "${groups[@]}"
    if ! verify_forge; then
        printf '  Repairing incomplete environment from the lockfile.\n'
        UV_PROJECT_ENVIRONMENT="$install_env" uv sync --project "$root/forge" --locked --python "$python" "${groups[@]}" --reinstall
        verify_forge
    fi
}

verify_forge() {
    ft --version || return 1
    "$install_env/bin/finthesis" --version >/dev/null || return 1
    if [[ $mode != minimal ]]; then
        "$install_env/bin/jupyter" lab --version || return 1
        "$install_python" -I -c 'import fastapi, uvicorn, ipykernel, polars, pyarrow, optuna, mlflow, optuna_integration, optuna_dashboard, pylsp, jupyter_lsp, jupyterlab_code_formatter, marimo, numpy, scipy, matplotlib, altair, plotly, duckdb' || return 1
        "$install_env/bin/ruff" --version || return 1
    fi
    if [[ $mode == dev ]]; then
        "$install_python" -I -c 'import pytest, pytest_asyncio' || return 1
        "$install_env/bin/pyright" --version
    fi
}

ft() { "$ft_path" --project-root "$root" "$@"; }

configure_forge() {
    "$install_python" "$root/scripts/install/setup.py" workspace "$root"
}

check_launchers() {
    "$install_python" "$root/scripts/install/setup.py" check-launchers "$root" "$mode"
}

install_launchers() {
    "$install_python" "$root/scripts/install/setup.py" launchers "$root" "$mode"
    "$HOME/.local/bin/ft" --help >/dev/null
    "$HOME/.local/bin/finthesis" --help >/dev/null
}

install_engines() {
    "$install_python" -I "$root/scripts/install/builds.py" engine "$root"
}

market_init() {
    local rc=0
    "$install_python" "$root/scripts/install/provision.py" initialize "$root" "$environment" "$ft_path" "$registry_identity" || rc=$?
    if [[ $rc != 0 ]]; then
        printf '  Market initialization failed or incomplete (exit %s). Local installation and migrations completed.\n' "$rc" >&2
        print_next_steps >&2
        if [[ $rc == 130 ]]; then exit 130; fi
        exit 3
    fi
    printf '  Market catalogue and rankings ready.\n'
}

should_launch() {
    "$launch" && [[ $mode != minimal && -z ${CI-} && -z ${SSH_CONNECTION-} && -t 0 && -t 1 ]] || return 1
    case "$(uname -s)" in
        Linux) [[ -n ${DISPLAY-} || -n ${WAYLAND_DISPLAY-} ]] ;;
        Darwin) [[ $(stat -f %u /dev/console) == "$EUID" ]] ;;
        *) return 1 ;;
    esac
}

print_next_steps() {
    local resolved
    resolved=$(PATH="${original_path:-$PATH}" type -P ft || :)
    if [[ $resolved != "$HOME/.local/bin/ft" ]]; then
        printf 'Use ~/.local/bin/ft directly or put it first on PATH in your shell:\n'
        case "${SHELL-}" in
            */fish) printf '  fish_add_path --prepend "$HOME/.local/bin"\n' ;;
            *) printf '  export PATH="$HOME/.local/bin:$PATH"\n' ;;
        esac
    fi
    if [[ $mode != minimal ]]; then
        printf 'Open Studio: ft studio --%s\n' "$environment"
    fi
    printf 'CLI: ft --help\nFull market synchronization: ft init --%s\n' "$environment"
    if [[ $mode == dev ]]; then
        printf 'Development tools: %s/bin\nDocumentation setup: %s/docs/README.md\n' "$install_env" "$root"
    fi
}
