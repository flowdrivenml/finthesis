"""Explicit editor selection, format compatibility and non-destructive conversion."""

from pathlib import Path

import pytest

from forge.cli.main import main


def test_research_notebooks(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("marimo")
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace))
    assert main(["research", "init", "liquidity"]) == 0
    create = ["research", "notebook", "liquidity"]
    assert main([*create, "legacy"]) == 0
    assert main([*create, "exploration", "--editor", "marimo"]) == 0
    folder = workspace / "workspace/research/liquidity/notebooks"
    assert (folder / "legacy.ipynb").is_file()
    native = folder / "exploration.py"
    assert native.is_file()
    open_file = ["research", "open", "liquidity", "--notebook"]
    assert main([*open_file, "exploration.py", "--editor", "jupyter"]) == 2
    assert main([*open_file, "../exploration.py"]) == 2
    module = folder / "helpers.py"
    module.write_text("raise RuntimeError('never import modules')")
    assert main([*open_file, "helpers.py"]) == 2
    convert = ["research", "convert", "liquidity"]
    before = native.read_bytes()
    assert main([*convert, native.name, "copy.ipynb"]) == 0
    assert main([*convert, native.name, "../discard.ipynb"]) == 2
    saved = (folder / "copy.ipynb").read_bytes()
    assert main([*convert, native.name, "copy.ipynb"]) == 2
    assert main([*convert, "copy.ipynb", "converted.py"]) == 0
    assert "marimo.App" in (folder / "converted.py").read_text()
    assert native.read_bytes() == before
    assert (folder / "copy.ipynb").read_bytes() == saved
