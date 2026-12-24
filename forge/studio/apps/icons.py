"""Icons, chosen on the server and asked for by app ID.

The order is the app's own icon, then Flathub's, then a bundled brand mark. The
interface draws a symbol for the goal when none of these exists. Only PNG and SVG
are served, small ones, and only from folders where programs keep their icons.
"""

import configparser
import os
import struct
import time
import zlib
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

import httpx

from forge.studio.apps import catalogue, desktop_files
from forge.studio.apps.discovery import Scan

LIMIT = 512 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
TYPES = {".png": "image/png", ".svg": "image/svg+xml"}
FLATHUB_ICONS = "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/"
RETRY = 3600

type Icon = tuple[bytes, str]


def allowed_folders() -> list[Path]:
    home = Path.home()
    roots = [*desktop_files.data_folders(), home / ".icons", Path("/usr/share")]
    roots += [Path("/var/lib/flatpak"), Path("/var/lib/snapd"), Path("/snap"), Path("/opt")]
    return [item.resolve() for item in roots]


def read(path: Path) -> Icon | None:
    """The file's bytes, if it is really a small image inside an allowed folder."""
    try:
        real = path.resolve(strict=True)
        kind = TYPES.get(real.suffix.lower())
        if not kind or not real.is_file() or real.stat().st_size > LIMIT:
            return None
        if not any(real.is_relative_to(root) for root in allowed_folders()):
            return None
        data = real.read_bytes()
    except OSError:
        return None
    if kind == "image/png":
        return (data, kind) if data.startswith(PNG) else None
    start = data[:1024].lstrip(b"\xef\xbb\xbf").lstrip()
    return (data, kind) if start.startswith(b"<") and b"<svg" in data[:4096] else None


def _png(width: int, height: int, rows: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return PNG + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def from_ico(data: bytes) -> bytes | None:
    """The largest picture of an ICO file as a PNG. Web favicons come this way."""
    try:
        reserved, kind, count = struct.unpack_from("<HHH", data)
        if reserved or kind != 1:
            return None
        found: list[tuple[int, int, int]] = []
        for number in range(min(count, 32)):
            width, *_, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * number)
            found.append((width or 256, offset, size))
        for _, offset, size in sorted(found, reverse=True):
            image = data[offset : offset + size]
            if image.startswith(PNG):
                return image
            head, width, double, _, bits, packed = struct.unpack_from("<IiiHHI", image)
            height = double // 2
            if bits != 32 or packed or not (0 < width <= 256 and 0 < height <= 256):
                continue
            pixels = image[head : head + width * height * 4]
            if len(pixels) != width * height * 4:
                continue
            rows = bytearray()
            # A bitmap is stored bottom row first, as blue, green, red, alpha.
            for row in range(height - 1, -1, -1):
                line = bytearray(pixels[row * width * 4 : (row + 1) * width * 4])
                line[0::4], line[2::4] = line[2::4], line[0::4]
                rows += b"\0" + line
            return _png(width, height, bytes(rows))
    except struct.error:
        return None
    return None


def shipped(source: catalogue.PackageIcon) -> Icon | None:
    """A logo from a package installed beside Studio, named by the list."""
    try:
        path = Path(str(distribution(source.distribution).locate_file(source.path)))
        if path.stat().st_size > LIMIT:
            return None
        data = path.read_bytes()
    except (PackageNotFoundError, OSError):
        return None
    if data.startswith(PNG):
        return data, "image/png"
    converted = from_ico(data)
    return (converted, "image/png") if converted else None


def _themes() -> list[str]:
    """The desktop's icon theme, what it inherits, then the common fallback."""
    home = Path.home()
    config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
    chosen: list[str] = []
    for file, section, key in (
        (config / "kdeglobals", "Icons", "Theme"),
        (config / "gtk-3.0/settings.ini", "Settings", "gtk-icon-theme-name"),
    ):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read_string(file.read_text(encoding="utf-8"))
            chosen.append(parser[section][key])
        except (OSError, UnicodeDecodeError, configparser.Error, KeyError):
            continue
    return chosen


