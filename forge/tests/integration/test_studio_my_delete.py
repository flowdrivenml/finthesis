"""Deleting on My data. Everything happens in a temporary folder."""

import json
import os
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from forge.datastore import reading
from forge.datastore import store as store_module
from forge.datastore.store import Cut, Store, StoreError
from forge.getdata import use
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import lab, my_data
from forge.studio.my_delete import Deleting, MyDelete, MyDeleteAsk, MyDeleted, MyDeletePlan, Way
from forge.studio.my_rows import MyRow, rows
from forge.tests.integration.test_studio_my_dataset import TRADES, days, ended, got, one
from forge.tests.integration.test_studio_my_rows import PERP, context, put
from forge.tests.unit.datastore.test_coverage import file as described
from forge.tests.unit.getdata.test_engine import Binance, no_waiting

__all__ = ["context", "no_waiting"]

NAME = TRADES.removeprefix("raw/")
WEEK = [f"2026-03-{n:02}" for n in range(1, 8)]


def fetched(
    context: ApplicationContext,
    name: str,
    *on: str,
    kind: str = "raw",
    each: int = 1,
    folder: str = "downloads-testing",
    **more: Any,
) -> list[Path]:
    """A dataset with its files where FinThesis downloads or makes them."""
    store = Store(context.paths)
    put(store, name, *on, kind=kind, each=each, **more)
    manifest = store.folder(kind, name) / "dataset.json"
    document = json.loads(manifest.read_text())
    where = context.paths.data_root / folder / kind / name
    where.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for file in document["versions"][0]["files"]:
        path = where / Path(file["path"]).name
        shutil.move(file["path"], path)
        file["path"] = str(path)
        paths.append(path)
    manifest.write_text(json.dumps(document))
    store.rebuild()
    return paths


def plan(
    deleting: Deleting, *ids: str, way: Way = "all", span: tuple[str, str] | None = None
) -> MyDeletePlan:
    return deleting.plan(asked(*ids, way=way, span=span))


def asked(*ids: str, way: Way = "all", span: tuple[str, str] | None = None) -> MyDeleteAsk:
    first, last = map(date.fromisoformat, span) if span else (None, None)
    return MyDeleteAsk(ids=list(ids), way=way, first=first, last=last)


def click(
    deleting: Deleting, *ids: str, way: Way = "all", span: tuple[str, str] | None = None
) -> list[MyDeleted]:
    """What the page does: show the plan, then delete exactly that."""
    ask = asked(*ids, way=way, span=span)
    return deleting.delete(MyDelete(**ask.model_dump(), token=deleting.plan(ask).token))


def listed(context: ApplicationContext) -> dict[str, MyRow]:
    return {row.id: row for row in rows(context.paths, one(context).reader).rows}


def there(paths: list[Path]) -> list[str]:
    return [path.stem[-2:] for path in paths if path.exists()]


def rebuilt(context: ApplicationContext) -> None:
    """The database made again says the same as the one that was changed."""
    store = Store(context.paths)
    before = store.entries()
    store.rebuild()
    assert store.entries() == before


# Each choice


def test_some_days_make_a_new_version_and_are_remembered(context: ApplicationContext) -> None:
    raw = fetched(context, NAME, *WEEK)
    made = fetched(context, NAME, *WEEK, kind="canonical")
    deleting = Deleting(one(context))
    nothing = plan(deleting, TRADES, way="range")
    assert nothing.ways == ["range", "standard", "original", "all"]
    assert (nothing.token, nothing.files, nothing.months) == ("", 0, False)
    shown = plan(deleting, TRADES, way="range", span=("2026-03-03", "2026-03-04"))
    assert [(g.format, g.files, g.days) for g in shown.going] == [
        ("original", 2, days(3, 4)),
        ("standard", 2, days(3, 4)),
    ]
    assert shown.bytes == sum(p.stat().st_size for p in (*raw[2:4], *made[2:4]))
    assert not shown.wider and shown.button == "Delete"
    assert there(raw) == there(made) == [day[-2:] for day in WEEK]
    (result,) = click(deleting, TRADES, way="range", span=("2026-03-03", "2026-03-04"))
    assert result.done and result.bytes == shown.bytes
    assert there(raw) == there(made) == ["01", "02", "05", "06", "07"]
    row = listed(context)[TRADES]
    # Not an alarm, and not a file that was lost.
    assert (row.missing, row.deleted, row.state) == ([], days(3, 4), "ready")
    detail = my_data.detail(context, "raw", NAME)
    assert [(v.version, v.files, v.deleted) for v in detail.versions] == [
        (1, 7, True),
        (2, 5, False),
    ]
    paths = reading.data(NAME, kind="raw", paths=context.paths)
    assert len(paths) == 5
    with pytest.raises(StoreError, match="Some files of version 1 .* were deleted"):
        reading.data(NAME, kind="raw", version=1, paths=context.paths)
    rebuilt(context)
    # A check of the files does not call the deleted ones lost.
    deleting.one.check(TRADES)
    assert ended(deleting.one, TRADES, "check").message == "Every file is here and unchanged."


