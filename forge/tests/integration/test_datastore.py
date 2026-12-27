"""The new registry: files are the truth and the database can be made again."""

import json
import multiprocessing
import os
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from forge.cli.main import main
from forge.datastore import data, formats, store
from forge.datastore.formats import CheckError, check_file, schema
from forge.datastore.store import Store, StoreError
from forge.startup.context import ApplicationContext, build_context

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
pl = pytest.importorskip("polars")
duckdb = pytest.importorskip("duckdb")

NAME = "binance/btcusdt-perp/trades"
DAY = 86_400 * 10**9
START = 1_767_225_600 * 10**9 + 123  # 2026-01-01, with an odd nanosecond
PRICE = Decimal("12345.000000000000000001")


@pytest.fixture
def context(tmp_path: Path) -> ApplicationContext:
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    return build_context(project_root=root, testing=True)


@pytest.fixture
def registry(context: ApplicationContext) -> Store:
    return Store(context.paths, testing=True)


# One good row for every format, and the changes that must be refused.
VALUES: dict[str, dict[str, Any]] = {
    "trades": {"side": "buy", "price": PRICE, "size": Decimal(1), "size_unit": "base"},
    "depth": {
        "kind": "update",
        "message_id": 1,
        "side": "bid",
        "price": PRICE,
        "size": Decimal(0),
        "size_unit": "base",
    },
    "quotes": {"bid_price": PRICE, "bid_size": Decimal(1), "size_unit": "base"},
    "bars": {
        "interval": "1m",
        "open": Decimal(2),
        "high": Decimal(3),
        "low": Decimal(1),
        "close": Decimal(2),
        "volume": Decimal(5),
        "volume_unit": "base",
    },
    "funding": {"kind": "final", "rate": Decimal("-0.0001")},
    "open_interest": {"size": Decimal(9), "size_unit": "contracts"},
    "prices": {"kind": "mark", "price": PRICE},
    "liquidations": {"side": "sell", "price": PRICE, "size": Decimal(1), "size_unit": "base"},
    "orders": {
        "kind": "add",
        "message_id": 1,
        "order_id": "7",
        "side": "ask",
        "price": PRICE,
        "size": Decimal(1),
        "size_unit": "base",
    },
    "option_chain": {"bid_price": PRICE, "delta": Decimal("-0.5")},
}


def write(
    path: Path,
    type: str = "trades",
    times: tuple[int, ...] = (START,),
    source: str = "binance",
    **changes: Any,
) -> Path:
    rows = [
        {"market": "binance/btcusdt-perp", "event_time": t} | VALUES[type] | changes for t in times
    ]
    wanted = schema(type, source)
    columns = {f.name: pa.array([r.get(f.name) for r in rows], f.type) for f in wanted}
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(columns).replace_schema_metadata(wanted.metadata), path)
    return path


def adapter_folder(folder: Path, *files: Path) -> Path:
    """What an adapter leaves behind: the files and a complete dataset.json."""
    listed = [
        {
            "path": str(f.relative_to(folder)),
            "fingerprint": store.fingerprint(f),
            "bytes": f.stat().st_size,
        }
        for f in files
    ]
    document = {
        "finthesis": 1,
        "kind": "canonical",
        "name": NAME,
        "type": "trades",
        "format": "trades v1",
        "source": "binance",
        "terms": "https://github.com/binance/binance-public-data",
        "markets": [{"id": "binance/btcusdt-perp", "symbol": "BTCUSDT", "instrument": "perpetual"}],
        "versions": [
            {
                "version": 1,
                "created_at": "2026-01-02T00:00:00Z",
                "adapter": "binance 0.1.0",
                "made_from": [{"name": NAME, "version": 1}],
                "files": listed,
            }
        ],
    }
    (folder / "dataset.json").write_text(json.dumps(document))
    return folder


def contents(registry: Store) -> list[list[Any]]:
    with sqlite3.connect(registry.database) as connection:
        return [
            connection.execute(f"SELECT * FROM {t} ORDER BY 1,2,3,4").fetchall()
            for t in ("datasets", "files", "markets")
        ]


