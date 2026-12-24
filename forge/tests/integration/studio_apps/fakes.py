"""A private home, fake XDG folders and fake programs. Nothing real is started."""

import sys
from pathlib import Path

import pytest

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"/>'


class Machine:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.home = root / "home"
        self.bin = root / "bin"
        self.system = root / "usr-share"
        self.flatpak = root / "flatpak-share"
        self.user = self.home / ".local/share"
        for folder in (self.home, self.bin, self.system, self.flatpak, self.user):
            folder.mkdir(parents=True, exist_ok=True)
        for key, value in {
            "HOME": str(self.home),
            "PATH": str(self.bin),
            "XDG_DATA_HOME": str(self.user),
            "XDG_DATA_DIRS": str(self.system),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "FINTHESIS_FLATPAK_SYSTEM": str(self.flatpak),
            "FINTHESIS_SNAP_SHARE": str(root / "snap"),
            "UV_TOOL_BIN_DIR": str(self.home / ".local/bin"),
            "XDG_CURRENT_DESKTOP": "KDE",
            "DISPLAY": ":99",
        }.items():
            monkeypatch.setenv(key, value)

    def program(self, name: str, body: str = "") -> Path:
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)
        return path

    def desktop(self, folder: Path, identity: str, **values: str) -> None:
        fields = {
            "Type": "Application",
            "Name": identity,
            "Exec": "/bin/true %U",
            "Categories": "Development;",
        } | values
        path = folder / "applications" / f"{identity}.desktop"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[Desktop Entry]\n" + "".join(f"{k}={v}\n" for k, v in fields.items()))

    def icon(self, folder: Path, name: str, data: bytes, size: str = "48x48") -> Path:
        path = folder / "icons/hicolor" / size / "apps" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path
