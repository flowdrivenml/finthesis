"""Execute the downloadable marimo workflows in a disposable, managed testing registry."""

import asyncio
import runpy
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from forge.shared.paths import ProjectPaths
from forge.workflows import Workflows

pytestmark = [pytest.mark.integration, pytest.mark.database]
ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs/content/examples"
NOTEBOOKS = EXAMPLES / "notebooks/workflows"


def test_reactive_examples(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("marimo")
    pytest.importorskip("polars")
    pytest.importorskip("pyarrow")
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace))
    identity = asyncio.run(Workflows.open(testing=True).registry_id())
    monkeypatch.setenv("FINTHESIS_RESEARCH_REGISTRY", "testing:" + identity)
    monkeypatch.setenv("FINTHESIS_RESEARCH_DATA_ROOT", str(workspace / "data"))
    paths = ProjectPaths.resolve(root=workspace)
    paths.pipeline_config_dir.mkdir(parents=True)
    (paths.engine_config_dir).mkdir()
    shutil.copy2(
        ProjectPaths.resolve(root=ROOT).pipeline_config_dir / "bybit_quickstart.toml",
        paths.pipeline_config_dir,
    )
    shutil.copytree(EXAMPLES / "catalogue", workspace / "docs/content/examples/catalogue")
    for name in ("normalize", "merge", "convert", "pipeline"):
        default = "publication" if name in {"merge", "convert"} else name
        shutil.copy2(
            ROOT / f"scripts/install/runtime/{default}.toml",
            paths.engine_config_dir / f"{name}.toml",
        )

    apps: dict[str, Any] = {}
    definitions: dict[str, Any] = {}
    for path in sorted(NOTEBOOKS.glob("*.py")):
        name = path.stem[:2]
        app = runpy.run_path(str(path))["app"]
        apps[name] = app
        _, state = app.run()
        assert state["ft"].testing
        definitions[name] = state
    assert len(definitions) == 10
    from docs.content.examples.notebooks.dataset_fixtures import PRICE

    assert "sample" not in definitions["01"] and "events" not in definitions["03"]
    assert len(definitions["02"]["basket"].requests) == 2
    assert "plan" not in definitions["05"]
    source_path = SimpleNamespace(value=str(EXAMPLES / "catalogue/synthetic-trades.csv"))
    _, checked = apps["05"].run(defs={"source_path": source_path})
    assert checked["plan"].status == "planned"
    assert definitions["08"]["plan"].report["recipe"] == definitions["10"]["plan"].report["recipe"]
    assert not paths.runs_dir.exists()
    assert not paths.raw_dir.exists()
    ft = Workflows.open()
    assert asyncio.run(ft.runs.list()) == ()
    assert ft.recipes("pipeline") == ("bybit_quickstart",)

    # Model one explicit click and re-evaluate the same input in lazy mode.
    clicked = {"source_path": source_path, "run": SimpleNamespace(value=1), "consumed": [0]}
    _, first = apps["05"].run(defs=clicked)
    assert first["imported"].require_success().archive_ids
    _, repeat = apps["05"].run(defs=clicked)
    assert "imported" not in repeat
    assert len(asyncio.run(ft.runs.list())) == 1

    from forge.tests.integration.inspection_fixture import starter

    publication = asyncio.run(starter(paths))
    chosen = {"publication": SimpleNamespace(value=str(publication))}
    _, selected = apps["01"].run(
        defs={**chosen, "trade": SimpleNamespace(value="binance.linear.perpetual.ETHUSDT.trades")}
    )
    assert selected["prices"] == [PRICE, PRICE]
    assert selected["sample"].height == 2
    _, across = apps["03"].run(defs=chosen)
    assert across["events"]["exchange"].to_list() == ["binance", "okx", "binance"]
    _, available = apps["04"].run()
    assert available["options"] == [str(publication)]
    _, preview = apps["04"].run(
        defs={
            "publication": SimpleNamespace(value=str(publication)),
            "options": available["options"],
            "page": available["page"],
            "stream": SimpleNamespace(value="binance.linear.perpetual.ETHUSDT.trades"),
        }
    )
    assert preview["preview"].height == 2
