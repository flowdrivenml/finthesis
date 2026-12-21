"""Check the real Forge normalization CLI against the submitted batch."""

import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path


def forge_child(command, *, machine):
    """Use the real Forge command, supervisor, verification and renderer with a fixture registry."""
    import asyncio
    import shutil
    from unittest.mock import AsyncMock, patch

    from forge.cli.main import main
    from forge.historical.normalization import execution
    from forge.shared.database.migrations import migrate_database

    root = Path(command[command.index("--project-root") + 1])
    batch = Path(command[command.index("--batch") + 1])
    directory = batch.parent
    workspace = directory / "forge-workspace"
    (workspace / "forge").mkdir(parents=True)
    (workspace / "forge/pyproject.toml").touch()
    (workspace / "engine").mkdir()
    migrate_database(project_root=workspace, testing=True)

    async def register(_paths, verified, **_kwargs):
        publication = verified[0]
        primary = str(
            Path(publication["path"]) / publication["manifest"]["files"][0]["path"]
        )
        return {
            "registration": "registered",
            "registration_receipt": str(directory / "registration-result.json"),
            "catalogue_dataset_ids": {primary: 42},
            "publications": {publication["path"]: {"publication_id": 77}},
            "file_states": {primary: "new"},
            "counts": {"publications": 1, "primary_files": 1, "new": 1, "reused": 0},
        }

    historical = directory / "fixture-historical"
    historical.mkdir()
    runtime = Path(command[command.index("--config") + 1])
    shutil.copyfile(runtime, historical / "normalize.toml")
    shutil.copytree(
        root / "data/.config/engine/normalize/profiles", historical / "profiles"
    )

    def run(paths, source, **options):
        document = json.loads(source.read_bytes())
        raw = {str(job["job_id"]): {} for job in document["jobs"]}
        with (
            patch.object(execution, "pin_raw_inputs", AsyncMock(return_value=raw)),
            patch.object(execution, "register_verified", register),
        ):
            return asyncio.run(
                execution.execute_async(
                    paths,
                    source,
                    **options,
                    standalone=True,
                    directory=directory / "forge-execution",
                    historical_root=historical,
                    executable=Path(command[0]),
                )
            )

    with (
        patch("forge.cli.commands.normalization.execute", run),
    ):
        args = [
            "--project-root",
            str(workspace),
            "normalize",
            "run",
            str(batch),
            "--testing",
        ]
        return main(["--json", *args] if machine else args)


mode, *command = sys.argv[1:]
result = (
    Path(command[command.index("--batch") + 1]).parent
    / "forge-execution/engine-result.json"
)
stdout, stderr = StringIO(), StringIO()
with redirect_stdout(stdout), redirect_stderr(stderr):
    status = forge_child(command, machine=mode == "forge-json")
after = stdout.getvalue() + stderr.getvalue()
assert status == 0, after
receipt = json.loads(result.read_bytes())
assert receipt["kind"] == "normalization_result"
assert result.with_name("execution-result.json").is_file()
if mode == "forge-json":
    rendered = json.loads(stdout.getvalue())
    assert rendered["engine_result"] == receipt and rendered["status"] == "complete"
    assert all(Path(path).is_absolute() for path in rendered["catalogue_dataset_ids"])
    assert "\x1b" not in after
else:
    assert after.count("FinThesis") == 1, after
    assert "Published Datasets" in after and "9007199254740995" in after, after
    assert "COMPLETED" in after and "REGISTERED" in after
    assert (
        "PROCESSING SESSION COMPLETE" not in after and '"schema_version"' not in after
    )
