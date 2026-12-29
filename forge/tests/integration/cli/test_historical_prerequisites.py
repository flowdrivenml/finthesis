"""Fresh, scoped Bybit Quick Start with real managed Engines, SQLite and fixture HTTP."""

import gzip
import io
import json
import os
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from forge.historical.engine.managed import resolve
from forge.shared.database import connection as registry_paths
from forge.shared.database.migrations import migrate_database
from forge.shared.paths import ProjectPaths

pytestmark = [pytest.mark.integration, pytest.mark.database]


def setup(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if os.getenv("FINTHESIS_TEST_PIPELINE") != "1":
        pytest.skip("Set FINTHESIS_TEST_PIPELINE=1 for managed Engines.")
    root = ProjectPaths.resolve()

    def isolated_directory(root: Path | None) -> Path:
        return workspace / "data/database"

    monkeypatch.setattr(registry_paths, "registry_directory", isolated_directory)
    for testing in (True, False):
        migrate_database(project_root=workspace, testing=testing)
    config = workspace / "data/.config"
    library = Path("data/.config/workflows/data_engineering/pipeline/bybit_quickstart.toml")
    (workspace / library).parent.mkdir(parents=True)
    shutil.copyfile(root.root / library, workspace / library)
    engine = config / "engine"
    shutil.copytree(root.engine_config_dir / "normalize", engine / "normalize")
    for name in ("pipeline", "normalize", "merge"):
        source = ("publication" if name == "merge" else name) + ".toml"
        shutil.copyfile(root.root / "scripts/install/runtime" / source, engine / f"{name}.toml")
    binaries = workspace / ".bin"
    binaries.mkdir()
    for target in ("normalize", "merge"):
        shutil.copy2(resolve(root, target), binaries)
    shutil.copy2(root.bin_dir / "manifest.json", binaries)
    settings = config / "forge/finthesis.toml"
    settings.parent.mkdir()
    settings.write_text(f"[storage]\ndata_root={json.dumps(str(workspace / 'output'))}\n")


def archives() -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for day in range(27, 30):
        start = datetime(2026, 10, day, 12, tzinfo=UTC)
        stamp = int(start.timestamp())
        date = start.date().isoformat()
        result[f"BTCUSDT{date}.csv.gz"] = gzip.compress(
            (
                "timestamp,symbol,side,size,price,tickDirection,trdMatchID,grossValue,homeNotional,foreignNotional,RPI\n"
                f"{stamp}.002,BTCUSDT,Buy,1,100,PlusTick,{day},1,1,100,0\n"
            ).encode()
        )
        depth = io.BytesIO()
        with zipfile.ZipFile(depth, "w") as archive:
            snapshot = {
                "topic": "orderbook.200.BTCUSDT",
                "type": "snapshot",
                "ts": stamp * 1000 + 1,
                "cts": stamp * 1000,
                "data": {
                    "s": "BTCUSDT",
                    "b": [["99", "1"]],
                    "a": [["101", "1"]],
                    "u": day,
                    "seq": day,
                },
            }
            archive.writestr(f"{date}_BTCUSDT_ob200.data", json.dumps(snapshot) + "\n")
        result[f"{date}_BTCUSDT_ob200.data.zip"] = depth.getvalue()
    return result


@pytest.mark.asyncio
async def test_offline_prevents_provider_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from forge.shared.config.models import HttpSettings
    from forge.shared.http.configured import OfflineError, open_configured_http_client

    monkeypatch.setenv("FINTHESIS_OFFLINE", "1")
    async with open_configured_http_client(HttpSettings()) as client:
        with pytest.raises(OfflineError, match="FINTHESIS_OFFLINE"):
            await client.get("https://invalid.invalid/")
