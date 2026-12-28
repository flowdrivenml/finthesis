"""A saved result, or an earlier run, knows its exact files. Temporary copies only."""

import json
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from forge.datastore import data, reads
from forge.datastore.store import Cut, Store, StoreError, fingerprint
from forge.getdata import notebook as generated
from forge.getdata.targets import DataTarget
from forge.lab import Research, projects
from forge.lab.tracking import Metric, inspect, prepare, publish
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import my_data, my_reads
from forge.tests.integration.test_datastore import DAY, adapter_folder, context, write

__all__ = ["context"]

NAME = "binance/btcusdt-perp/trades"
START = 1_767_225_600 * 10**9  # 2026-01-01


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reads, "_session", {})
    monkeypatch.setattr(reads, "_said", set[str]())
    for name in ("FINTHESIS_RESEARCH_PROJECT_DIR", "JPY_SESSION_NAME"):
        monkeypatch.delenv(name, raising=False)


class Night:
    """One project with one notebook, and data that grows by days."""

    def __init__(self, context: ApplicationContext) -> None:
        self.context, self.paths = context, context.paths
        self.store = Store(context.paths)
        self.project = projects.initialize(context.paths, "night")
        self.name = projects.notebook(context.paths, self.project.id, "first").name
        self.notebook = f"notebooks/{self.name}"
        self.path = self.project.directory / self.notebook

    def days(self, *numbers: int, price: int = 1) -> None:
        """Downloaded days: originals with an address, and their standard format."""
        folder = self.paths.data_root / f"adapters-testing/{numbers[0]}-{price}"
        made: list[Path] = []
        for n in numbers:
            when = START + (n - 1) * DAY
            file = folder / f"{n:02}.parquet"
            made.append(write(file, times=(when, when + DAY - 1), price=Decimal(price)))
        self.store.add(adapter_folder(folder, *made))
        self.originals(*numbers, price=price)

    def originals(self, *numbers: int, price: int = 1) -> None:
        folder = self.paths.data_root / "downloads-testing/raw" / NAME
        folder.mkdir(parents=True, exist_ok=True)
        manifest = self.store.folder("raw", NAME) / "dataset.json"
        document: dict[str, Any]
        if manifest.is_file():
            document = json.loads(manifest.read_text())
        else:
            manifest.parent.mkdir(parents=True, exist_ok=True)
            document = {
                "kind": "raw",
                "name": NAME,
                "type": "trades",
                "format": "csv",
                "source": "binance",
                "versions": [{"version": 1, "created_at": "2026-01-01", "files": []}],
            }
        files: list[dict[str, Any]] = document["versions"][-1]["files"]
        for n in numbers:
            path = folder / f"trades-2026-01-{n:02}.csv"
            path.write_text(f"time,price\n{n},{price}\n")
            found, when = path.stat(), START + (n - 1) * DAY
            files[:] = [f for f in files if f["path"] != str(path)]
            files.append(
                {
                    "path": str(path),
                    "fingerprint": fingerprint(path),
                    "bytes": found.st_size,
                    "mtime_ns": found.st_mtime_ns,
                    "start_time": when,
                    "end_time": when + DAY - 1,
                    "key": f"2026-01-{n:02}",
                    "url": "https://example.com/a",
                }  # fmt: skip
            )
        manifest.write_text(json.dumps(document))
        self.store.rebuild()

    def run(self, code: str) -> Any:
        """The code as a cell of the notebook, in a process that has just started."""
        reads._session.clear()  # pyright: ignore[reportPrivateUsage]
        reads._said.clear()  # pyright: ignore[reportPrivateUsage]
        return self.cell(code)

    def cell(self, code: str) -> Any:
        names: dict[str, Any] = {
            "__file__": str(self.path.with_suffix(".py")), "data": data, "paths": self.paths,
            "date": date,
        }  # fmt: skip
        exec(code, names)
        return names.get("found")

    def frame(self, more: str = "") -> int:
        return self.run(f"found = data('{NAME}', paths=paths{more}).collect().height")

    @property
    def key(self) -> str:
        return self.notebook.replace(".ipynb", ".py")

    def notes(self) -> list[reads.Note]:
        return reads.load(self.project.directory, self.key).reads

    def shown(self) -> list[my_reads.MyRead]:
        self.path.with_suffix(".py").touch()
        return my_reads.readers(self.context, [("raw", NAME), ("canonical", NAME)])

    def choose(self, use: str, number: int = 0) -> None:
        body = my_reads.MyChoice.model_validate(
            {
                "id": self.shown()[number].id,
                "project": self.project.id,
                "notebook": self.key,
                "use": use,
            }  # fmt: skip
        )
        my_reads.choose(self.context, body)


