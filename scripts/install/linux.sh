# Debian and Ubuntu package management.

native_manager=APT
apt_refreshed=false

detect_linux() {
    local release="${1:-/etc/os-release}" id
    [[ -r "$release" ]] || fail "Cannot identify the Linux distribution."
    id=$(awk -F= '$1 == "ID" {gsub(/"/, "", $2); print $2; exit}' "$release")
    case "$id" in
        ubuntu|debian) printf '  Linux distribution: %s\n' "$id" ;;
        *) fail "This Linux distribution is unsupported. Use Ubuntu or Debian." ;;
    esac
    need apt-get
}

apt_install() {
    (( $# > 0 )) || return 0
    need sudo
    if ! "$apt_refreshed"; then
        sudo apt-get update
        apt_refreshed=true
    fi
    sudo apt-get install -y "$@"
}

native_dependencies() {
    local -a packages
    packages=()
    have git || packages+=(git)
    have curl || packages+=(curl ca-certificates)
    have nvim || packages+=(neovim)
    have cc && have make || packages+=(build-essential)
    have pkg-config || packages+=(pkg-config)
    if [[ $mode == dev ]] && ! have node; then packages+=(nodejs); fi
    if [[ -n ${packages[*]-} ]]; then apt_install "${packages[@]}"; fi
}