def add_raw(registry: Store, path: Path, **options: Any) -> store.Added:
    return registry.add(path, name=NAME, type="trades", origin="binance", **options)


def test_add_again_then_new_and_changed_files(registry: Store, tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "one.csv").write_text("1\n")
    first = add_raw(registry, inbox)
    assert first.changed and first.dataset.latest.version == 1
    assert not add_raw(registry, inbox).changed
    # The user's folder is never written into.
    assert [p.name for p in inbox.iterdir()] == ["one.csv"]
    (inbox / "two.csv").write_text("2\n")
    assert add_raw(registry, inbox).dataset.latest.version == 1
    (inbox / "one.csv").write_text("changed\n")
    again = add_raw(registry, inbox)
    assert again.dataset.latest.version == 2
    assert len(again.dataset.latest.files) == 2 and len(again.dataset.version(1).files) == 2


def test_dates_make_versions_and_pins_hold(
    registry: Store, context: ApplicationContext, tmp_path: Path
) -> None:
    def add(label: str, *times: int, size: int = 1) -> store.Added:
        folder = tmp_path / label
        file = write(folder / f"{label}.parquet", times=times, size=Decimal(size))
        return registry.add(adapter_folder(folder, file))

    assert add("second", START + DAY, START + DAY + 5).dataset.latest.version == 1
    assert add("first", START).dataset.latest.version == 1  # before
    assert add("third", START + 2 * DAY).dataset.latest.version == 1  # after

    def rows(**options: Any) -> list[tuple[int, Decimal]]:
        frame = data(NAME, paths=context.paths, **options)
        return frame.select(pl.col("event_time").cast(pl.Int64), "price").collect().rows()

    pinned = {"version": 1, "start": START, "end": START + DAY}
    before = rows(**pinned)
    assert before == [(START, PRICE)]
    # The same day again, corrected: a new version that replaces that file.
    corrected = add("corrected", START + DAY, START + DAY + 5, size=2)
    assert corrected.dataset.latest.version == 2
    assert len(corrected.dataset.latest.files) == 3
    # A file inside dates we already have makes a version too.
    inside = add("inside", START + DAY + 1)
    assert inside.dataset.latest.version == 3 and inside.warnings
    add("later", START + 3 * DAY)
    assert rows(**pinned) == before
    assert len(rows(version=1)) == 4 and len(rows()) == 6
    assert rows(start="2026-01-02", end="2026-01-03", version=2) == [
        (START + DAY, PRICE),
        (START + DAY + 5, PRICE),
    ]
    with pytest.raises(StoreError, match="ft data add"):
        data("nothing/here", paths=context.paths)

    paths = [str(registry.location(inside.dataset, f)) for f in inside.dataset.version(1).files]
    found = duckdb.sql(
        "SELECT epoch_ns(min(event_time)), max(price) FROM read_parquet($1)", params=[paths]
    ).fetchall()[0]
    # DuckDB keeps microseconds in its time zone type; the decimal is exact.
    assert found[1] == PRICE and abs(found[0] - START) < 1000


def test_rebuild_remove_and_restore(registry: Store, tmp_path: Path) -> None:
    folder = tmp_path / "made"
    registry.add(adapter_folder(folder, write(folder / "a.parquet")), copy=True)
    (tmp_path / "raw.csv").write_text("x\n")
    registry.add(tmp_path / "raw.csv", name="bybit/x/trades", type="trades", origin="bybit")
    before = contents(registry)
    assert [len(table) for table in before] == [2, 2, 1]
    registry.database.unlink()
    assert registry.rebuild() == 2
    assert contents(registry) == before

    kept = registry.location(registry.load(NAME), registry.load(NAME).latest.files[0])
    registry.remove(NAME)
    assert kept.is_file() and (folder / "a.parquet").is_file()
    assert registry.rebuild() == 1
    assert [e.name for e in registry.entries()] == ["bybit/x/trades"]
    assert registry.add(folder).changed
    assert contents(registry) == before