def test_deleted_days_can_be_downloaded_again(context: ApplicationContext) -> None:
    mine = one(context, httpx.MockTransport(Binance([1, 2, 3, 4])))
    got(mine, "binance", "trades", 1, 4)
    deleting = Deleting(mine)
    shown = plan(deleting, TRADES, way="range", span=("2026-03-02", "2026-03-03"))
    assert any("download it again" in note for note in shown.notes)
    click(deleting, TRADES, way="range", span=("2026-03-02", "2026-03-03"))
    row = listed(context)[TRADES]
    assert (row.missing, row.deleted) == ([], days(2, 3))
    from forge.studio.my_dataset import MyWanted

    mine.get(MyWanted(id=TRADES, days=row.deleted))
    mine.data.downloads.wait()
    row = listed(context)[TRADES]
    assert (row.days, row.missing, row.deleted, row.state) == (4, [], [], "ready")


def test_only_the_standard_format(context: ApplicationContext) -> None:
    raw = fetched(context, NAME, *WEEK)
    made = fetched(context, NAME, *WEEK, kind="canonical")
    deleting = Deleting(one(context))
    shown = plan(deleting, TRADES, way="standard")
    assert any(note.startswith("The original stays.") for note in shown.notes)
    assert click(deleting, TRADES, way="standard")[0].done
    assert len(there(raw)) == 7 and there(made) == []
    assert listed(context)[TRADES].format == "original"
    rebuilt(context)


def test_only_the_original(context: ApplicationContext) -> None:
    raw = fetched(context, NAME, *WEEK)
    made = fetched(context, NAME, *WEEK, kind="canonical")
    deleting = Deleting(one(context))
    shown = plan(deleting, TRADES, way="original")
    assert any("cannot be made again without a new download" in note for note in shown.notes)
    assert click(deleting, TRADES, way="original")[0].done
    assert there(raw) == [] and len(there(made)) == 7
    assert listed(context)["canonical/" + NAME].format == "converted"
    rebuilt(context)


def test_everything(context: ApplicationContext) -> None:
    raw = fetched(context, NAME, *WEEK)
    made = fetched(context, NAME, *WEEK, kind="canonical")
    other = fetched(context, "a/b", *WEEK)
    deleting = Deleting(one(context))
    everything = plan(deleting, TRADES, way="range", span=(WEEK[0], WEEK[-1]))
    assert everything.everything
    assert click(deleting, TRADES)[0].done
    assert there(raw) == there(made) == [] and len(there(other)) == 7
    assert list(listed(context)) == ["raw/a/b"]
    rebuilt(context)


def test_a_file_with_a_month_goes_whole(context: ApplicationContext) -> None:
    raw = fetched(context, NAME, "2026-01-01", each=31)
    store = Store(context.paths)
    manifest = store.folder("raw", NAME) / "dataset.json"
    document = json.loads(manifest.read_text())
    second = raw[0].with_name("february.csv")
    second.write_text("t,p\n1,2\n3,4\n")
    now = second.stat()
    document["versions"][0]["files"].append(
        described("2026-02-01", 28, path=str(second), bytes=now.st_size, mtime_ns=now.st_mtime_ns)
        | {"fingerprint": "sha256:" + "9" * 64}
    )
    manifest.write_text(json.dumps(document))
    store.rebuild()
    deleting = Deleting(one(context))
    shown = plan(deleting, TRADES, way="range", span=("2026-02-10", "2026-02-11"))
    assert shown.months and shown.wider
    assert [str(d.first) + " " + str(d.last) for d in shown.going[0].days] == [
        "2026-02-01 2026-02-28"
    ]
    click(deleting, TRADES, way="range", span=("2026-02-10", "2026-02-11"))
    assert raw[0].exists() and not second.exists()


# What stays


