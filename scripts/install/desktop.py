"""Opt-in Linux desktop entry for FinThesis Studio."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def entry(root: Path, environment: str) -> str:
    launcher = Path.home() / ".local/bin/ft"
    icon = root / "docs/content/assets/branding/mark.svg"
    if environment not in ("testing", "production"):
        raise ValueError("Invalid registry environment.")
    if any(char in str(launcher) + str(root) for char in '\n\r\t"\\$' + chr(96) + "%"):
        raise ValueError("Unsupported path characters for a desktop entry.")
    return (
        "[Desktop Entry]\nType=Application\nName=FinThesis Studio\n"
        f'Exec="{launcher}" --project-root "{root}" studio --{environment}\n'
        f"Icon={icon}\nTerminal=false\nCategories=Science;\n"
    )


def configure(
    root: Path, environment: str, *, remove: bool, repair: bool = False
) -> None:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not base.is_absolute():
        raise ValueError("Set XDG_DATA_HOME to an absolute path.")
    target = base / "applications/finthesis-studio.desktop"
    if target.is_symlink() or target.exists():
        owners = [root]
        location = root / ".install/launcher-root"
        if location.is_file() and not location.is_symlink():
            previous = Path(location.read_text())
            if previous.is_absolute() and not previous.exists():
                owners.append(previous)
        contents = (
            target.read_text() if not target.is_symlink() and target.is_file() else None
        )
        known = {
            entry(owner, purpose): purpose
            for owner in owners
            for purpose in ("testing", "production")
        }
        if contents is None or contents not in known:
            if repair:
                return
            raise ValueError(
                f"Unmanaged or edited desktop launcher at {target}. Preserve it before setup."
            )
        if repair:
            environment = known[contents]
    elif repair:
        return
    if remove:
        target.unlink(missing_ok=True)
        print("FinThesis Studio menu entry removed.")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", delete=False) as file:
        pending = Path(file.name)
        try:
            file.write(entry(root, environment))
            file.close()
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
    print("FinThesis Studio menu entry installed.")


if __name__ == "__main__":
    try:
        configure(
            Path(sys.argv[1]),
            sys.argv[2],
            remove=sys.argv[3] == "--remove-desktop",
            repair=sys.argv[3] == "--repair-desktop",
        )
    except (OSError, ValueError) as error:
        sys.exit(str(error))