def test_missing_and_changed_files(registry: Store, tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_text("abc\n")
    add_raw(registry, path)
    assert [f[3] for f in registry.check()] == ["ready"]
    stamp = path.stat().st_mtime_ns
    path.write_text("abd\n")
    os.utime(path, ns=(stamp, stamp))
    assert [f[3] for f in registry.check()] == ["ready"]  # quick: size and time only
    assert [f[3] for f in registry.check(full=True)] == ["changed"]
    path.unlink()
    assert [f[3] for f in registry.check(NAME)] == ["missing"]
    assert registry.entries()[0].state == "missing"


@pytest.mark.parametrize("copy", [False, True])
def test_a_stop_between_writes_breaks_nothing(
    registry: Store, context: ApplicationContext, tmp_path: Path, copy: bool
) -> None:
    folder = tmp_path / "made"
    adapter_folder(folder, write(folder / "a.parquet"))
    points: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "_step", points.append)
        Store(context.paths, testing=True).add(folder, copy=copy)
    assert len(points) >= 4
    clean = [[row[:4] for row in table] for table in contents(registry)]
    import shutil

    for index in range(len(points)):
        shutil.rmtree(registry.root)
        registry.database.unlink()
        child = os.fork()
        if not child:
            seen: list[str] = []

            def stop(label: str, seen: list[str] = seen, index: int = index) -> None:
                seen.append(label)
                if len(seen) == index + 1:
                    os._exit(7)

            store._step = stop  # only in this child process
            registry.add(folder, copy=copy)
            os._exit(0)
        assert os.waitpid(child, 0)[1] >> 8 == 7
        # Whatever is visible is whole.
        registry.rebuild()
        assert [e.state for e in registry.entries()] in ([], ["ready"])
        registry.add(folder, copy=copy)
        assert [[row[:4] for row in table] for table in contents(registry)] == clean


def _add_one(context: ApplicationContext, path: Path) -> None:
    add_raw(Store(context.paths, testing=True), path)


def test_two_processes_at_once(
    registry: Store, context: ApplicationContext, tmp_path: Path
) -> None:
    files = [tmp_path / f"{i}.csv" for i in range(6)]
    for index, path in enumerate(files):
        path.write_text(f"{index}\n")
    make = multiprocessing.get_context("fork").Process
    workers = [make(target=_add_one, args=(context, path)) for path in files]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
        assert worker.exitcode == 0
    assert len(registry.load(NAME).latest.files) == 6


@pytest.mark.parametrize("type", sorted(VALUES))
def test_every_format(tmp_path: Path, type: str) -> None:
    assert set(VALUES) == set(formats.formats())
    good = check_file(write(tmp_path / "good.parquet", type))
    assert (good.type, good.rows, good.start_time) == (type, 1, START)
    assert bool(good.warnings) == formats.formats()[type].draft

    bad: list[dict[str, Any]] = [{"market": None}, {"event_time": None}]
    spec = formats.formats()[type]
    bad += [{column: "nonsense"} for column in spec.values]
    bad += [
        {column: Decimal(-1)} for column in ("size", "volume", "bid_size") if column in VALUES[type]
    ]
    if type == "bars":
        bad.append({"high": Decimal("1.5")})
    if type in ("depth", "orders"):
        bad.append({"side": None})
    for change in bad:
        # Required columns are nullable here so the bad value can be written.
        path = tmp_path / "bad.parquet"
        row = {"market": "m", "event_time": START} | VALUES[type] | change
        wanted = schema(type, "binance")
        columns = {f.name: pa.array([row.get(f.name)], f.type) for f in wanted}
        pq.write_table(pa.table(columns).replace_schema_metadata(wanted.metadata), path)
        with pytest.raises(CheckError):
            check_file(path)

    table = pq.read_table(tmp_path / "good.parquet")
    for broken in (
        table.drop_columns(["market"]),
        table.append_column("extra", pa.array([1])),
        table.replace_schema_metadata({}),
        table.set_column(1, "event_time", pa.array([START])),
    ):
        pq.write_table(broken, tmp_path / "bad.parquet")
        with pytest.raises(CheckError):
            check_file(tmp_path / "bad.parquet")


