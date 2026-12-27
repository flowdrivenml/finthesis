"""Check that every package in packages.toml really provides its import.

Uses the network, so it is run by hand: it reads the list of files inside each
package's newest wheel from pypi.org, without downloading or installing it.
"""

import io
import json
import struct
import sys
import tarfile
import tomllib
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIST = Path(__file__).resolve().parents[2] / "forge/lab/projects/packages.toml"
AGENT = {"User-Agent": "finthesis-check"}


def fetch(url: str, headers: dict[str, str] | None = None) -> bytes:
    request = urllib.request.Request(url, headers=AGENT | (headers or {}))
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def wheel_names(url: str, size: int) -> list[str]:
    """A wheel is a ZIP: its list of files sits at the end."""
    tail = fetch(url, {"Range": f"bytes={max(0, size - 65536)}-"})
    end = tail.rfind(b"PK\x05\x06")
    length, offset = struct.unpack("<II", tail[end + 12 : end + 20])
    listing = fetch(url, {"Range": f"bytes={offset}-{offset + length - 1}"})
    record = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 0, 0, length, 0, 0)
    with zipfile.ZipFile(io.BytesIO(listing + record)) as bundle:
        return [item.filename for item in bundle.filelist]


def sdist_names(url: str) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(fetch(url)), mode="r:*") as bundle:
        names = [n.partition("/")[2] for n in bundle.getnames()]
    return names + [
        n.partition("/")[2] for n in names if n.startswith(("src/", "python/", "lib/"))
    ]


def provides(module: str, names: list[str]) -> bool:
    return any(
        name == f"{module}.py"
        or name.startswith(f"{module}/")
        or name.startswith(f"{module}.")
        and name.endswith((".so", ".pyd", ".pyx"))
        or f"/purelib/{module}/" in name
        or f"/platlib/{module}/" in name
        for name in names
    )


def check(item: tuple[str, str]) -> str:
    module, package = item
    try:
        data = json.loads(fetch(f"https://pypi.org/pypi/{package}/json"))
        files = data["urls"]
        wheels = sorted(
            (f for f in files if f["filename"].endswith(".whl")),
            key=lambda f: f["size"],
        )
        if wheels:
            names = wheel_names(wheels[0]["url"], wheels[0]["size"])
        else:
            names = sdist_names(files[0]["url"])
        # A package may only pull in the one that holds the code.
        if not provides(module, names):
            return f"{module} = {package}: the package has no module {module}"
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        struct.error,
        zipfile.BadZipFile,
        tarfile.TarError,
    ) as exc:
        return f"{module} = {package}: {type(exc).__name__} {exc}"
    return ""


def main() -> int:
    imports = tomllib.loads(LIST.read_text(encoding="utf-8"))["imports"]
    with ThreadPoolExecutor(8) as pool:
        wrong = [line for line in pool.map(check, imports.items()) if line]
    print("\n".join(wrong) or f"All {len(imports)} entries are right.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
