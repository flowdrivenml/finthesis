"""Finding installed apps and serving their icons."""

import shutil
import struct
import sys
import zlib
from pathlib import Path

import httpx
import pytest

from forge.studio.apps import catalogue, desktop_files, discovery, icons
from forge.studio.apps.routes import Apps

from .fakes import PNG, SVG, Machine

pytestmark = pytest.mark.integration


def test_the_recommended_list_is_complete() -> None:
    listed = catalogue.load().tools
    assert len({t.id for t in listed}) == len(listed)
    assert {g.id for g in catalogue.load().goals} == {t.goal for t in listed}
    for tool in listed:
        assert tool.label and tool.license and tool.verified, tool.id
        # The desktop's own terminal has no website of its own.
        assert tool.website.startswith("https://") or tool.id == "terminal", tool.id
        assert not tool.icon or (catalogue.ICONS / f"{tool.icon}.svg").is_file(), tool.id
    # Every app Studio could open before is still listed.
    assert {
        "marimo", "jupyterlab", "mlflow", "optuna", "vscode", "cursor", "neovim", "terminal",
        "ghostty", "konsole", "tmux", "lazygit", "duckdb", "quarto", "typst",
    } <= {t.id for t in listed}  # fmt: skip


def test_desktop_entry_rules(machine: Machine) -> None:
    machine.desktop(machine.system, "plain")
    machine.desktop(machine.system, "hidden", Hidden="true")
    machine.desktop(machine.system, "quiet", NoDisplay="true")
    machine.desktop(machine.system, "gone", TryExec="not-a-program")
    machine.desktop(machine.system, "gnome", OnlyShowIn="GNOME;")
    machine.desktop(machine.system, "kde", OnlyShowIn="KDE;")
    machine.desktop(machine.system, "not-here", NotShowIn="KDE;")
    machine.desktop(machine.system, "link", Type="Link")
    machine.desktop(machine.system, "no-exec", Exec="")
    machine.desktop(machine.system, "badly-quoted", Exec='"unclosed')
    broken = machine.system / "applications/broken.desktop"
    broken.write_bytes(b"\xff\xfe\x00 not a desktop file")
    # The user's own file wins, also when it hides the system's app.
    machine.desktop(machine.system, "mine", Name="System")
    machine.desktop(machine.user, "mine", Name="Own")
    machine.desktop(machine.system, "removed")
    machine.desktop(machine.user, "removed", Hidden="true")
    found = desktop_files.scan()
    assert set(found) == {"plain", "kde", "mine"}
    assert found["mine"].name == "Own"
    assert found["plain"].command == ("/bin/true",)


def test_flatpak_duplicates_and_unwanted_apps(machine: Machine) -> None:
    machine.program("code")
    machine.desktop(machine.system, "code", Name="VS Code")
    machine.desktop(
        machine.flatpak,
        "com.visualstudio.code",
        Exec="/usr/bin/flatpak run --command=code --file-forwarding com.visualstudio.code @@u %U @@",
    )
    machine.desktop(machine.flatpak, "org.zotero.Zotero", Categories="Office;")
    machine.desktop(machine.system, "other-ide", Name="Other IDE")
    # A distribution's own file name for the same program.
    machine.desktop(machine.system, "com.microsoft.Other", Exec=f"{machine.bin}/code %F")
    # A library in Studio's Python is not an installed app.
    machine.desktop(machine.system, "a-game", Categories="Game;Science;")
    machine.desktop(machine.system, "panel", Categories="Settings;Development;")
    machine.desktop(machine.system, "private-diary", Categories="Office;")
    result = discovery.scan()
    assert result.tools["vscode"].entry and result.tools["vscode"].program
    assert result.tools["zotero"].installed
    assert set(result.others) == {"app.other-ide"}
    assert not result.tools["duckdb"].installed
    flatpak = desktop_files.scan()["com.visualstudio.code"].command
    assert "%U" not in flatpak and "@@u" not in flatpak and "--file-forwarding" not in flatpak


def test_snap_apps_stay_apart(machine: Machine) -> None:
    snap = machine.program("snap")
    for name in ("nvtop", "other-ide"):
        (machine.bin / name).symlink_to(snap)
    machine.desktop(machine.system, "other-ide", Exec=f"{machine.bin}/other-ide")
    result = discovery.scan()
    assert result.tools["nvtop"].installed
    assert set(result.others) == {"app.other-ide"}


def test_finding_never_starts_anything(machine: Machine, tmp_path: Path) -> None:
    record = tmp_path / "started"
    machine.program("code", f"open({str(record)!r}, 'w').close()\n")
    machine.desktop(machine.system, "code", TryExec="code", Exec="code %F")
    assert discovery.scan().tools["vscode"].installed
    assert not record.exists()


def test_python_packages_are_read_from_an_environment(tmp_path: Path) -> None:
    info = tmp_path / "env/lib/python3.13/site-packages/Duck_DB-9.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: Duck_DB\nVersion: 9.0\n")
    assert discovery.environment_packages(tmp_path / "env/bin/python") == {"duck-db": "9.0"}


