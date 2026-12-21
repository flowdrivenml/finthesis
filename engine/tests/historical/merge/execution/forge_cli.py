"""Exercise the Forge CLI and real merge process with fixture registry operations."""

import json
import shutil
import sys
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

mode, binary_arg, job_arg, config_arg = sys.argv[1:]
binary, job, config = map(Path, (binary_arg, job_arg, config_arg))
root = job.parent


def forge_child():
    import asyncio
    from unittest.mock import AsyncMock, patch

    from forge.cli.main import main
    from forge.historical.merge import service
    from forge.shared.database.migrations import migrate_database
    from forge.shared.database.status import inspect_database

    (root / "forge").mkdir()
    (root / "forge/pyproject.toml").touch()
    (root / "engine").mkdir()
    migrate_database(project_root=root, testing=True)
    identity = inspect_database(project_root=root, testing=True).database_id
    runtime = root / "data/.config/engine/merge.toml"
    runtime.parent.mkdir(parents=True)
    shutil.copyfile(config, runtime)
    document = json.loads(job.read_bytes())
    selected = []
    for entry in document["inputs"]:
        pub = entry["publication"]
        manifest_path = Path(pub["manifest_path"])
        manifest = json.loads(manifest_path.read_bytes())
        primary = Path(entry["path"]).relative_to(manifest_path.parent)
        part = next(item for item in manifest["files"] if item["path"] == str(primary))
        selected.append(
            {
                "database_id": entry["dataset_id"],
                "namespace": "fixture",
                "engine_id": int(pub["engine_dataset_id"]),
                "path": str(manifest_path.parent),
                "primary_file": str(primary),
                "registered_path": entry["path"],
                "manifest_path": str(manifest_path),
                "file_sha256": entry["sha256"],
                "manifest_sha256": pub["manifest_sha256"],
                "start_ns": part["start_timestamp_ns"],
                "end_ns": part["end_timestamp_ns"],
                "stream_id": entry["stream_id"],
                "stream_rank": entry["stream_rank"],
                "content_type": entry["content_type"],
                "memberships": [{"stream_id": entry["stream_id"]}],
            }
        )
    calls = 0

    async def register(_paths, evidence, *, receipt_directory, execution):
        nonlocal calls
        calls += 1
        sole = evidence[0]
        assert execution["registry_id"] == identity
        base = {
            "environment": "testing",
            "publication": "committed",
            "execution": execution,
            "evidence": evidence,
            "registration_receipt": str(receipt_directory / "registration-result.json"),
        }
        if mode == "forge-recover" and calls == 1:
            return {
                **base,
                "registration": "failed",
                "error": "Fixture registry unavailable",
            }
        files = {
            str(Path(sole["path"]) / item["path"]): index
            for index, item in enumerate(sole["manifest"]["files"], 42)
        }
        state = "reused" if calls > 2 else "new"
        states = dict.fromkeys(files, state)
        return {
            **base,
            "registration": "registered",
            "catalogue_dataset_ids": files,
            "file_states": states,
            "publications": {
                sole["path"]: {"publication_id": 1, "file_states": states}
            },
            "counts": {
                "publications": 1,
                "primary_files": len(files),
                "new": len(files) if state == "new" else 0,
                "reused": len(files) if state == "reused" else 0,
            },
        }

    def execute(paths, source, **options):
        return asyncio.run(
            service.execute_async(
                paths,
                source,
                **options,
                standalone=True,
                executable=binary,
                execution_directory=root / "attempt",
            )
        )

    with (
        patch.object(service, "execute", execute),
        patch.object(service, "resolve", return_value=binary),
        patch.object(service, "select_inputs", AsyncMock(return_value=selected)),
        patch.object(service, "register_verified", register),
    ):
        args = ["--project-root", str(root), "merge"]
        run = [*args, "run", str(job), "--testing"]
        if mode == "forge-prepare":
            library = root / "data/.config/workflows/data_engineering/merge"
            library.mkdir(parents=True)
            recipe = library / "fixture.toml"
            recipe.write_text(
                f"dataset_ids = {[entry['database_id'] for entry in selected]}\n"
                f"start_ns = {document['time_range']['start_ns']}\n"
                f"end_ns = {document['time_range']['end_ns']}\n"
            )
            assert main([*args, "list"]) == 0
            assert main([*args, "validate", "fixture"]) == 0
            return main([*args, "prepare", "fixture", "--testing"])
        if mode == "forge-json":
            return main(["--json", *run])
        if mode == "forge-recover":
            assert main(run) == 1
            recovery = [
                *args,
                "register",
                str(root / "attempt/execution-intent.json"),
                "--testing",
            ]
            assert main(recovery) == 0
            assert main(recovery) == 0 and calls == 3
            assert main([*recovery[:-1], "--production"]) == 2 and calls == 3
            return 0
        return main(run)


stdout, stderr = StringIO(), StringIO()
with redirect_stdout(stdout), redirect_stderr(stderr):
    status = forge_child()
after = stdout.getvalue() + stderr.getvalue()
assert status == 0, after
if mode == "forge-prepare":
    assert "ready for submission" in after and "VALID" in after, after
    assert (root / "data/runs").is_dir()
else:
    envelope = json.loads((root / "attempt/engine-result.json").read_bytes())
    assert envelope["kind"] == "merge_result" and envelope["status"] == "complete"
    if mode == "forge-json":
        retained = json.loads(stdout.getvalue())
        assert (
            retained["engine_result"] == envelope and retained["status"] == "complete"
        )
    elif mode == "forge-recover":
        assert (
            "Fixture registry unavailable" in after
            and after.count("Published Output") == 3
        ), after
        assert "submitted_sha256" not in after, after
    else:
        assert after.count("FinThesis") == 1 and "Published Output" in after, after
        assert (
            "Registry file ID" in after
            and "REGISTERED" not in after.upper().split("PHYSICAL VERIFICATION")[0]
        ), after
        assert '"schema_version"' not in after and "MERGE SUMMARY" not in after, after
