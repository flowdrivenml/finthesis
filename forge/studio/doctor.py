"""Passive inspection, plus one explicit smoke check in a disposable kernel."""

import sqlite3
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory

from forge.shared.database.status import inspect_database
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.lab_profile import diagnostics

PACKAGES = (
    "finthesis",
    "fastapi",
    "uvicorn",
    "marimo",
    "numpy",
    "scipy",
    "matplotlib",
    "altair",
    "plotly",
    "duckdb",
)


def checks(context: ApplicationContext) -> dict[str, str]:
    prefix = Path(sys.prefix)
    assets = Path(__file__).parent / "assets"
    packages: dict[str, str] = {}
    for package in PACKAGES:
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = "missing"
    try:
        state = inspect_database(project_root=context.paths.root, testing=context.testing)
        registry = (
            state.database_id
            if state.initialized and not state.pending and not state.missing_schemas
            else None
        )
    except FinThesisError:
        registry = None
    for name, value in diagnostics().items():
        if isinstance(value, bool):
            packages[name] = "ready" if value else "repair"
        else:
            packages[name] = str(value or "missing")
    managed = prefix.parent.name == ".install"
    profile = (
        ("minimal" if packages["fastapi"] == "missing" else "full")
        if managed
        else "developer or wheel"
    )
    if managed and prefix.name == "dev":
        profile = "dev"
    return {
        "profile": profile,
        "checkout": context.paths.root.name,
        "environment": "Testing" if context.testing else "Production",
        "registry": registry or "unavailable",
        "sqlite": sqlite3.sqlite_version,
        "python": sys.version.split()[0],
        "interpreter": sys.executable,
        "bundle": packages["finthesis"] if (assets / "index.html").is_file() else "missing",
        "language server": "ready" if (prefix / "bin/pylsp").is_file() else "missing",
        "ruff executable": "ready" if (prefix / "bin/ruff").is_file() else "missing",
        **packages,
    }


def smoke() -> None:
    """Never select or execute a user notebook, even when running inside a project."""
    program = """
import sys, nbformat
from nbclient.client import execute
source = 'import sys, forge, polars, pyarrow, optuna\\nassert sys.executable == ' + repr(sys.executable)
book = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(source)])
execute(book,kernel_name="finthesis-research",timeout=30)
"""
    with TemporaryDirectory(prefix="finthesis-doctor-") as directory:
        app = Path(directory) / "probe.py"
        app.write_text("""import marimo
app = marimo.App()

@app.cell
def _():
    import polars as pl
    import pyarrow as pa
    table = pa.table({"value": [1, 2]})
    return pl, table

@app.cell
def _(pl, table):
    total = pl.from_arrow(table)["value"].sum()
    return (total,)

if __name__ == "__main__":
    _, definitions = app.run()
    assert definitions["total"] == 3
""")
        try:
            subprocess.run(
                [sys.executable, "-I", str(app)],
                cwd=directory,
                check=True,
                timeout=60,
                capture_output=True,
            )
            subprocess.run(
                [sys.executable, "-I", "-c", program],
                cwd=directory,
                check=True,
                timeout=60,
                capture_output=True,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise FinThesisError(
                "Disposable notebook check failed. Repair with ./install.sh."
            ) from exc
