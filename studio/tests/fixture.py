"""Start the real Studio server in the browser test's empty temporary home."""

import asyncio
from contextlib import suppress
from pathlib import Path

from forge.shared.database.migrations import migrate_database
from forge.startup.context import build_context
from forge.studio.server import serve


def run() -> None:
    if not Path.home().name.startswith("finthesis-studio-"):
        raise RuntimeError("Run npm run test:browser in a temporary test home.")
    root = Path.home() / "empty checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    inbox = root / ".recordings"
    inbox.mkdir()
    for name in ("early.csv", "late.csv"):
        (inbox / name).write_text("price,size\n100.01,2\n")
    context = build_context(project_root=root, testing=True)
    migrate_database(project_root=root, testing=True)
    with suppress(KeyboardInterrupt):
        asyncio.run(serve(context, port=None, browser=False))


if __name__ == "__main__":
    run()
