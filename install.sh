#!/usr/bin/env bash
# Install from this checkout without modifying the login shell.
set +x
set -Eeuo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd -- "$root"
source "$root/scripts/install/common.sh"
source "$root/scripts/install/studio.sh"

mode=runtime
environment=production
dry_run=false
stop_studio=false
skip_market_init=false
init_markets=false
launch=true
desktop=none
original_path=$PATH
for option in "$@"; do
  case "$option" in
  --dev)
    [[ $mode != minimal ]] || fail "--minimal and --dev cannot be combined."
    mode=dev
    environment=testing
    ;;
  --minimal)
    [[ $mode != dev ]] || fail "--minimal and --dev cannot be combined."
    mode=minimal
    ;;
  --dry-run) dry_run=true ;;
  --no-launch) launch=false ;;
  --desktop | --remove-desktop)
    [[ $desktop == none ]] || fail "Choose one desktop launcher option."
    desktop=$option
    ;;
  --init-markets) init_markets=true ;;
  --skip-market-init) skip_market_init=true ;;
  --stop-studio) stop_studio=true ;;
  --help | -h)
    usage
    exit 0
    ;;
  *)
    usage >&2
    fail "Unknown option. See ./install.sh --help."
    ;;
  esac
done

if "$skip_market_init" && "$init_markets"; then
  fail "--init-markets and --skip-market-init cannot be combined."
fi
if [[ $desktop == --desktop && $mode == minimal ]]; then
  fail "--desktop requires Studio. Omit --minimal."
fi
if [[ $desktop != none && $(uname -s) != Linux ]]; then
  fail "The desktop launcher is for Linux."
fi

if [[ $desktop == --remove-desktop ]]; then
  if "$dry_run"; then
    printf '  Plan: remove the managed Studio menu entry.\n'
    exit 0
  fi
  ((EUID != 0)) || fail "Run as your regular account."
  python3 "$root/scripts/install/desktop.py" "$root" "$environment" "$desktop"
  exit 0
fi

stage "Platform and tools"
case "$(uname -s)" in
Linux)
  source "$root/scripts/install/linux.sh"
  detect_linux
  ;;
Darwin) source "$root/scripts/install/macos.sh" ;;
*) fail "Unsupported platform. Use Ubuntu, Debian, or macOS." ;;
esac
case "$(uname -m)" in
x86_64 | aarch64 | arm64) ;;
*) fail "Unsupported CPU architecture. Use x86-64 or ARM64." ;;
esac
printf '  %s / %s. Mode: %s. Registry: %s.\n' "$(uname -s)" "$(uname -m)" "$mode" "$environment"

export PATH="$HOME/.local/bin:${CARGO_HOME:-$HOME/.cargo}/bin:$PATH"
if "$dry_run"; then
  print_plan
  exit 0
fi

((EUID != 0)) || fail "Run as the account that will use FinThesis. APT requests elevation separately."
trap 'unexpected_failure "$?"' ERR
trap 'fail "Interrupted. Completed stages are retained; rerun to continue."' INT TERM

native_dependencies
ensure_uv
ensure_rust
need nvim
neovim_version=$(nvim --version | sed -n '1p') || fail "Neovim could not report its version. Check the existing installation."
[[ $neovim_version == NVIM* ]] || fail "The nvim command did not report a Neovim version."
printf '  Verified %s\n' "$neovim_version"

stage "Forge and CLI"
install_forge
check_launchers
stop_studio_before_install
if [[ $mode != minimal ]]; then
  stage "FinThesis Studio and Research"
  build_studio
fi
configure_forge

stage "Managed Engine"
install_engines

stage "SQLite"
source "$root/scripts/install/database.sh"
ensure_database

stage "Installation verification"
ft config show >/dev/null
ft --help >/dev/null
ft --json engine status | "$install_python" "$root/scripts/install/setup.py" engines
if [[ $desktop == none && $(uname -s) == Linux && -f "$root/.install/launcher-root" && ! -L "$root/.install/launcher-root" && $(<"$root/.install/launcher-root") != "$root" ]]; then
  desktop=--repair-desktop
fi
if [[ $desktop != none ]]; then
  "$install_python" "$root/scripts/install/desktop.py" "$root" "$environment" "$desktop"
fi
install_launchers

printf '\nLocal installation complete (%s). SQLite is ready.\n' "$mode"
if "$init_markets"; then
  stage "Market catalogue"
  trap 'printf "Market initialization cancelled. Local installation is complete.\n" >&2; exit 130' INT TERM
  market_init
elif "$skip_market_init"; then
  printf 'Market synchronization skipped.\n'
else
  printf 'Market synchronization deferred. Existing local data is available.\n'
fi
print_next_steps
if should_launch; then
  trap - ERR INT TERM
  printf '\nStarting FinThesis Studio. Press Ctrl+C to stop the server.\n'
  status=0
  "$HOME/.local/bin/ft" --project-root "$root" studio "--$environment" || status=$?
  if [[ $status != 0 && $status != 130 ]]; then
    printf 'Studio exited with status %s. Installation is complete. Run ft studio doctor --%s to diagnose.\n' "$status" "$environment" >&2
  fi
fi
