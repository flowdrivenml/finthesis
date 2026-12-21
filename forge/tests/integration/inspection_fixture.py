"""Publish the maintained inspection fixture once, separate from exchange data."""

import json
from pathlib import Path
from tempfile import mkdtemp
from typing import Any

from docs.content.examples.notebooks import dataset_fixtures

from forge.datasets.registration import prepare_publication, register_files
from forge.historical.archives.storage.files import disk
from forge.historical.engine.managed import checksum
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.tests.registration_oracle import merged_file_memberships, registration_fixture

NAMESPACE = "finthesis:synthetic:inspection:v1"


def _build(parent: Path) -> dict[str, Any]:
    parent.mkdir(parents=True, exist_ok=True)
    if parent.resolve() != parent:
        raise ValueError("Synthetic data requires a dedicated local directory.")
    directory = Path(mkdtemp(prefix="inspection-", dir=parent))
    dataset_fixtures.build(directory)
    root = directory / "datasets/merged/501"
    path = root / "manifest.json"
    manifest = json.loads(path.read_bytes())
    return {
        "instrument_namespace": NAMESPACE,
        "engine_dataset_id": str(manifest["job_id"]),
        "path": str(root),
        "operation": "merge",
        "content_type": manifest["mode"],
        "manifest": manifest,
        "manifest_path": str(path),
        "manifest_sha256": checksum(path),
        "resolved_job": {"job_id": manifest["job_id"]},
        "inventory_sha256": {
            item["path"]: checksum(root / item["path"]) for item in manifest["files"]
        },
        "file_memberships": merged_file_memberships(root, manifest, []),
    }


async def starter(paths: ProjectPaths) -> int:
    with WorkspaceOwnership(paths):
        async with database_connection(database_dsn(paths.root)) as connection:
            existing = await (
                await connection.execute(
                    "SELECT id FROM historical_dataset_publications WHERE instrument_namespace=? AND engine_dataset_id='501' AND operation='merge'",
                    (NAMESPACE,),
                )
            ).fetchone()
            if existing:
                return int(existing[0])
            evidence = await disk(_build, paths.data_root / "synthetic")
            prepared = prepare_publication(registration_fixture(evidence))
            async with connection.transaction():
                return int((await register_files(connection, prepared))["publication_id"])
