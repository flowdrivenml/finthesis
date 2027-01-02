"""Stands in for finthesis-adapters: the same commands and answers, for two invented trades."""

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from forge.datastore.formats import arrow, formats, schema


def main() -> int:
    notes, step, *more = sys.argv[1:]
    control = Path(notes)
    if step == "list":
        says = control / "says"
        said = says.read_text() if says.exists() else ""
        if said and said not in ("formats", "fails"):
            print(said)
            return 0
        versions = {
            name: 9 if said == "formats" else one.version for name, one in formats().items()
        }
        offer = {"source": "binance", "data": "trades", "format": "trades", "size": 0.5}
        offer |= {"markets": ["spot", "um", "cm"], "event_time": True, "receive_time": False}
        offer |= {"confirmed": "2026-12-31"}
        offer["only"] = "the amount paid and, for spot, “best match”"
        bybit = offer | {"source": "bybit", "markets": ["spot", "linear", "inverse"]}
        offers = [offer, bybit, bybit | {"data": "order-book", "format": "depth"}]
        print(
            json.dumps({"program": "finthesis-adapters", "formats": versions, "converts": offers})
        )
        return int(said == "fails")
    folder, *flags = more
    asked = dict(flag.removeprefix("--").split("=", 1) for flag in flags)
    day = asked["start"]
    for name, words in (("fail", None), ("wait", "waiting")):
        if (control / name).exists() and (control / name).read_text() == day:
            if words is None:
                print(f"Error: {day}: nothing was made: line 3 is odd", file=sys.stderr)
                return 1
            (control / words).touch()
            time.sleep(60)
    raw = json.loads((Path(folder) / "dataset.json").read_text())
    (file,) = [f for f in raw["versions"][-1]["files"] if day in f["key"]]
    market = raw["markets"][0]["id"]
    at = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp()) * 10**9
    values = {"market": market, "side": "buy", "price": 1, "size": 2, "size_unit": "base"}
    kind = schema("trades", "binance")
    rows = [
        {name: None for name in kind.names} | values | {"event_time": at, "trade_id": str(n)}
        for n in (1, 2)
    ]
    out = Path(asked["out"]) / "canonical" / raw["name"]
    out.mkdir(parents=True)
    made = out / f"{day}.{file['fingerprint'][7:15]}.parquet"
    # Two originals never give the same bytes, as with the real program.
    marks = kind.metadata | {b"finthesis.original": file["fingerprint"].encode()}
    table = arrow().Table.from_pylist(rows, schema=kind.with_metadata(marks))
    arrow("parquet").write_table(table, made)
    from forge.datastore.store import fingerprint

    entry = {
        "path": made.name,
        "fingerprint": fingerprint(made),
        "bytes": made.stat().st_size,
        "key": day,
        "original": file["fingerprint"],
        "rows": 2,
        "warnings": ["3 trade numbers are skipped"] if day.endswith("-01") else [],
    }
    version = {"version": 1, "created_at": day, "adapter": "binance-trades 1", "files": [entry]}
    version["made_from"] = [{"name": raw["name"], "version": raw["versions"][-1]["version"]}]
    document = {key: raw.get(key) for key in ("finthesis", "name", "source", "terms", "markets")}
    document |= {"kind": "canonical", "type": "trades", "format": "trades v1"}
    (out / "dataset.json").write_text(json.dumps(document | {"versions": [version]}))
    print(json.dumps({"folder": str(out)}))
    return 0


sys.exit(main())
