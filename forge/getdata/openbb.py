"""Companies, economy and options through OpenBB: the notebook, never the data.

OpenBB loads the table inside the notebook, with the user's own installation and
keys. Nothing here imports it, and no table is stored.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from forge.lab import environments as env
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.switched_off import is_off

from .catalogue import DataTopic, DataTopicSource

# The first version with these calls.
NEEDS = 5
_WORD = r"^[A-Za-z0-9._^=+-]{0,32}$"


class TopicValues(BaseModel):
    """What the person filled in. Each value is safe to write into code."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(default="", pattern=_WORD)
    country: str = Field(default="united_states", pattern=r"^[a-z_]{2,40}$")
    code: str = Field(default="", pattern=_WORD)
    region: Literal[
        "america",
        "north_america",
        "europe",
        "japan",
        "asia_pacific_ex_japan",
        "developed",
        "developed_ex_us",
        "emerging",
    ] = "america"
    factor: Literal["5_factors", "3_factors", "momentum", "st_reversal", "lt_reversal"] = (
        "5_factors"
    )
    frequency: Literal["daily", "weekly", "monthly", "annual"] = "monthly"
    period: Literal["annual", "quarterly", "ttm"] = "quarterly"
    start: dt.date | None = None
    end: dt.date | None = None
    date: dt.date | None = None


def arguments(source: DataTopicSource, values: TopicValues) -> list[str]:
    written: list[str] = []
    for name in source.args:
        if name == "pit_mode":
            written.append("pit_mode=True")
            continue
        value: object = getattr(values, {"start_date": "start", "end_date": "end"}.get(name, name))
        if name in ("symbol", "code") and not value:
            raise FinThesisError(f"Fill in the {name} first.")
        if value is not None:
            written.append(f"{name}={str(value)!r}")
    return written


def _guard(call: str) -> list[str]:
    return [
        f"if not hasattr(obb, {call.split('.')[0]!r}):",
        f'    raise RuntimeError("This call needs OpenBB {NEEDS}.0 or later.")',
    ]


def _run(call: str, written: list[str], nothing: str) -> list[str]:
    called = f"obb.{call}({', '.join(written)})"
    if len(called) > 84:
        called = f"obb.{call}(\n" + "".join(f"        {a},\n" for a in written) + "    )"
    return [
        "try:",
        f"    table = {called}.to_df()",
        "    if table.index.name:",
        "        table = table.reset_index()",
        "except EmptyDataError:",
        "    table = None",
        "except OpenBBError as error:",
        '    if "Missing credential" in str(error):',
        "        raise",
        "    table = None",
        "if table is None or table.empty:",
        f"    print({nothing!r})",
    ]


_IMPORTS = [
    "from openbb import obb",
    "from openbb_core.app.model.abstract.error import OpenBBError",
    "from openbb_core.provider.utils.errors import EmptyDataError",
]


def code(topic: DataTopic, source: DataTopicSource, values: TopicValues) -> str:
    lines = [f"# {topic.name}: {source.name}, with obb.{source.call}."]
    if topic.note:
        lines.append(f"# {topic.note}")
    if source.published:
        lines.append(f"# {source.published} is when the row could be known. It is shown first.")
    else:
        lines.append("# This table does not say when it was published.")
    if "pit_mode" in source.args:
        lines.append(
            "# pit_mode=True gives the numbers as first reported; False gives restated ones."
        )
    if source.key:
        lines.append("# Needs your own free key, stored in OpenBB as its documentation says:")
        lines.append("# https://docs.openbb.co/odp/python/settings/authorization")
    lines += [*_IMPORTS, "", *_guard(source.call)]
    lines += _run(source.call, arguments(source, values), f"{source.name} returned nothing.")
    if source.published:
        column = source.published
        lines += [
            f"if table is not None and {column!r} in table:",
            f"    table = table[[{column!r}, *[c for c in table.columns if c != {column!r}]]]",
        ]
    lines.append("table")
    return "\n".join(lines)


def any_code(call: str, required: list[str]) -> str:
    """A notebook for a call found by searching."""
    lines = [f"# obb.{call}, found in your OpenBB."]
    if required:
        lines.append(f"# Fill in before running: {', '.join(required)}.")
    lines.append("# Check whether the table says when each row was published.")
    lines += [*_IMPORTS, "", *_guard(call)]
    lines += _run(call, [f'{name}=""' for name in required], "The source returned nothing.")
    lines.append("table")
    return "\n".join(lines)


def _site(paths: ProjectPaths, environment: str) -> Path | None:
    with env.lease(paths, environment) as (python, _):
        found = list(python.parent.parent.glob("lib/python*/site-packages/openbb"))
    return found[0] if found else None


class OpenbbCall(BaseModel):
    call: str
    about: str
    # The values it cannot do without.
    required: list[str] = []


@lru_cache(maxsize=2)
def _reference(file: Path, changed: int) -> tuple[OpenbbCall, ...]:
    paths = cast(dict[str, Any], json.loads(file.read_bytes()).get("paths", {}))
    calls: list[OpenbbCall] = []
    for path, about in sorted(paths.items()):
        standard = about.get("parameters", {}).get("standard", [])
        call = path.strip("/").replace("/", ".")
        if not all(part.isidentifier() for part in call.split(".")):
            continue
        calls.append(
            OpenbbCall(
                call=call,
                about=str(about.get("description", "")).split("\n")[0][:240],
                required=[
                    str(p["name"])
                    for p in standard
                    if not p.get("optional", True) and str(p.get("name", "")).isidentifier()
                ],
            )
        )
    return tuple(calls)


def calls(paths: ProjectPaths, environment: str) -> tuple[OpenbbCall, ...]:
    """Every call of the installed OpenBB, read from its own file."""
    site = _site(paths, environment)
    file = site / "assets" / "reference.json" if site else None
    found = _reference(file, file.stat().st_mtime_ns) if file and file.is_file() else ()
    # A new installation holds an empty list until OpenBB has run once.
    if not found:
        raise FinThesisError(
            "OpenBB has not written its list of calls yet. Run one OpenBB notebook first."
        )
    return found


def search(found: tuple[OpenbbCall, ...], text: str, limit: int = 30) -> list[OpenbbCall]:
    words = text.lower().split()
    if not words:
        return []
    found = tuple(c for c in found if not is_off(c.call.split(".")[0]))
    return [c for c in found if all(w in f"{c.call} {c.about}".lower() for w in words)][:limit]


class CftcMarket(BaseModel):
    code: str
    name: str


_CFTC = """
import json, sys, warnings
warnings.filterwarnings("ignore")
from openbb import obb
table = obb.cftc.cot_search(query=sys.argv[1]).to_df()
print("\\n" + json.dumps(table[["code", "name"]].head(30).astype(str).to_dict("records")))
"""


def cftc_markets(paths: ProjectPaths, environment: str, text: str) -> list[CftcMarket]:
    """OpenBB's own search, run in the user's environment when they press Search."""
    with env.lease(paths, environment) as (python, _), tempfile.TemporaryDirectory() as folder:
        try:
            done = subprocess.run(
                [str(python), "-I", "-c", _CFTC, text],
                capture_output=True,
                text=True,
                timeout=180,
                cwd=folder,
                check=True,
            )
            rows = json.loads(done.stdout.strip().splitlines()[-1])
        except (subprocess.SubprocessError, OSError, ValueError, IndexError):
            raise FinThesisError("OpenBB's CFTC search did not answer.") from None
    return [CftcMarket.model_validate(row) for row in rows]
