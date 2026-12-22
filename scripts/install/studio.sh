# Gracefully stop verified Studio and managed notebook servers before
# migrations. Uses the checkout's lifecycle module, so upgrades from an
# ft executable without `studio stop` are handled too.
stop_studio_before_install() {
    local report rc=0
    if [[ $stop_studio == true ]]; then
        printf '  Stopping Studio and managed notebook servers (graceful).\n'
        printf '  Save notebook work first; unsaved edits are not preserved by shutdown.\n'
        python3 "$root/scripts/install/stop_studio.py" "$root" stop ||
            fail "Studio or managed notebook servers did not stop. Run ft studio status, then ft studio stop --all (add --force only for verified processes)."
        return 0
    fi
    report=$(python3 "$root/scripts/install/stop_studio.py" "$root" check) || rc=$?
    if [[ $rc == 0 ]]; then
        return 0
    fi
    printf '%s\n' "$report" >&2
    if [[ -t 0 ]]; then
        printf '  Studio or managed notebook servers hold migration locks. Save notebook work first.\n'
        printf '  Stop them gracefully now? [y/N] '
        local answer
        IFS= read -r answer || answer=n
        case "$answer" in
        y | Y | yes | YES)
            python3 "$root/scripts/install/stop_studio.py" "$root" stop ||
                fail "Studio or managed notebook servers did not stop. Run ft studio status, then ft studio stop --all."
            ;;
        *)
            fail "Installation paused: migration-blocking locks are held. Save notebook work, run ft studio stop --all, or rerun with --stop-studio."
            ;;
        esac
    else
        fail "Migration-blocking locks are held by Studio or managed notebook servers. Save notebook work, run ft studio stop --all, or rerun with --stop-studio."
    fi
}

# Build in a subshell so an installer-provisioned toolchain never changes PATH.
studio_node_version=24.22.0

provision_node() {
    local platform arch archive checksum
    case "$(uname -s)" in
        Linux) platform=linux ;;
        Darwin) platform=darwin ;;
        *) fail "Cannot provision Node on this platform." ;;
    esac
    case "$(uname -m)" in
        x86_64) arch=x64 ;;
        aarch64|arm64) arch=arm64 ;;
        *) fail "Cannot provision Node for this architecture." ;;
    esac
    # Pins from https://nodejs.org/dist/v24.22.0/SHASUMS256.txt
    case "$platform-$arch" in
        darwin-arm64) checksum=6a9724d9b50a5f22b4816cded441b5a8d9ddae546191a5e5b7efa5a5e2ee26d5 ;;
        darwin-x64) checksum=495e3f273c645f3c4677d438304cdfc701729ea5dec5728f5c8e76a2dece4b91 ;;
        linux-arm64) checksum=b7e7991d5407815adfa74a2a9cd4db683552c8ce32ff4a295c22e972849c3f5d ;;
        linux-x64) checksum=28ea0a438de9a13bd7891fd758eee6c7819ee8af5442dfd8d45bd65e56d4228c ;;
    esac
    need tar
    archive="node-v$studio_node_version-$platform-$arch.tar.gz"
    printf '  Downloading Node %s for this build only.\n' "$studio_node_version"
    curl --proto '=https' --tlsv1.2 -fsSL "https://nodejs.org/dist/v$studio_node_version/$archive" -o "$1/$archive" ||
        fail "Install Node $studio_node_version and npm, or restore access to nodejs.org and retry."
    "$install_python" -I -c 'import hashlib,sys
with open(sys.argv[1], "rb") as f:
    sys.exit(hashlib.file_digest(f, "sha256").hexdigest() != sys.argv[2])' "$1/$archive" "$checksum" ||
        fail "The Node download failed checksum verification."
    tar -xzf "$1/$archive" --strip-components=1 -C "$1"
    export PATH="$1/bin:$PATH"
}

build_studio() (
    local tools component fingerprint package
    tools="$studio_node_version"
    for component in studio lab-theme; do
        fingerprint=$("$install_python" -I "$root/scripts/install/builds.py" "$component" "$root" "$tools")
        if [[ $fingerprint == verified ]]; then
            printf '  Reusing verified %s assets.\n' "$component"
            continue
        fi
        if ! have node || [[ $(node --version) != "v$studio_node_version" ]] || ! have npm; then
            scratch=$(mktemp -d "$root/.install/node.XXXXXXXX")
            trap 'rm -rf -- "$scratch"' EXIT
            provision_node "$scratch"
        fi
        printf '  Building %s with Node %s.\n' "$component" "$(node --version)"
        package="$root/studio"
        if [[ $component == lab-theme ]]; then package="$package/lab-theme"; fi
        cd "$package"
        npm ci --include=dev --no-audit --no-fund || fail "Could not install locked dependencies in $package."
        FINTHESIS_LAB_PREFIX="$install_env" npm run build || fail "Build failed in $package. Review the build output and rerun ./install.sh."
        "$install_python" -I "$root/scripts/install/builds.py" "$component" "$root" "$tools" "$fingerprint"
    done
    [[ -s "$root/forge/studio/assets/index.html" ]] || fail "Studio build did not produce the application."
    [[ -s "$root/forge/studio/labextension/package.json" ]] || fail "Missing JupyterLab theme."
    "$install_python" -I -m forge.studio.lab_install
)
