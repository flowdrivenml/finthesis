"""An invented Kraken: two ZIPs, one of them in parts, and the public methods."""

import io
import json
import random
import zipfile
from datetime import UTC, date, datetime, timedelta

import httpx

HEADER = "timestamp,price,volume,type,order_type,misc,trade_id\n"


def stamp(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


def csv(days: list[date], first_id: int = 1) -> str:
    return HEADER + "".join(
        f"{stamp(d) + 60}.5,100.5000,0.25000000,b,m,,{first_id + i}\n" for i, d in enumerate(days)
    )


def archive(files: dict[str, str], start: str, end: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        for name, text in files.items():
            made.writestr(name, text)
        made.writestr("MANIFEST.json", json.dumps({"coverage": {"start": start, "end": end}}))
    return out.getvalue()


class Kraken:
    """The full archive ends on 31 March 2026; only that quarter has its own ZIP."""

    def __init__(self) -> None:
        old = [date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 1)]
        quarter = [date(2026, 1, 1), date(2026, 3, 31)]
        full = archive(
            {
                "XBTUSD.csv": csv(old),
                "ETHUSD.csv": csv(old[:1]),
                # Another pair's large file, which nobody here asks for.
                "ZZZ.csv": random.Random(1).randbytes(300_000).hex(),
            },
            "2013-09-11",
            "2026-03-31",
        )
        middle = len(full) // 3  # inside ZZZ.csv
        self.files = {
            "Kraken_Trades_Full.zip.part00": full[:middle],
            "Kraken_Trades_Full.zip.part01": full[middle:],
            "Kraken_Trades_2026Q1.zip": archive(
                {"XBTUSD.csv": csv(quarter, 3)}, "2026-01-01", "2026-03-31"
            ),
        }
        self.ranges: list[tuple[str, int, int]] = []
        self.asked: list[str] = []
        self.busy = 0
        self.ignore_range = False
        self.spoil = False
        self.offline = False

    def trades(self, request: httpx.Request) -> httpx.Response:
        since = int(request.url.params["since"])
        self.asked.append(request.url.params["since"])
        if self.busy:
            self.busy -= 1
            return httpx.Response(200, json={"error": ["EGeneral:Too many requests"]})
        start = since // 10**9
        day = datetime.fromtimestamp(start, UTC).date()
        if since == stamp(day) * 10**9:
            rows = [["100.5", "0.1", start + 1.0, "b", "m", "", 900]]
            after = str((start + 1) * 10**9)
        else:
            # The second page repeats the last trade and reaches the next day.
            rows = [
                ["100.5", "0.1", float(start), "b", "m", "", 900],
                ["101.0", "0.2", start + 1.0, "s", "l", "", 901],
                ["102.0", "0.3", stamp(day + timedelta(days=1)) + 1.0, "s", "l", "", 902],
            ]
            after = str((stamp(day + timedelta(days=1)) + 1) * 10**9)
        return httpx.Response(200, json={"error": [], "result": {"XXBTZUSD": rows, "last": after}})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.offline:
            raise httpx.ConnectError("offline", request=request)
        url = request.url
        if url.host == "api.kraken.com":
            if url.path.endswith("/AssetPairs"):
                pair = {"altname": "XBTUSD", "wsname": "XBT/USD"}
                return httpx.Response(200, json={"error": [], "result": {"XXBTZUSD": pair}})
            return self.trades(request)
        assert url.host == "assets.kraken.com"
        name = url.path.rsplit("/", 1)[1]
        if name == "Trades_Full_PARTS_SHA256SUMS.txt":
            return httpx.Response(
                200, text="".join(f"00  {n}\n" for n in self.files if ".part" in n)
            )
        if name not in self.files:
            return httpx.Response(404)
        body = self.files[name]
        if self.ignore_range:
            return httpx.Response(200, content=body)
        start, end = (int(v) for v in request.headers["range"].removeprefix("bytes=").split("-"))
        self.ranges.append((name, start, end))
        part = body[start : end + 1]
        # Spoil the packed bytes of the first pair only, not the table of contents.
        if self.spoil and start > 0 and end - start > 40 and part[:2] != b"PK" and end < 200:
            part = part[:-1] + bytes([part[-1] ^ 1])
        return httpx.Response(
            206,
            headers={
                "content-range": f"bytes {start}-{end}/{len(body)}",
                "content-length": str(len(part)),
            },
            stream=httpx.ByteStream(part),
        )