def test_own_files_are_only_taken_off_the_list(context: ApplicationContext, tmp_path: Path) -> None:
    own = tmp_path / "own"
    own.mkdir()
    (own / "a.csv").write_text("1\n")
    store = Store(context.paths)
    store.add(own, name="my-files/x", type="trades", origin="my-files")
    deleting = Deleting(one(context))
    shown = plan(deleting, "raw/my-files/x")
    assert (shown.ways, shown.button, shown.bytes) == (["all"], "Take off the list", 0)
    assert click(deleting, "raw/my-files/x")[0].done
    assert (own / "a.csv").read_text() == "1\n" and listed(context) == {}
    # Adding them again brings everything back.
    store.add(own, name="my-files/x", type="trades", origin="my-files")
    assert list(listed(context)) == ["raw/my-files/x"]


def test_own_files_inside_our_folder_stay_too(context: ApplicationContext) -> None:
    """Where a file lies is not enough: FinThesis must have fetched it."""
    paths = fetched(context, "my-files/x", WEEK[0], source="my-files")
    assert click(Deleting(one(context)), "raw/my-files/x")[0].done
    assert paths[0].exists()


@pytest.mark.parametrize("link", ["file", "folder"])
def test_a_link_that_points_outside_is_never_followed(
    context: ApplicationContext, tmp_path: Path, link: str
) -> None:
    paths = fetched(context, NAME, *WEEK[:2])
    outside = tmp_path / "precious"
    outside.mkdir()
    if link == "file":
        shutil.move(paths[0], outside / "x.csv")
        paths[0].symlink_to(outside / "x.csv")
        kept = [outside / "x.csv"]
    else:
        folder = paths[0].parent
        for path in paths:
            shutil.move(path, outside / path.name)
        folder.rmdir()
        folder.symlink_to(outside)
        kept = [outside / path.name for path in paths]
    shown = plan(Deleting(one(context)), TRADES)
    assert any("does not delete" in n or "do not delete" in n for n in shown.notes)
    click(Deleting(one(context)), TRADES)
    assert all(path.exists() for path in kept)


def test_a_file_that_other_data_uses_stays(context: ApplicationContext) -> None:
    shared = fetched(context, NAME, WEEK[0])
    store = Store(context.paths)
    put(store, "a/b", WEEK[0], shared=shared[0])
    store.rebuild()
    deleting = Deleting(one(context))
    shown = plan(deleting, TRADES)
    assert shown.bytes == 0 and any("still uses" in note for note in shown.notes)
    click(deleting, TRADES)
    assert shared[0].exists() and list(listed(context)) == ["raw/a/b"]
    # Nothing else uses it now, so it goes with the last one.
    click(deleting, "raw/a/b")
    assert not shared[0].exists()


def test_a_file_of_an_older_version_and_a_changed_one_stay(context: ApplicationContext) -> None:
    paths = fetched(context, NAME, *WEEK[:3])
    store = Store(context.paths)
    manifest = store.folder("raw", NAME) / "dataset.json"
    document = json.loads(manifest.read_text())
    old = document["versions"][0]
    # The source corrected the first day: version 2 has another file for it.
    corrected = paths[0].with_name("corrected.csv")
    corrected.write_text("new")
    now = corrected.stat()
    new = old["files"][0] | {
        "path": str(corrected),
        "bytes": now.st_size,
        "mtime_ns": now.st_mtime_ns,
        "fingerprint": "sha256:" + "8" * 64,
    }
    document["versions"].append(old | {"version": 2, "files": [new, *old["files"][1:]]})
    manifest.write_text(json.dumps(document))
    store.rebuild()
    paths[1].write_text("somebody wrote here")
    deleting = Deleting(one(context))
    shown = plan(deleting, TRADES, way="range", span=(WEEK[0], WEEK[1]))
    assert shown.files == 1 and any("changed since" in note for note in shown.notes)
    click(deleting, TRADES, way="range", span=(WEEK[0], WEEK[1]))
    assert not corrected.exists() and paths[0].exists() and paths[1].exists()


# When