def test_message_ids_never_fall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "BATCH", 1)
    wanted = schema("depth", "binance")
    for ids, ok in (((1, 1, 2), True), ((2, 1), False)):
        rows = [
            {"market": "m", "event_time": START} | VALUES["depth"] | {"message_id": i} for i in ids
        ]
        columns = {f.name: pa.array([r.get(f.name) for r in rows], f.type) for f in wanted}
        path = tmp_path / "depth.parquet"
        pq.write_table(pa.table(columns).replace_schema_metadata(wanted.metadata), path)
        if ok:
            assert check_file(path).rows == 3
        else:
            with pytest.raises(CheckError, match="goes down"):
                check_file(path)


@pytest.mark.parametrize("name", ["../x", "/x", "a//b", "A/b", "a/..", "a/files/b", ""])
def test_bad_names(registry: Store, tmp_path: Path, name: str) -> None:
    (tmp_path / "a.csv").write_text("1\n")
    with pytest.raises(StoreError):
        registry.add(tmp_path / "a.csv", name=name, type="trades", origin="binance")


def test_commands_leave_the_current_registry_alone(
    context: ApplicationContext, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from forge.shared.database.connection import database_dsn, database_environment
    from forge.shared.database.migrations import migrate_database
    from forge.tests.integration.inspection_fixture import starter

    root = context.paths.root
    migrate_database(project_root=root, testing=True)
    with database_environment(testing=True):
        import asyncio

        asyncio.run(starter(context.paths))
    current = Path(database_dsn(root, testing=True))
    before = current.read_bytes()
    (tmp_path / "a.csv").write_text("1\n")

    def run(*words: str) -> Any:
        code = main(["--project-root", str(root), "--json", "data", *words, "--testing"])
        printed = capsys.readouterr().out
        assert code == 0, printed
        return json.loads(printed)["result"]

    named = ["--name", NAME, "--type", "trades", "--source", "binance"]
    assert run("add", str(tmp_path / "a.csv"), *named)["changed"]
    assert run("list")[0]["name"] == NAME
    assert run("show", NAME)["kind"] == "raw"
    assert run("check", "--full")[0]["state"] == "ready"
    old = run("old")
    assert {o["stage"] for o in old} >= {"Merged"}
    assert run("remove", NAME)["kind"] == "raw"
    assert run("rebuild") == {"datasets": 0}
    assert current.read_bytes() == before


def test_a_sources_own_type_needs_exact_columns(registry: Store, tmp_path: Path) -> None:
    name = "bybit.long_short_ratio"

    def made(folder: str, ratio: pa.DataType) -> Path:
        table = pa.table(
            {
                "market": pa.array(["bybit/btcusdt-perp"], pa.string()),
                "event_time": pa.array([START], pa.timestamp("ns", tz="UTC")),
                "receive_time": pa.array([None], pa.timestamp("ns", tz="UTC")),
                "buy_ratio": pa.array([None], ratio),
            }
        ).replace_schema_metadata(
            {"finthesis.format": name, "finthesis.version": "1", "finthesis.source": "bybit"}
        )
        path = tmp_path / folder / "a.parquet"
        path.parent.mkdir()
        pq.write_table(table, path)
        document = adapter_folder(path.parent, path) / "dataset.json"
        value = json.loads(document.read_text())
        value |= {"name": "bybit/btcusdt-perp/long-short", "type": name, "source": "bybit"}
        document.write_text(json.dumps(value))
        return path.parent

    with pytest.raises(CheckError, match="does not name its format"):
        registry.add(made("inexact", pa.float64()))
    added = registry.add(made("exact", pa.decimal128(38, 18)))
    assert added.dataset.format == name + " v1"
