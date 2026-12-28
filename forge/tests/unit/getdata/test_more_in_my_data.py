"""My data opens what the sources with their own page sent, like any other data."""

from pathlib import Path

import httpx

from forge.getdata import notebook
from forge.studio.my_dataset import reads_as, target_of

from .more_sources import context, run
from .test_lighter import FIRST, NAME, SECOND, SOL, Bucket


def test_a_dataset_says_how_it_is_read(tmp_path: Path) -> None:
    ctx = context(tmp_path, httpx.MockTransport(Bucket(FIRST, SECOND)))
    run(ctx, SOL, "trades", FIRST, SECOND)
    dataset = ctx.data.load(NAME, "raw")
    assert reads_as(dataset) == (SOL, "trades")
    # Its days are asked for on the page of the source, not here.
    assert target_of(dataset) is None

    source = notebook.Source(SOL, ctx.data.folder("raw", NAME), FIRST, SECOND, "trades")
    code, variable, function = notebook.loader(source, "")
    names: dict[str, object] = {}
    exec(code, names)
    assert (variable, function) == ("trades_1", "read_trades_1")
    frame = names[variable]
    assert frame["price_scaled"].to_list() == [214.683, 214.684]  # pyright: ignore[reportIndexIssue, reportUnknownMemberType]