@pytest.fixture
def night(context: ApplicationContext) -> Night:
    return Night(context)


def test_added_days_are_said_and_either_files_can_be_used(
    night: Night, capsys: pytest.CaptureFixture[str]
) -> None:
    night.days(1, 2)
    assert night.frame() == 4
    assert night.frame() == 4 and capsys.readouterr().out == ""
    version = night.store.load(NAME, "canonical").latest.version
    night.days(3, 4, 5)
    # The very thing that was silent: the version number is still the same.
    assert night.store.load(NAME, "canonical").latest.version == version
    assert night.frame() == 10
    assert "this now reads 3 more days than this notebook read before." in capsys.readouterr().out
    (shown,) = night.shown()
    assert (shown.different, shown.lost, shown.use, shown.files) == (
        "This now reads 3 more days than this notebook read before.", "", "new", 2,
    )  # fmt: skip
    night.choose("same")
    assert night.frame() == 4
    assert "reading the same files as before" in capsys.readouterr().out
    night.choose("new")
    assert night.frame() == 10 and capsys.readouterr().out == ""
    assert night.shown()[0].different == ""


def test_only_the_asked_time_counts(night: Night, capsys: pytest.CaptureFixture[str]) -> None:
    night.days(1, 2)
    two = ", start='2026-01-01', end='2026-01-03'"
    assert night.frame(two) == 4
    night.days(3)
    assert night.frame(two) == 4 and capsys.readouterr().out == ""
    assert [len(n.files) for n in night.notes()] == [2]


def test_a_changed_file_is_named(night: Night, capsys: pytest.CaptureFixture[str]) -> None:
    night.days(1, 2)
    code = f"found = data('{NAME}', kind='raw', paths=paths)"
    first = night.run(code)
    night.originals(2, price=9)  # the source gave another file for the same day
    assert night.run(code) == first
    assert "this now reads 1 different file than" in capsys.readouterr().out
    (shown,) = night.shown()
    assert shown.lost.startswith("trades-2026-01-02.csv was changed. It can be downloaded again.")
    with pytest.raises(FinThesisError, match=r"trades-2026-01-02\.csv was changed"):
        night.choose("same")


def test_a_deleted_file_is_named_until_the_same_one_is_back(night: Night) -> None:
    night.days(1, 2, 3)
    code = f"found = data('{NAME}', kind='raw', paths=paths)"
    assert len(night.run(code)) == 3
    night.choose("same")
    path = next(p for p in night.run(code) if "01-02" in p.name)
    kept = path.read_bytes()
    cut = Cut("raw", NAME, frozenset({str(path)}))
    night.store.cut([cut], token=night.store.weigh([cut]).token)
    assert not path.exists()
    (shown,) = night.shown()
    assert shown.different == "This now reads 1 fewer day than this notebook read before."
    assert "trades-2026-01-02.csv was deleted. It can be downloaded again." in shown.lost
    with pytest.raises(StoreError, match="not all here.*was deleted.*choose the new files"):
        night.run(code)
    # A new download that differs is not the same file; an identical one is.
    night.originals(2, price=7)
    with pytest.raises(StoreError, match="not all here"):
        night.run(code)
    night.originals(2)
    assert path.read_bytes() == kept
    assert len(night.run(code)) == 3 and night.shown()[0].lost == ""


def test_get_datas_own_reader_is_noted_day_by_day(
    night: Night, capsys: pytest.CaptureFixture[str]
) -> None:
    night.originals(1, 2, 3)
    folder = night.store.folder("raw", NAME)
    head = generated._HEAD  # pyright: ignore[reportPrivateUsage]

    def day(n: int) -> list[Path]:
        return night.cell(f"{head}\nfound = files_of({str(folder)!r}, date(2026, 1, {n}))")

    before = day(1)
    assert [p.name for p in (*before, *day(2))] == [
        "trades-2026-01-01.csv", "trades-2026-01-02.csv",
    ]  # fmt: skip
    (note,) = night.notes()
    assert note.days == [date(2026, 1, 1), date(2026, 1, 2)] and len(note.files) == 2
    # Looking at another day is not a difference.
    day(3)
    night.originals(4)
    assert day(1) == before and capsys.readouterr().out == ""
    night.originals(1, price=5)
    day(1)
    assert "this now reads 1 different file than" in capsys.readouterr().out
    assert night.shown()[0].format == "original"
    with pytest.raises(ValueError, match="There is no file"):
        day(9)


