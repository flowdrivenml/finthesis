"""Studio drives finthesis-adapters. A stand-in program; no network."""

import json
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from forge.datastore.store import Store
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext, build_context
from forge.studio import adapters
from forge.tests.integration.test_datastore import NAME, adapter_folder, write

PROGRAM = """#!{python}
import json, sys, time
from pathlib import Path
here = Path({folder!r})
step = sys.argv[1]
with open(here / "asked", "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if (here / "slow").exists() and step == "fetch":
    time.sleep(60)
if (here / "gappy").exists() and step == "convert":
    print("warning 2026-01-01: 2 rows missing, the first at 03:00", file=sys.stderr)
if (here / "broken").exists() and step == "convert":
    print("progress convert 1/1", file=sys.stderr)
    sys.exit("Error: unknown columns: a,b")
if step == "find":
    items = [{{"key": "2026-01-01", "url": "x", "bytes": 100}}]
    found = {{"items": items, "bytes": 100, "requests": 2, "seconds": 1}}
    found["missing"] = ["2026-01-02"]
    print(json.dumps({{"name": {name!r}, "found": found}}))
elif step == "check":
    print(json.dumps({{"files": 1, "rows": 1}}))
else:
    print(json.dumps({{"folder": str(here / ("raw" if step == "fetch" else "made"))}}))
"""


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ApplicationContext:
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    raw = tmp_path / "raw"
    made = tmp_path / "made"
    adapter_folder(made, write(made / "a.parquet"))
    adapter_folder(raw, write(raw / "a.csv"))
    document = json.loads((raw / "dataset.json").read_text())
    document |= {"kind": "raw", "format": "binance as received"}
    (raw / "dataset.json").write_text(json.dumps(document))
    program = tmp_path / "program"
    program.write_text(PROGRAM.format(python=sys.executable, folder=str(tmp_path), name=NAME))
    program.chmod(0o755)
    monkeypatch.setenv("FINTHESIS_ADAPTERS", str(program))
    return build_context(project_root=root, testing=True)


def wanted(**changes: object) -> adapters.Download:
    body = {
        "source": "binance",
        "data": "bars",
        "market": "um",
        "symbol": "BTCUSDT",
        "start": date(2026, 1, 1),
        "end": date(2026, 1, 2),
        "reviewed_bytes": 100,
    }
    return adapters.Download.model_validate(body | changes)


def review() -> adapters.Wanted:
    return adapters.Wanted.model_validate(wanted().model_dump(exclude={"reviewed_bytes"}))


def finished(downloads: adapters.Downloads) -> adapters.AdapterJob:
    for _ in range(600):
        if downloads.job.state != "running":
            return downloads.job
        time.sleep(0.05)
    raise AssertionError("the download never ended")


def test_review_then_download_into_my_data(context: ApplicationContext, tmp_path: Path) -> None:
    downloads = adapters.Downloads(context)
    plan = downloads.plan(review())
    assert (plan.files, plan.bytes, plan.missing) == (1, 100, ["2026-01-02"])
    downloads.start(wanted())
    assert finished(downloads).state == "done", downloads.job.message
    assert sorted(e.kind for e in Store(context.paths).entries()) == ["canonical", "raw"]
    asked = [json.loads(line) for line in (tmp_path / "asked").read_text().splitlines()]
    assert [line[0] for line in asked] == ["find", "find", "fetch", "convert", "check"]
    assert "--symbol=BTCUSDT" in asked[2] and asked[2][-1] == "--yes"


def test_a_larger_download_needs_a_new_review(context: ApplicationContext) -> None:
    downloads = adapters.Downloads(context)
    with pytest.raises(FinThesisError, match="Review it again"):
        downloads.start(wanted(reviewed_bytes=99))
    assert downloads.job.state == "idle"


def test_failure_and_stop(context: ApplicationContext, tmp_path: Path) -> None:
    downloads = adapters.Downloads(context)
    (tmp_path / "broken").touch()
    downloads.start(wanted())
    assert finished(downloads).message == "Error: unknown columns: a,b"
    assert Store(context.paths).entries() == []
    (tmp_path / "broken").unlink()
    (tmp_path / "slow").touch()
    downloads.start(wanted())
    with pytest.raises(FinThesisError, match="already running"):
        downloads.start(wanted())
    downloads.stop()
    assert finished(downloads).state == "stopped"


@pytest.mark.parametrize("symbol", ["--yes", "a b", "btcusdt", "../x"])
def test_only_a_symbol_reaches_the_program(symbol: str) -> None:
    with pytest.raises(ValueError, match="symbol"):
        wanted(symbol=symbol)


def test_a_missing_program_says_how_to_build_it(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("FINTHESIS_ADAPTERS", str(tmp_path / "nothing"))
    with pytest.raises(FinThesisError, match="cargo build"):
        adapters.Downloads(context).plan(review())


def test_gaps_are_reported_and_binance_trades_are_not_offered(
    context: ApplicationContext, tmp_path: Path
) -> None:
    downloads = adapters.Downloads(context)
    (tmp_path / "gappy").touch()
    downloads.start(wanted())
    assert finished(downloads).message == "2026-01-01: 2 rows missing, the first at 03:00"
    with pytest.raises(ValueError, match="does not offer"):
        wanted(data="trades")


def test_the_page_is_told_whether_it_can_be_built_here(context: ApplicationContext) -> None:
    api = adapters.router(adapters.Downloads(context))
    state = next(r for r in api.routes if getattr(r, "path", "").endswith("/program"))
    ask = cast(Callable[[], adapters.AdapterProgram], getattr(state, "endpoint"))  # noqa: B009
    folder = context.paths.root.parent / "finthesis-adapters"
    assert not ask().source
    folder.mkdir()
    (folder / "Cargo.toml").touch()
    assert ask().source
