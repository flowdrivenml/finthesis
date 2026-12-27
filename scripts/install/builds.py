"""Verify installed artifacts against their inputs before reusing a build."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path


def digest(paths: Iterable[Path], settings: object = None) -> str:
    """Bind names and bytes independently of file mtimes."""
    result = hashlib.sha256(json.dumps(settings, sort_keys=True).encode())
    for path in sorted(paths):
        if path.is_file():
            result.update(os.fsencode(path) + b"\0")
            with path.open("rb") as source:
                result.update(hashlib.file_digest(source, "sha256").digest())
    return result.hexdigest()


def matches(path: Path, value: str) -> bool:
    return (
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_size == 64
        and path.read_bytes() == value.encode()
    )


def record(path: Path, value: str) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as file:
        file.write(value.encode())
        file.close()
        Path(file.name).replace(path)


def frontend_inputs(root: Path, prefix: Path, component: str, tools: str) -> str:
    app = root / "studio"
    if component == "studio":
        files = [
            *app.glob("*.*"),
            *(app / "src").rglob("*"),
            *(app / "public").rglob("*"),
            *(root / "docs/content/assets/branding").rglob("*"),
        ]
    else:
        files = [
            *(app / "lab-theme").glob("*.*"),
            prefix / "share/jupyter/lab/static/package.json",
            root / "docs/content/assets/branding/tokens.css",
            *(root / "docs/content/assets/branding/fonts").rglob("*"),
        ]
    return digest(files, tools)


def frontend(root: Path, component: str, tools: str, previous: str | None) -> None:
    """Only store a fingerprint after the builder succeeds on unchanged inputs."""
    inputs = frontend_inputs(root, Path(sys.prefix), component, tools)
    output = (
        root / "forge/studio" / ("assets" if component == "studio" else "labextension")
    )
    if output.is_symlink():
        raise ValueError(f"Refusing to build into a linked directory: {output}")
    stamp = root / ".install" / f"{component}.sha256"
    entry = output / ("index.html" if component == "studio" else "package.json")
    complete = entry.is_file() and entry.stat().st_size > 0
    combined = digest(output.rglob("*"), inputs)
    if previous is None:
        print("verified" if complete and matches(stamp, combined) else inputs)
    elif not complete:
        raise ValueError(f"Incomplete {component} build: missing {entry.name}.")
    elif inputs != previous:
        raise ValueError(
            f"{component} sources changed during installation. Rerun ./install.sh."
        )
    else:
        record(stamp, combined)


def engine_inputs(root: Path, compiler: str) -> str:
    cwd = root / "engine"
    home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    configs = [home, *(directory / ".cargo" for directory in (cwd, *cwd.parents))]
    inputs = [
        root / "Cargo.toml",
        root / "Cargo.lock",
        cwd / "Cargo.toml",
        cwd / "build.rs",
        *(cwd / "src").rglob("*"),
        *(config / name for config in configs for name in ("config", "config.toml")),
        root / "forge/historical/engine/managed.py",
    ]
    flags = {
        key: value
        for key, value in os.environ.items()
        if key.startswith(("CARGO_BUILD_", "CARGO_PROFILE_", "CARGO_TARGET_", "RUST"))
        or key in ("CC", "CFLAGS", "CXX", "CXXFLAGS", "CARGO_ENCODED_RUSTFLAGS")
    }
    rustc = subprocess.check_output([compiler, "-vV"], text=True, cwd=cwd, timeout=20)
    cargo = subprocess.check_output(
        ["cargo", "--version"], text=True, cwd=cwd, timeout=20
    )
    return digest(inputs, [compiler, rustc, cargo, flags])


def install_engines(root: Path) -> None:
    from forge.historical.engine import managed
    from forge.shared.paths import ProjectPaths

    def compatible(binary: Path, target: managed.Target) -> bool:
        smoke = managed.supervised([str(binary), *target.smoke], cwd=root)
        return (
            smoke.returncode == 0
            and target.smoke_expected in smoke.stdout
            and "--runtime-settings" in smoke.stdout
            and "--tui" in smoke.stdout
        )

    paths = ProjectPaths.resolve(root=root)
    inventory = {item["target"]: item for item in managed.inventory(paths)["targets"]}
    compiler = managed.plan(paths, managed.TARGETS["normalize"])["compiler"]
    inputs = engine_inputs(root, compiler)
    for name in ("normalize", "merge", "convert"):
        target = managed.TARGETS[name]
        entry = inventory[name]
        stamp = root / ".install" / f"engine-{name}.sha256"
        binary = Path(entry["path"])

        if (
            entry["status"] == "verified"
            and matches(stamp, digest([binary], inputs))
            and compatible(binary, target)
        ):
            print(f"  {name} already installed and verified.", flush=True)
            continue
        print(f"  Building {name}…", flush=True)
        managed.build(paths, target)
        managed.verified(paths, name)
        if not compatible(binary, target):
            raise ValueError(f"{name} failed its runtime compatibility check.")
        if inputs != engine_inputs(root, compiler):
            raise ValueError(
                "Engine inputs changed during installation. Rerun ./install.sh."
            )
        record(stamp, digest([binary], inputs))
        print(f"  Built and verified {name}.", flush=True)


if __name__ == "__main__":
    try:
        component, checkout, *args = sys.argv[1:]
        if component == "engine":
            from forge.shared.errors import FinThesisError

            try:
                install_engines(Path(checkout))
            except FinThesisError as error:
                sys.exit(str(error))
        elif component in {"studio", "lab-theme"}:
            frontend(
                Path(checkout), component, args[0], args[1] if len(args) > 1 else None
            )
        else:
            raise ValueError("Unknown build component.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
