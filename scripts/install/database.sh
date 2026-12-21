ensure_database() {
    registry_identity=$("$install_python" "$root/scripts/install/provision.py" migrate "$root" "$environment" "$mf_path")
    printf '  Verified %s database identity and migration history.\n' "$environment"
}