def test_a_reader_without_finthesis_still_works(
    night: Night, monkeypatch: pytest.MonkeyPatch
) -> None:
    night.originals(1)
    monkeypatch.setitem(sys.modules, "forge.datastore.reads", None)
    head = generated._HEAD  # pyright: ignore[reportPrivateUsage]
    folder = str(night.store.folder("raw", NAME))
    assert len(night.cell(f"{head}\nfound = files_of({folder!r}, date(2026, 1, 1))")) == 1


def result(night: Night, run: UUID) -> dict[str, Any]:
    research = Research.open(night.project.id, root=night.paths.root, notebook=night.name)
    metrics = {"x": Metric(value=1, meaning="rows", unit="rows")}
    return publish(research, prepare(research, run, metrics=metrics)).manifest["result"]


def test_a_saved_result_holds_its_files(night: Night, capsys: pytest.CaptureFixture[str]) -> None:
    # The project's own notebook is Jupyter's here, which is named by its session.
    os.environ["FINTHESIS_RESEARCH_PROJECT_DIR"] = str(night.project.directory)
    os.environ["JPY_SESSION_NAME"] = night.notebook
    try:
        plain = result(night, uuid4())
        assert "data" not in plain  # as every older result
        night.days(1, 2)
        night.frame()
        run = uuid4()
        payload = result(night, run)
        (read,) = payload["data"]
        assert (read["name"], read["version"], len(read["files"])) == (NAME, None, 2)
        assert {f["first"] for f in read["files"]} == {"2026-01-01", "2026-01-02"}
        assert str(night.paths.root) not in json.dumps(payload["data"])
        assert result(night, run) == payload
        night.days(3)
        night.frame()
        assert "this now reads 1 more day than the saved result." in capsys.readouterr().out
        research = Research.open(night.project.id, root=night.paths.root)
        kept = inspect(research, run).manifest["result"]
        assert my_reads.said(night.store, my_reads.of_result(kept)[0]) == (
            "This now reads 1 more day than the saved result.", "",
        )  # fmt: skip
        # The new files are chosen, and later that old result's files again.
        (shown,) = my_reads.readers(night.context, [("canonical", NAME)])
        assert shown.result == str(run)
        body = my_reads.MyChoice(
            id=shown.id, project=UUID(night.project.id), notebook=night.notebook, use="new"
        )
        my_reads.choose(night.context, body)
        assert night.frame() == 6 and capsys.readouterr().out == ""
        assert my_reads.use_result(night.context, UUID(night.project.id), kept) == night.notebook
        assert night.frame() == 4
        assert "the same files as the saved result" in capsys.readouterr().out
        assert inspect(research, run).manifest["result"] == kept
    finally:
        del os.environ["FINTHESIS_RESEARCH_PROJECT_DIR"], os.environ["JPY_SESSION_NAME"]


