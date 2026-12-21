# Homebrew dependencies on Intel and Apple Silicon.

native_manager=Homebrew

find_brew() {
    local candidate
    if have brew; then return; fi
    for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
        if [[ -x "$candidate" ]]; then
            export PATH="${candidate%/*}:$PATH"
            return
        fi
    done
    return 1
}

brew_bootstrap() { /bin/bash "$1"; }

native_dependencies() {
    if ! xcode-select -p >/dev/null 2>&1; then
        xcode-select --install
        fail "Finish installing the Apple command-line tools in the system dialog, then rerun."
    fi
    if ! find_brew; then
        local choice
        printf 'Homebrew is required. Run the official Homebrew installer now? [y/N] ' > /dev/tty 2>/dev/null ||
            fail "Install Homebrew from https://brew.sh/ and rerun."
        read -r choice < /dev/tty || fail "Homebrew installation needs confirmation."
        case "$choice" in
            y|Y|yes|YES) bootstrap https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh brew_bootstrap ;;
            *) fail "Install Homebrew from https://brew.sh/ and rerun." ;;
        esac
        find_brew || fail "Homebrew was not found after bootstrap. Follow its setup instructions and retry."
    fi
    local -a packages
    packages=()
    have nvim || packages+=(neovim)
    have pkg-config || packages+=(pkgconf)
    have git || packages+=(git)
    have curl || packages+=(curl)
    if [[ $mode == dev ]] && ! have node; then packages+=(node); fi
    if [[ -n ${packages[*]-} ]]; then brew install "${packages[@]}"; fi
}
