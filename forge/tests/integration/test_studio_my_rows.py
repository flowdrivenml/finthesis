"""The rows of My data: pairs, totals, and what one long list costs."""

import json
import time
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from forge.datastore.store import Store
from forge.getdata import use
from forge.lab import projects
from forge.startup.context import ApplicationContext, build_context
from forge.studio.my_rows import MyRow, Reader, find, rows
from forge.tests.unit.datastore.test_coverage import file

PERP = {
    "id": "b:linear:BTCUSDT",
    "symbol": "BTCUSDT",
    "instrument": "perpetual",
    "base": "BTC",
    "quote": "USDT",
}


@pytest.fixture
def context(tmp_path: Path) -> ApplicationContext:
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    return build_context(project_root=root, testing=True)


def put(
    store: Store,
    name: str,
    *days: str,
    kind: str = "raw",
    type: str = "trades",
    source: str = "binance",
    market: dict[str, str] | None = PERP,
    made_from: str = "",
    shared: Path | None = None,
    each: int = 1,
    **more: Any,
) -> None:
    """A dataset as a download leaves it, without going through one."""
    folder = store.folder(kind, name)
    folder.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    for number, day in enumerate(days):
        path = shared or folder / f"{day}.csv"
        if not path.is_file():
            path.write_text("t,p\n1,2\n")
        found = path.stat()
        files.append(
            file(day, each, path=str(path), bytes=found.st_size, mtime_ns=found.st_mtime_ns)
            | {"fingerprint": f"sha256:{number:064x}"}
        )
    version: dict[str, Any] = {"version": 1, "created_at": "2026-01-01", "files": files}
    if kind == "canonical":
        version |= {"adapter": "a 1", "made_from": [{"name": made_from or name, "version": 1}]}
    (folder / "dataset.json").write_text(
        json.dumps(
            {
                "kind": kind,
                "name": name,
                "type": type,
                "format": "x",
                "source": source,
                "markets": [market] if market else [],
                "versions": [version],
            }
            | more
        )
    )


def listed(context: ApplicationContext) -> dict[str, MyRow]:
    reader = Reader(lambda: Store(context.paths))
    return {row.id: row for row in rows(context.paths, reader).rows}


def test_an_original_and_its_standard_format_are_one_row(context: ApplicationContext) -> None:
    store = Store(context.paths)
    days = ["2026-03-01", "2026-03-02", "2026-03-03"]
    put(store, "a/whole", *days)
    put(store, "a/whole", *days, kind="canonical")
    put(store, "a/part", *days)
    put(store, "other/name", days[0], kind="canonical", made_from="a/part")
    put(store, "a/alone", *days)
    # Two were made from one: which belongs to it is not certain, so all are shown.
    put(store, "a/twice", *days)
    put(store, "a/twice-1", *days, kind="canonical", made_from="a/twice")
    put(store, "a/twice-2", *days, kind="canonical", made_from="a/twice")
    # The same name from another source is another thing.
    put(store, "a/clash", *days)
    put(store, "a/clash", *days, kind="canonical", source="bybit")
    put(store, "a/only", *days, kind="canonical")
    put(store, "a/table", days[0], type="income-statement", market=None)
    store.rebuild()
    found = listed(context)
    assert {i: r.format for i, r in found.items()} == {
        "raw/a/whole": "converted",
        "raw/a/part": "partly",
        "raw/a/alone": "original",
        "raw/a/twice": "original",
        "canonical/a/twice-1": "converted",
        "canonical/a/twice-2": "converted",
        "raw/a/clash": "original",
        "canonical/a/clash": "converted",
        "canonical/a/only": "converted",
        "raw/a/table": "none",
    }
    part = found["raw/a/part"]
    assert part.standard and part.standard[0].last == date(2026, 3, 1)
    assert found["raw/a/table"].standard is None and part.original
    assert found["raw/a/whole"].market == "BTC/USDT perpetual"
    reader = Reader(lambda: Store(context.paths))
    assert find(reader, "canonical/other/name").id == "raw/a/part"


def test_missing_days_totals_and_projects(context: ApplicationContext, tmp_path: Path) -> None:
    store = Store(context.paths)
    put(store, "a/hole", "2026-03-01", "2026-03-02", "2026-03-05")
    shared = tmp_path / "shared.csv"
    shared.write_text("x" * 100)
    put(store, "a/one", "2026-03-01", shared=shared, source="my-files", market=None)
    put(store, "a/two", "2026-03-01", shared=shared, source="my-files", market=None)
    store.rebuild()
    for name in ("first", "second"):
        projects.initialize(context.paths, name)
        use.record(store, projects.resolve(context.paths, name), "a/hole")
    everything = rows(context.paths, Reader(lambda: Store(context.paths)))
    found = {row.id: row for row in everything.rows}
    hole = found["raw/a/hole"]
    assert (hole.days, hole.of, hole.known) == (3, 5, True)
    assert [p.name for p in hole.projects] == ["first", "second"]
    # Used twice and stored once: every file counts one time.
    assert everything.bytes == hole.bytes + 100
    assert found["raw/a/one"].source_name == "My files"
    assert everything.free > 0 and everything.unreadable == []


def test_it_works_without_its_index_and_with_a_broken_dataset(
    context: ApplicationContext,
) -> None:
    store = Store(context.paths)
    put(store, "a/one", "2026-03-01")
    put(store, "a/two", "2026-03-01")
    store.rebuild()
    (store.folder("raw", "a/two") / "dataset.json").write_text("{")
    found = rows(context.paths, Reader(lambda: Store(context.paths)))
    assert [r.id for r in found.rows] == ["raw/a/one"] and found.unreadable == ["a/two"]
    store.database.write_bytes(b"not a database" * 100)
    assert set(listed(context)) == {"raw/a/one"}
    store.database.unlink()
    assert set(listed(context)) == {"raw/a/one"}


def test_files_that_moved_or_changed(context: ApplicationContext) -> None:
    store = Store(context.paths)
    put(store, "a/one", "2026-03-01", "2026-03-02")
    store.rebuild()
    path = store.folder("raw", "a/one") / "2026-03-02.csv"
    path.write_text("other")
    assert listed(context)["raw/a/one"].state == "changed"
    path.unlink()
    assert listed(context)["raw/a/one"].state == "missing"


def test_two_thousand_rows_open_no_data_file(context: ApplicationContext) -> None:
    store = Store(context.paths)
    for number in range(2000):
        put(store, f"a/{number:04}/trades", "2026-03-01", "2026-03-03")
        for path in store.folder("raw", f"a/{number:04}/trades").glob("*.csv"):
            path.chmod(0)
    assert store.rebuild() == 2000
    reader = Reader(lambda: Store(context.paths))
    assert len(rows(context.paths, reader).rows) == 2000
    began = time.perf_counter()
    assert all(len(row.missing) == 1 for row in rows(context.paths, reader).rows)
    # Generous for a busy computer: it takes a fraction of a second.
    assert time.perf_counter() - began < 5