@pytest.mark.asyncio
async def test_results_say_it_and_offer_the_files(
    night: Night, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    from fastapi import FastAPI

    from forge.studio import history

    monkeypatch.setenv("FINTHESIS_RESEARCH_PROJECT_DIR", str(night.project.directory))
    monkeypatch.setenv("JPY_SESSION_NAME", night.notebook)
    night.originals(1, 2)
    data(NAME, kind="raw", paths=night.paths)
    run = uuid4()
    result(night, run)
    research = Research.open(night.project.id, root=night.paths.root)
    digest = inspect(research, run).manifest["sha256"]
    night.originals(3)
    app = FastAPI()
    app.include_router(history.router(night.context))
    base = f"http://test/history/{night.project.id}/snapshots/{run}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
        first = (await client.get(f"{base}?digest={digest}")).raise_for_status().json()["first"]
        assert first["same_files"] is True
        assert f"{NAME}: This now reads 1 more day than the saved result." in first["changes"]
        assert {
            "section": "data",
            "label": NAME,
            "value": "2 files, 2026-01-01 to 2026-01-02",
        } in first["rows"]
        said = (await client.post(f"{base}/same-files")).raise_for_status().json()
        assert said == {"notebook": night.notebook}
        assert len(data(NAME, kind="raw", paths=night.paths)) == 2
        (night.paths.data_root / "downloads-testing/raw" / NAME / "trades-2026-01-01.csv").unlink()
        refused = await client.post(f"{base}/same-files")
        assert refused.status_code == 409 and "trades-2026-01-01.csv" in refused.text


def test_a_very_large_list_is_only_counted() -> None:
    file = reads.ReadFile(
        name="a", fingerprint="sha256:" + "0" * 64, bytes=1, first=None, last=None, again=True
    )
    small = reads.Read(kind="raw", name="small", files=[file])
    large = reads.Read(kind="raw", name="large", files=[file] * 1000)
    one, other = reads.fitted([small, large], 5000)
    assert one == small and (other.files, other.omitted) == ([], 1000)


def test_a_list_that_cannot_be_kept_never_stops_a_read(
    night: Night, capsys: pytest.CaptureFixture[str]
) -> None:
    night.days(1)
    file = night.project.directory / reads.FOLDER / f"{night.key}.json"
    file.parent.mkdir(parents=True)
    file.write_text("{broken")
    assert night.frame() == 2
    assert "could not be noted" in capsys.readouterr().out
    assert file.read_text() == "{broken"
    # Outside a notebook nothing is written at all.
    file.unlink()
    assert data(NAME, paths=night.paths).collect().height == 2
    assert not list((night.project.directory / reads.FOLDER).rglob("*.json"))


CELL = f"from forge.datastore import data\nprint('ROWS', data('{NAME}').collect().height)"


def outside(night: Night, *command: str, **more: str) -> str:
    """A real program, on the temporary checkout and in its testing storage."""
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("FINTHESIS_", "JPY_", "MARIMO"))
    }
    env |= {"FINTHESIS_PROJECT_ROOT": str(night.paths.root), "HOME": str(night.paths.root), **more}
    done = subprocess.run(
        [sys.executable, *command], env=env, capture_output=True, text=True, timeout=90,
        cwd=night.paths.root,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stdout


def visible(night: Night) -> None:
    """The programs open the everyday storage of the temporary checkout."""
    root = night.paths.data_root
    (root / "store").symlink_to(root / "store-testing", target_is_directory=True)


def test_a_real_marimo_notebook_is_recognised(night: Night) -> None:
    pytest.importorskip("marimo")
    night.days(1, 2)
    visible(night)
    body = "".join(f"    {line}\n" for line in CELL.splitlines())
    file = night.project.directory / "notebooks/real.py"
    file.write_text(
        f"import marimo\n\napp = marimo.App()\n\n\n@app.cell\ndef _():\n{body}    return\n\n\n"
        'if __name__ == "__main__":\n    app.run()\n'
    )
    assert "ROWS 4" in outside(night, str(file))
    # Exporting runs it in the same kind of kernel as the editor.
    folder = night.project.directory
    (folder / reads.FOLDER / "notebooks/real.py.json").unlink()
    out = str(night.paths.root / "out.html")
    outside(night, "-m", "marimo", "export", "html", str(file), "-o", out,
            FINTHESIS_RESEARCH_PROJECT_DIR=str(folder))  # fmt: skip
    (note,) = reads.load(folder, "notebooks/real.py").reads
    assert len(note.files) == 2


def test_a_real_jupyter_kernel_is_recognised(night: Night) -> None:
    pytest.importorskip("ipykernel")
    night.days(1, 2)
    visible(night)
    code = f"""
from jupyter_client.manager import start_new_kernel
manager, client = start_new_kernel(kernel_name="python3")
def show(message):
    if message["msg_type"] in ("stream", "error"):
        print(message["content"])
client.execute_interactive({CELL!r}, timeout=60, output_hook=show)
client.stop_channels()
manager.shutdown_kernel(now=True)
"""
    out = outside(night, "-c", code,
                  FINTHESIS_RESEARCH_PROJECT_DIR=str(night.project.directory),
                  JPY_SESSION_NAME=night.notebook)  # fmt: skip
    assert "ROWS 4" in out
    (note,) = reads.load(night.project.directory, night.notebook).reads
    assert len(note.files) == 2


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_an_earlier_get_data_notebook_is_offered_a_new_cell(night: Night, editor: Any) -> None:
    folder = night.store.folder("raw", NAME)
    item = DataTarget.model_validate(
        {"source": "binance", "symbol": "BTCUSDT", "type": "perpetual", "category": "linear"}
    )
    source = generated.Source(item, folder, date(2026, 1, 1), date(2026, 1, 2), "trades")
    here = repr(str(folder))
    now = generated.content(editor, [source])
    assert my_data._follows(now, here)  # pyright: ignore[reportPrivateUsage]
    before = now.replace("forge.datastore.reads", "forge.elsewhere")
    assert not my_data._follows(before, here)  # pyright: ignore[reportPrivateUsage]
    code, variable, function = generated.loader(source, before)
    added = my_data._with_cell(  # pyright: ignore[reportPrivateUsage]
        before, editor == "marimo", code, [variable, function]
    )
    assert my_data._follows(added, here)  # pyright: ignore[reportPrivateUsage]
    # A new cell for one dataset says nothing about another that the old cells open.
    other = my_data._with_cell(  # pyright: ignore[reportPrivateUsage]
        before, editor == "marimo", code.replace(here, "'/another'"), [variable, function]
    )
    assert not my_data._follows(other, here)  # pyright: ignore[reportPrivateUsage]
