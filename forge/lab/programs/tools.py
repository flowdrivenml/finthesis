"""What each language needs here, found without starting anything."""

from __future__ import annotations

import shutil
from importlib.util import find_spec
from pathlib import Path

from pydantic import BaseModel


class Need(BaseModel):
    language: str
    ready: bool
    # Said before a program is made.
    note: str
    # What to do when it is missing. FinThesis installs none of this itself.
    steps: list[str] = []


def cargo() -> str | None:
    found = shutil.which("cargo")
    if found:
        return found
    usual = Path.home() / ".cargo/bin/cargo"
    return str(usual) if usual.is_file() else None


def needs() -> list[Need]:
    rust = cargo()
    duckdb = find_spec("duckdb") is not None
    return [
        Need(
            language="python",
            ready=True,
            note="Uses the project's Python environment.",
        ),
        Need(
            language="rust",
            ready=rust is not None,
            note=(
                "Ready on this computer. The first build downloads about 100 packages from "
                "crates.io, and building a package can run its code. It takes around half a "
                "minute and 320 MB of disk."
                if rust
                else "Cargo, Rust's build tool, is not on this computer."
            ),
            steps=[]
            if rust
            else [
                "Install Rust with rustup, from https://rustup.rs. It needs about 1.5 GB and "
                "no sudo. A C linker (such as gcc) must be there too.",
                "Then restart Studio from a new terminal.",
            ],
        ),
        Need(
            language="sql",
            ready=duckdb,
            note=(
                "Ready. It uses DuckDB, which comes with Studio, and nothing is built."
                if duckdb
                else "DuckDB is not installed in Studio's Python."
            ),
            steps=[] if duckdb else ["Install Studio's packages again with ./install.sh."],
        ),
        Need(
            language="other",
            ready=True,
            note=(
                "Write the commands that build and run it. Go, Julia, R, anything that reads "
                "and writes files. They are never given to a shell."
            ),
        ),
    ]
