"""Passive inspection, plus one explicit smoke check in a disposable kernel."""

import signal
import sqlite3
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory

from forge.shared.database.status import inspect_database
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import lifecycle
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


# Dedicated exit code the Jupyter probe uses when nbclient reports a cell
# timeout, so it can be distinguished from a generic execution failure.
_JUPYTER_CELL_TIMEOUT_EXIT = 42


def running(context: ApplicationContext) -> dict[str, str]:
    """Read-only account of this checkout's Studio process. Nothing is repaired."""
    report = lifecycle.status(context.paths.root, context.testing)
    port = report["port"]
    owner = lifecycle.state_folder(context.paths.root, context.testing) / "owner"
    held = lifecycle.lock_held(owner)
    ownership = (
        "unverified process"
        if report["state"] == "unverified"
        else "stale record (ignored at next launch)"
        if report["stale_record"]
        else "shared with the other environment"
        if report["shared_process"]
        else "held"
        if held
        else "free"
    )
    result = {
        "studio": str(report["state"]),
        "http": "ready" if port and lifecycle.ready(port) else "not serving",
        "ownership": ownership,
        "notebook servers": str(len(report["notebooks"])),
        "orphaned notebooks": str(len(report["orphaned"])),
    }
    if report["advice"]:
        result["next step"] = str(report["advice"])
    return result


def _run_probe(
    name: str,
    argv: list[str],
    *,
    cwd: str,
    timeout: int,
    remediation: str,
    cell_timeout_exit: int | None = None,
    cell_timeout: int | None = None,
) -> None:
    try:
        subprocess.run(
            argv,
            cwd=cwd,
            check=True,
            timeout=timeout,
            capture_output=True,
        )
    except subprocess.TimeoutExpired:
        raise FinThesisError(
            f"Disposable {name} check timed out after {timeout} seconds. {remediation}"
        ) from None
    except subprocess.CalledProcessError as exc:
        if cell_timeout_exit is not None and exc.returncode == cell_timeout_exit:
            raise FinThesisError(
                f"Disposable {name} check timed out during cell execution "
                f"after {cell_timeout} seconds. {remediation}"
            ) from None
        if exc.returncode < 0:
            try:
                detail = f"terminated by signal {signal.Signals(-exc.returncode).name} (signal {-exc.returncode})"
            except ValueError:
                detail = f"terminated by signal {-exc.returncode}"
        else:
            detail = f"exit status {exc.returncode}"
        raise FinThesisError(f"Disposable {name} check failed ({detail}). {remediation}") from None
    except OSError:
        raise FinThesisError(
            f"Disposable {name} check could not be launched. {remediation}"
        ) from None


def smoke() -> None:
    """Never select or execute a user notebook, even when running inside a project."""
    program = """
import sys, nbformat
from nbclient.client import execute
from nbclient.exceptions import CellTimeoutError
source = 'import sys, forge, polars, pyarrow, optuna\\nassert sys.executable == ' + repr(sys.executable)
book = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(source)])
try:
    execute(book,kernel_name="finthesis-research",timeout=30)
except CellTimeoutError:
    sys.exit(42)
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
        _run_probe(
            "marimo",
            [sys.executable, "-I", str(app)],
            cwd=directory,
            timeout=60,
            remediation=(
                "Check that marimo, polars and pyarrow are installed in this "
                "environment, then repair with ./install.sh."
            ),
        )
        _run_probe(
            "Jupyter notebook kernel",
            [sys.executable, "-I", "-c", program],
            cwd=directory,
            timeout=60,
            remediation=(
                "Check that the finthesis-research kernel and its notebook "
                "dependencies are installed, then repair with ./install.sh."
            ),
            cell_timeout_exit=_JUPYTER_CELL_TIMEOUT_EXIT,
            cell_timeout=30,
        )
