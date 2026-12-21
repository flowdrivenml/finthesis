"""Initialize and verify the workspace SQLite registry before market setup."""

import subprocess
import sys
from pathlib import Path

from forge.shared.database.status import DatabaseStatus, inspect_database
from forge.shared.errors import MarketForgeError


def preflight(root: Path, testing: bool, *, ready: bool = False) -> DatabaseStatus:
    state = inspect_database(project_root=root, testing=testing)
    if state.initialized and (not state.applied or state.missing_schemas):
        raise MarketForgeError("The selected registry is missing applied schema state.")
    if ready and (not state.initialized or state.pending or state.missing_schemas):
        raise MarketForgeError(
            "The selected registry is not fully initialized. Review database status."
        )

    return state


def registry_identity(state: DatabaseStatus) -> str:
    assert state.database_id is not None and state.applied
    return f"{state.database_id}:{state.applied[-1]}"


def registry_command(
    action: str, root: Path, testing: bool, arguments: list[str]
) -> int:
    flag = "--testing" if testing else "--production"
    command = [arguments[0], "--project-root", str(root)]
    if action == "migrate":
        state = preflight(root, testing)
        result = subprocess.run(
            [*command, "database", "migrate", flag], stdout=sys.stderr, check=False
        )
        if result.returncode:
            return result.returncode
        verified = preflight(root, testing, ready=True)
        if state.initialized and verified.database_id != state.database_id:
            raise MarketForgeError("The database identity changed during migration.")
        print(registry_identity(verified))
        return 0

    if registry_identity(preflight(root, testing, ready=True)) != arguments[1]:
        raise MarketForgeError(
            "The selected database changed since installation verification."
        )
    return subprocess.run(
        [*command, "--json", "init", flag, "--silent"], check=False
    ).returncode


def main() -> int:
    action, path, purpose, *arguments = sys.argv[1:]
    if purpose not in ("testing", "production") or action not in (
        "migrate",
        "initialize",
    ):
        raise ValueError("Invalid SQLite installation request")
    try:
        return registry_command(action, Path(path), purpose == "testing", arguments)
    except (OSError, MarketForgeError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