def _theme_folders(name: str) -> list[Path]:
    if not name or "/" in name or name.startswith("."):
        return []
    bases = [Path.home() / ".icons", *(f / "icons" for f in desktop_files.data_folders())]
    return [base / name for base in bases if (base / name).is_dir()]


def _inherited(name: str) -> list[str]:
    for folder in _theme_folders(name):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read_string((folder / "index.theme").read_text(encoding="utf-8"))
            return [p for p in parser["Icon Theme"].get("Inherits", "").split(",") if p]
        except (OSError, UnicodeDecodeError, configparser.Error, KeyError):
            continue
    return []


def _size(path: Path) -> int:
    """Scalable images first, then the largest drawn size."""
    if path.suffix == ".svg":
        return 100_000
    for part in reversed(path.parts[:-1]):
        head = part.split("x")[0].split("@")[0]
        if head.isdigit():
            return int(head)
    return 0


class ThemeIndex:
    """Application icons by name, one map per theme in order of preference."""

    def __init__(self) -> None:
        names: list[str] = []
        for name in _themes():
            names += [name, *_inherited(name)]
        names = list(dict.fromkeys([*names, "hicolor"]))
        self.themes = [self._index(name) for name in names]
        self.themes.append(
            {
                path.stem: path
                for folder in desktop_files.data_folders()
                for path in sorted(folder.glob("pixmaps/*"))
                if path.suffix in TYPES
            }
        )

    @staticmethod
    def _index(name: str) -> dict[str, Path]:
        best: dict[str, Path] = {}
        for folder in _theme_folders(name):
            for pattern in ("*/apps", "apps", "apps/*"):
                for apps in folder.glob(pattern):
                    for path in apps.glob("*"):
                        if path.suffix not in TYPES:
                            continue
                        old = best.get(path.stem)
                        if old is None or _size(path) > _size(old):
                            best[path.stem] = path
        return best

    def find(self, name: str) -> Icon | None:
        if not name:
            return None
        if os.path.isabs(name):
            return read(Path(name))
        for theme in self.themes:
            if (path := theme.get(name)) and (icon := read(path)):
                return icon
        return None


class Icons:
    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self._themes: tuple[float, ThemeIndex] | None = None
        self._failed: dict[str, float] = {}

    def _local(self, scan: Scan, identity: str) -> Icon | None:
        if not self._themes or self._themes[0] != scan.made:
            self._themes = (scan.made, ThemeIndex())
        index = self._themes[1]
        if other := scan.others.get(identity):
            return index.find(other.icon)
        found = scan.tools.get(identity)
        if not found:
            return None
        names = [found.entry.icon] if found.entry else []
        names += [*found.tool.desktop_ids, *found.tool.commands, *found.tool.icon_names]
        return next((icon for name in names if (icon := index.find(name))), None)

    def flathub(self, app: str, url: str = "") -> Icon | None:
        """Flathub's picture for an app ID, kept on disk. Quiet when offline."""
        saved = self.cache / "icons" / (app + ".png")
        try:
            data = saved.read_bytes()
            return (data, "image/png")
        except OSError:
            pass
        if time.monotonic() - self._failed.get(app, -RETRY) < RETRY:
            return None
        try:
            reply = httpx.get(
                url or FLATHUB_ICONS + app + ".png",
                timeout=4,
                headers={"User-Agent": "FinThesis-Studio"},
            )
            data = reply.content
            if reply.status_code != 200 or len(data) > LIMIT or not data.startswith(PNG):
                raise ValueError
        except (httpx.HTTPError, ValueError):
            self._failed[app] = time.monotonic()
            return None
        try:
            saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            saved.write_bytes(data)
        except OSError:
            pass
        return (data, "image/png")

    def get(self, scan: Scan, identity: str) -> Icon | None:
        if icon := self._local(scan, identity):
            return icon
        tool = catalogue.tool(identity)
        if not tool:
            return None
        if tool.package_icon and (icon := shipped(tool.package_icon)):
            return icon
        if tool.install.flathub and (icon := self.flathub(tool.install.flathub)):
            return icon
        if tool.icon:
            try:
                return ((catalogue.ICONS / (tool.icon + ".svg")).read_bytes(), "image/svg+xml")
            except OSError:
                return None
        return None