def test_not_while_something_uses_it(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = fetched(context, NAME, *WEEK)
    mine = one(context)
    deleting = Deleting(mine)
    token = plan(deleting, TRADES).token
    body = MyDelete(ids=[TRADES], way="all", token=token)
    with monkeypatch.context() as patch:
        patch.setattr(mine.data.downloads, "busy_datasets", lambda: {NAME})
        assert "download is using it" in plan(deleting, TRADES).blocked
        with pytest.raises(FinThesisError, match="download is using it"):
            deleting.delete(body)
    with monkeypatch.context() as patch:
        patch.setattr(mine.data, "other_downloads", lambda: True)
        assert plan(deleting, TRADES).blocked
    made = projects.initialize(context.paths, "study")
    use.record(Store(context.paths), projects.resolve(context.paths, "study"), NAME)

    class Open:
        notebook = "a.py"
        status = lab.Status(state="ready", project_id=made.id, message="")

    with monkeypatch.context() as patch:
        patch.setattr(lab, "owned", lambda _: [Open()])  # pyright: ignore
        assert "study is open" in plan(deleting, TRADES).blocked
    from threading import Event

    going = Event()

    def wait(*_: object) -> None:
        going.wait(20)

    mine.works.start(TRADES, "convert", wait)
    assert "working on it" in plan(deleting, TRADES).blocked
    going.set()
    mine.works.wait()
    # The project was noted meanwhile, so what was shown is out of date.
    with pytest.raises(FinThesisError, match="Look again"):
        deleting.delete(body)
    assert len(there(paths)) == 7
    shown = plan(deleting, TRADES)
    assert shown.projects == ["study"] and not shown.blocked


# Several


def test_one_that_fails_does_not_stop_the_others(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {name: fetched(context, name, *WEEK[:2]) for name in ("a/one", "a/two", "a/three")}
    deleting = Deleting(one(context))
    ids = [f"raw/{name}" for name in files]
    shown = plan(deleting, *ids)
    assert shown.ways == ["all"] and shown.files == 6
    real = Store.cut

    def cut(self: Store, cuts: list[Cut], **more: Any) -> Any:
        if any(cut.name == "a/two" for cut in cuts):
            raise StoreError("The disk said no.")
        return real(self, cuts, **more)

    monkeypatch.setattr(Store, "cut", cut)
    results = click(deleting, *ids)
    assert [(r.id, r.done) for r in results] == [
        ("raw/a/one", True),
        ("raw/a/two", False),
        ("raw/a/three", True),
    ]
    assert results[1].message == "The disk said no."
    assert list(listed(context)) == ["raw/a/two"] and len(there(files["a/two"])) == 2


def test_a_disk_that_fails_in_the_middle_of_several(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first was already off the list when the second one failed."""
    files = {name: fetched(context, name, *WEEK[:2]) for name in ("a/one", "a/two", "a/three")}
    real = Store._unlist  # pyright: ignore[reportPrivateUsage]

    def unlist(self: Store, cut: Cut, weighed: Any) -> None:
        if cut.name == "a/two":
            raise OSError("The disk said no.")
        real(self, cut, weighed)

    monkeypatch.setattr(Store, "_unlist", unlist)
    results = click(Deleting(one(context)), *(f"raw/{name}" for name in files))
    assert [r.done for r in results] == [True, False, True]
    assert {name: len(there(paths)) for name, paths in files.items()} == {
        "a/one": 0,
        "a/two": 2,
        "a/three": 0,
    }
    page = rows(context.paths, one(context).reader)
    assert [r.id for r in page.rows] == ["raw/a/two"] and page.leftovers == 0
    rebuilt(context)


def test_hundreds_at_once(context: ApplicationContext) -> None:
    import time

    store = Store(context.paths)
    names = [f"a/{n:03}/trades" for n in range(400)]
    for name in names:
        put(store, name, WEEK[0], WEEK[1])
    store.rebuild()
    began = time.process_time()
    results = click(Deleting(one(context)), *(f"raw/{name}" for name in names))
    assert all(r.done for r in results) and store.names() == []
    # Its own work only, however busy the computer is; it must not grow with the square of the list.
    assert time.process_time() - began < 10


def test_several_with_one_in_use_and_a_shared_file(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = fetched(context, "a/one", WEEK[0])
    store = Store(context.paths)
    put(store, "a/two", WEEK[0], shared=shared[0])
    busy = fetched(context, "a/busy", WEEK[0])
    mine = one(context)
    deleting = Deleting(mine)
    monkeypatch.setattr(mine.data.downloads, "busy_datasets", lambda: {"a/busy"})
    ids = ("raw/a/one", "raw/a/two", "raw/a/busy")
    shown = plan(deleting, *ids)
    # Both that use the file go, so its space comes back, once.
    assert shown.files == 1 and "1 of them are in use" in shown.notes[0]
    assert [r.done for r in click(deleting, *ids)] == [True, True, False]
    assert not shared[0].exists() and busy[0].exists()


# A stop halfway


def points(context: ApplicationContext, cuts: list[Cut]) -> int:
    """How many places there are to stop at, counted on this very deletion."""
    seen: list[str] = []
    child = os.fork()
    if not child:
        store_module._step = seen.append  # pyright: ignore
        Store(context.paths, testing=True).cut(cuts)
        os._exit(len(seen))
    return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])


@pytest.mark.parametrize("part", [False, True])
def test_a_stop_at_any_point_leaves_a_list_that_works(
    context: ApplicationContext, tmp_path: Path, part: bool
) -> None:
    data = context.paths.data_root
    fetched(context, NAME, *WEEK[:3])
    fetched(context, NAME, *WEEK[:3], kind="canonical")
    other = fetched(context, "a/b", WEEK[0])
    store = Store(context.paths, testing=True)
    cuts: list[Cut] = []
    for kind in ("raw", "canonical"):
        file = store.load(NAME, kind).latest.files[1].path
        cuts.append(Cut(kind, NAME, frozenset({file}) if part else None))
    before = tmp_path / "before"
    shutil.copytree(data, before)
    database = store.database.read_bytes()

    def again() -> None:
        shutil.rmtree(data)
        shutil.copytree(before, data)
        store.database.write_bytes(database)

    total = points(context, cuts)
    assert total >= 8
    saw_leftovers = False
    for index in range(total):
        again()
        child = os.fork()
        if not child:
            seen: list[str] = []

            def stop(label: str, seen: list[str] = seen, index: int = index) -> None:
                seen.append(label)
                if len(seen) == index + 1:
                    os._exit(7)

            store_module._step = stop  # pyright: ignore
            store.cut(cuts)
            os._exit(0)
        assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 7
        # What is listed is whole, for the page, with no word about a broken list.
        page = rows(context.paths, one(context).reader)
        assert page.unreadable == [] and all(row.state == "ready" for row in page.rows)
        assert "raw/a/b" in {row.id for row in page.rows}
        # Every file is either listed or offered: none is forgotten.
        listed_files = {
            str(store.location(d, f))
            for kind, name in store.names()
            for d in [store.load(name, kind)]
            for f in d.latest.files
        }
        on_disk = {str(p) for p in (data / "downloads-testing").rglob("*.csv")}
        left = {str(p) for p in store.leftovers()}
        assert on_disk == listed_files | left and not listed_files & left
        assert page.leftovers == len(left)
        saw_leftovers = saw_leftovers or bool(left)
        store.clear_leftovers()
        assert {str(p) for p in (data / "downloads-testing").rglob("*.csv")} == listed_files
        assert store.leftovers() == {} and not list((store.root / ".deleting").glob("*"))
        entries = store.entries()
        store.rebuild()
        assert store.entries() == entries
        assert other[0].exists()
    assert saw_leftovers


def test_a_file_that_cannot_be_deleted_is_offered_again(context: ApplicationContext) -> None:
    paths = fetched(context, NAME, *WEEK[:2])
    folder = paths[0].parent
    folder.chmod(0o500)
    try:
        (result,) = click(Deleting(one(context)), TRADES)
        assert not result.done and "offered again" in result.message
        page = rows(context.paths, one(context).reader)
        assert (page.rows, page.leftovers) == ([], 2)
    finally:
        folder.chmod(0o700)
    assert Store(context.paths).clear_leftovers().bytes > 0
    assert there(paths) == []


def test_a_leftover_that_was_downloaded_again_is_not_a_leftover(
    context: ApplicationContext,
) -> None:
    paths = fetched(context, NAME, *WEEK[:2])
    store = Store(context.paths)
    manifest = store.folder("raw", NAME) / "dataset.json"
    said = manifest.read_text()
    folder = paths[0].parent
    folder.chmod(0o500)
    try:
        store.cut([Cut("raw", NAME)])
    finally:
        folder.chmod(0o700)
    assert len(store.leftovers()) == 2
    manifest.write_text(said)
    assert store.leftovers() == {}
    store.clear_leftovers()
    assert len(there(paths)) == 2


# The adapters' own program


def test_the_programs_own_list_goes_with_its_last_file(context: ApplicationContext) -> None:
    paths = fetched(context, NAME, *WEEK[:2], folder="adapters-testing", market=PERP)
    store = Store(context.paths)
    beside = paths[0].parent / "dataset.json"
    shutil.copy(store.folder("raw", NAME) / "dataset.json", beside)
    deleting = Deleting(one(context))
    assert plan(deleting, TRADES).ways == ["all"]
    click(deleting, TRADES)
    assert there(paths) == [] and not beside.exists()


def test_a_stranger_among_the_datasets_stops_every_deletion(context: ApplicationContext) -> None:
    """A dataset that cannot be read might use the same files."""
    paths = fetched(context, NAME, WEEK[0])
    fetched(context, "a/broken", WEEK[0])
    (Store(context.paths).folder("raw", "a/broken") / "dataset.json").write_text("{")
    with pytest.raises(StoreError, match="cannot be read"):
        plan(Deleting(one(context)), TRADES)
    assert paths[0].exists()
