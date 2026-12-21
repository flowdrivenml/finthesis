"""Non-privileged workspace and CLI verification for install.sh."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from forge.shared.errors import FinThesisError
from forge.shared.terminal.editor import editor_command
from forge.startup.context import build_context


def workspace(root: Path) -> None:
    context = build_context(project_root=root)
    if context.settings_file is None:
        path = context.paths.settings_file
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w") as temporary:
            temporary.write('[presentation]\neditor = "nvim"\n')
            temporary.flush()
            try:
                os.link(temporary.name, path)
            except FileExistsError:
                pass
        context = build_context(project_root=root)
    editor = editor_command(context.settings.presentation.editor)
    if shutil.which(editor[0]) is None:
        raise FinThesisError(
            "Forge's configured editor is unavailable. Fix PATH or the editor setting "
            "in the existing application configuration."
        )
    context.paths.ensure_application_directories()
    print("  Workspace ready. Forge's editor command resolves on PATH.")


def _owned_launcher(root: Path, link: Path) -> bool:
    """Match only the direct absolute symlinks written by this checkout."""
    return link.is_symlink() and link.readlink() in {
        root / ".install" / group / "bin" / link.name for group in ("runtime", "dev")
    }


def launchers(root: Path, mode: str | None) -> None:
    directory = Path.home() / ".local/bin"
    links = (directory / "ft", directory / "finthesis")
    # Check both destinations before writing either one, including dangling links.
    for link in links:
        if not _owned_launcher(root, link) and (link.is_symlink() or link.exists()):
            raise FinThesisError(
                f"Existing executable {link} belongs to another installation. "
                "Move it yourself or use this checkout's .install environment directly."
            )
    if mode is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    for link in links:
        target = root / ".install" / mode / "bin" / link.name
        if _owned_launcher(root, link):
            if link.readlink() == target:
                continue
            link.unlink()
        # Exclusive creation protects a concurrently created destination.
        link.symlink_to(target)

    # Old installers wrote these same direct links. uv may already have
    # removed their targets during sync, so don't dereference them.
    for name in ("mf", "marketforge"):
        obsolete = directory / name
        if _owned_launcher(root, obsolete):
            obsolete.unlink()


def engine(target: str) -> bool:
    state = json.load(sys.stdin)
    for item in state["targets"]:
        if item["target"] == target and item["status"] == "verified":
            result = subprocess.run(
                [item["path"], "--help"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            return result.returncode == 0 and "--runtime-settings" in result.stdout
    return False


def verify_engines() -> None:
    state = {item["target"]: item["status"] for item in json.load(sys.stdin)["targets"]}
    for target in ("normalize", "merge", "convert"):
        if state.get(target) != "verified":
            raise FinThesisError(f"The {target} installation is no longer verified.")
        print(f"  {target}: verified")


def initialization_record(
    root: Path, purpose: str, identity: str, *, write: bool
) -> bool:
    marker = root / ".install" / f"market-init-{purpose}"
    if not write:
        return (
            marker.is_file()
            and not marker.is_symlink()
            and marker.read_text() == identity
        )
    with tempfile.NamedTemporaryFile(
        dir=marker.parent, mode="w", delete=False
    ) as temporary:
        pending = Path(temporary.name)
        try:
            temporary.write(identity)
            temporary.flush()
            os.fsync(temporary.fileno())
            pending.replace(marker)
        finally:
            pending.unlink(missing_ok=True)
    return True


def initialization() -> str:
    try:
        value = json.load(sys.stdin)
    except ValueError:
        return "Failed (no usable initialization report)"
    state = value.get("status") if isinstance(value, dict) else None
    if isinstance(value, dict) and state != "complete":
        for item in value.get("stages", []):
            stage = item.get("stage")
            status = item.get("status")
            if stage in (
                "directories",
                "migrations",
                "catalogue",
                "historical_metadata",
                "rankings",
            ) and status in ("failed", "partial", "cancelled"):
                print(f"  {stage}: {status}", file=sys.stderr)
        for item in value.get("rankings", []):
            if item.get("policy") in ("turnover", "volume") and item.get("status") in (
                "failed",
                "partial",
                "cancelled",
            ):
                print(f"  {item['policy']} ranking: {item['status']}", file=sys.stderr)
    return (
        state if state in ("complete", "partial", "cancelled", "failed") else "Failed"
    )


def main() -> int:
    action, *arguments = sys.argv[1:]
    try:
        if action == "engine":
            return 0 if engine(arguments[0]) else 1
        if action == "initialization":
            print(initialization())
            return 0
        if action == "engines":
            verify_engines()
            return 0
        root = Path(arguments[0])
        if action == "workspace":
            workspace(root)
        elif action in ("already-initialized", "record-initialization"):
            return (
                0
                if initialization_record(
                    root,
                    arguments[1],
                    arguments[2],
                    write=action == "record-initialization",
                )
                else 1
            )
        else:
            launchers(root, arguments[1] if action == "launchers" else None)
    except FinThesisError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        print(
            "Could not prepare or verify the installer-managed files.", file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