def test_icon_files(machine: Machine, tmp_path: Path) -> None:
    index = lambda: icons.ThemeIndex()  # noqa: E731
    machine.icon(machine.system, "png.png", PNG)
    machine.icon(machine.system, "svg.svg", SVG, "scalable")
    machine.icon(machine.system, "huge.png", PNG + b"0" * icons.LIMIT)
    machine.icon(machine.system, "fake.png", b"<script>alert(1)</script>")
    machine.icon(machine.system, "page.svg", b"<html><script>alert(1)</script></html>")
    machine.icon(machine.system, "old.xpm", b"/* XPM */")
    outside = tmp_path / "secret.png"
    outside.write_bytes(PNG)
    (machine.system / "icons/hicolor/48x48/apps/escape.png").symlink_to(outside)
    assert index().find("png") == (PNG, "image/png")
    assert index().find("svg") == (SVG, "image/svg+xml")
    for name in ("huge", "fake", "page", "old", "escape", "missing", "../../secret", ""):
        assert index().find(name) is None, name
    assert index().find(str(outside)) is None
    assert index().find(str(machine.system / "icons/hicolor/48x48/apps/png.png"))


@pytest.mark.anyio
async def test_icon_order_and_requests(
    machine: Machine, apps: Apps, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine.program("duckdb")
    machine.desktop(machine.system, "other-ide", Icon="ide")
    machine.icon(machine.system, "ide.png", PNG)
    other = await client.get("/apps/icon/app.other-ide")
    assert other.content == PNG and other.headers["content-type"] == "image/png"
    # No icon on the computer and no network: the bundled brand mark.
    mark = await client.get("/apps/icon/duckdb")
    assert mark.headers["content-type"] == "image/svg+xml"
    # Nothing at all: the page draws a symbol.
    assert (await client.get("/apps/icon/perf")).status_code == 404
    assert (await client.get("/apps/icon/nothing-like-this")).status_code == 404
    for unsafe in ("..%2F..%2Fetc%2Fpasswd", "a%20b", "$(id)"):
        assert (await client.get("/apps/icon/" + unsafe)).status_code in (404, 422), unsafe
    # Flathub's picture comes before the bundled mark, and is kept for offline use.
    asked: list[str] = []

    def picture(url: str, **_: object) -> httpx.Response:
        asked.append(url)
        return httpx.Response(200, content=PNG)

    monkeypatch.setattr(httpx, "get", picture)
    apps._icons = None  # pyright: ignore[reportPrivateUsage]
    assert (await client.get("/apps/icon/zotero")).content == PNG
    assert (await client.get("/apps/icon/zotero")).content == PNG
    assert asked == [icons.FLATHUB_ICONS + "org.zotero.Zotero.png"]


def test_favicons_become_png(tmp_path: Path) -> None:
    pixel = bytes((1, 2, 3, 255))  # blue, green, red, alpha
    bitmap = struct.pack("<IiiHHI", 40, 1, 2, 1, 32, 0) + b"\0" * 20 + pixel
    ico = struct.pack("<HHH", 0, 1, 1) + struct.pack(
        "<BBBBHHII", 1, 1, 0, 0, 1, 32, len(bitmap), 22
    )
    png = icons.from_ico(ico + bitmap)
    assert png and png.startswith(icons.PNG)
    start = png.index(b"IDAT") + 4
    assert zlib.decompressobj().decompress(png[start:]) == bytes((0, 3, 2, 1, 255))
    for broken in (b"", b"\0\0\1\0", ico, ico + bitmap[:8], b"not an icon at all"):
        assert icons.from_ico(broken) is None
    # The notebook tools installed beside Studio bring their own logos.
    for name in ("marimo", "jupyterlab", "optuna"):
        source = catalogue.tool(name).package_icon  # pyright: ignore[reportOptionalMemberAccess]
        assert source and icons.shipped(source), name


def test_a_program_in_the_project_environment(machine: Machine, tmp_path: Path) -> None:
    found = discovery.scan().tools["visidata"]
    program = tmp_path / "env/bin/vd"
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    python = tmp_path / "env/bin/python"
    assert discovery.in_environment(found, python).program == str(program)
    assert not discovery.in_environment(found, Path(sys.executable)).program


@pytest.mark.anyio
async def test_listing(machine: Machine, client: httpx.AsyncClient) -> None:
    machine.program("code")
    found = {a["id"]: a for a in (await client.get("/apps")).json()["apps"]}
    assert found["vscode"]["action"] == "open" and found["marimo"]["action"] == "open"
    assert found["zed"]["action"] == "install" and found["quarto"]["action"] == "website"
    # Not offered to someone without them.
    assert "claude-code" not in found and "codex" not in found
    machine.program("claude")
    assert shutil.which("claude")
    again = (await client.post("/apps/refresh")).json()["apps"]
    assert next(a for a in again if a["id"] == "claude-code")["installed"]
