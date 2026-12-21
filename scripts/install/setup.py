"""Non-privileged workspace and CLI verification for install.sh."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

from forge.lab.projects.migration import migrate
from forge.shared.errors import FinThesisError
from forge.shared.terminal.editor import editor_command
from forge.startup.context import build_context


def seed(path: Path, contents: bytes) -> None:
    """Publish a complete file exclusively, preserving user and concurrent writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as temporary:
        temporary.write(contents)
        temporary.flush()
        try:
            os.link(temporary.name, path)
        except FileExistsError:
            pass


def workspace(root: Path) -> None:
    context = build_context(project_root=root)
    if context.settings_file is None:
        seed(context.paths.settings_file, b'[presentation]\neditor = "nvim"\n')
        context = build_context(project_root=root)
    editor = editor_command(context.settings.presentation.editor)
    if shutil.which(editor[0]) is None:
        raise FinThesisError(
            "Forge's configured editor is unavailable. Fix PATH or the editor setting "
            "in the existing application configuration."
        )
    moved = migrate(context.paths.root)
    if moved:
        print(f"  Research migration moved {len(moved)} entries into research/.")
    if (context.paths.root / "workspace").exists():
        print("  Additional files remain under workspace/. Review these manually.")
    context.paths.ensure_application_directories()
    templates = Path(__file__).parent / "runtime"
    # Resolve before creating files to preserve the legacy migration guard.
    for operation in ("normalize", "merge", "convert", "pipeline"):
        target = context.paths.runtime_config(operation)
        if not target.exists():
            template = "publication" if operation in {"merge", "convert"} else operation
            seed(target, (templates / f"{template}.toml").read_bytes())
    for name in ("volume.toml", "turnover.toml"):
        target = context.paths.config_dir / "markets/rankings" / name
        if not target.exists():
            seed(target, (Path(__file__).parent / "rankings" / name).read_bytes())
    print("  Workspace ready. Forge's editor command resolves on PATH.")


def launcher_script(root: Path, mode: str, name: str) -> bytes:
    """An exact template distinguishes our launchers from user edits."""
    return f"""#!/bin/sh
# Managed by the FinThesis installer.
root={shlex.quote(str(root))}
bin="$root/.install/{mode}/bin"
if [ ! -x "$bin/python" ] || [ ! -x "$bin/{name}" ] || [ ! -f "$root/forge/pyproject.toml" ]; then
    echo 'FinThesis installation missing or moved. Rerun ./install.sh from your checkout.' >&2
    exit 1
fi
exec "$bin/{name}" "$@"
""".encode()


def installed_mode(root: Path, launcher: Path) -> str | None:
    """Accept direct links from previous releases and unedited launch scripts."""
    for mode in ("minimal", "runtime", "dev"):
        if launcher.is_symlink():
            if launcher.readlink() == root / ".install" / mode / "bin" / launcher.name:
                return mode
        elif launcher.is_file():
            expected = launcher_script(root, mode, launcher.name)
            if (
                launcher.stat().st_size == len(expected)
                and launcher.read_bytes() == expected
            ):
                return mode
    return None


def launchers(root: Path, mode: str, *, check_only: bool = False) -> None:
    directory = Path.home() / ".local/bin"
    links = (directory / "ft", directory / "finthesis")
    location = root / ".install/launcher-root"
    owner = root
    if location.is_file() and not location.is_symlink():
        previous = Path(location.read_text())
        if (
            previous.is_absolute()
            and not previous.exists()
            and all(installed_mode(previous, link) for link in links)
        ):
            owner = previous
    # Check both destinations before writing either one, including dangling links.
    for link in links:
        installed = installed_mode(owner, link)
        if installed is None and (link.is_symlink() or link.exists()):
            raise FinThesisError(
                f"Existing executable {link} belongs to another installation. "
                "Move it yourself or use this checkout's .install environment directly."
            )
        if mode == "minimal" and installed in {"dev", "runtime"}:
            raise FinThesisError(
                "Keep the existing Studio launchers. Use .install/minimal/bin/ft directly "
                "or run ./install.sh without --minimal."
            )
    if check_only:
        return
    directory.mkdir(parents=True, exist_ok=True)
    for link in links:
        contents = launcher_script(root, mode, link.name)
        if installed_mode(owner, link):
            if (
                not link.is_symlink()
                and link.read_bytes() == contents
                and os.access(link, os.X_OK)
            ):
                continue
            link.unlink()
        # Exclusive creation protects a concurrently created destination.
        with tempfile.NamedTemporaryFile(dir=directory) as file:
            file.write(contents)
            file.flush()
            os.chmod(file.name, 0o755)
            os.link(file.name, link)

    location.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=location.parent, mode="w", delete_on_close=False
    ) as file:
        file.write(str(root))
        file.close()
        Path(file.name).replace(location)

    # Old installers wrote these direct links. uv may already have removed
    # their targets during sync, so don't dereference them.
    for name in ("mf", "marketforge"):
        obsolete = directory / name
        if obsolete.is_symlink() and obsolete.readlink() in {
            root / ".install" / group / "bin" / name for group in ("runtime", "dev")
        }:
            obsolete.unlink()


def verify_engines() -> None:
    state = {item["target"]: item["status"] for item in json.load(sys.stdin)["targets"]}
    for target in ("normalize", "merge", "convert"):
        if state.get(target) != "verified":
            raise FinThesisError(f"The {target} installation is no longer verified.")
        print(f"  {target}: verified")


def main() -> int:
    action, *arguments = sys.argv[1:]
    try:
        if action == "engines":
            verify_engines()
            return 0
        root = Path(arguments[0])
        if action == "workspace":
            workspace(root)
        elif action in {"launchers", "check-launchers"} and arguments[1] in {
            "runtime",
            "dev",
            "minimal",
        }:
            launchers(root, arguments[1], check_only=action == "check-launchers")
        else:
            raise FinThesisError("Unknown installer action or profile.")
    except FinThesisError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError):
        print(
            "Could not prepare or verify the installer-managed files.", file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
