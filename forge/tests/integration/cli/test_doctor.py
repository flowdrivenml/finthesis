"""Doctor CLI verification."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from rich.cells import cell_len

from forge.cli.main import main
from forge.historical.engine.managed import TARGETS, checksum
from forge.startup import diagnostics


@pytest.fixture
def ready_workspace(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (workspace / "data").mkdir()
    (workspace / ".bin").mkdir()
    sources: dict[str, object] = {}
    for name, target in TARGETS.items():
        path = workspace / ".bin" / target.installed_filename
        path.write_text("Fixture binary. Doctor must never execute it.")
        path.chmod(0o700)
        sources[name] = {
            "sha256": checksum(path),
            "smoke": {"exit_code": 0, "output": target.smoke_expected},
        }
    (workspace / ".bin/manifest.json").write_text(
        json.dumps({"schema_version": 1, "targets": sources})
    )
    monkeypatch.setattr(
        diagnostics.os,
        "statvfs",
        MagicMock(return_value=SimpleNamespace(f_bavail=2**24, f_frsize=4096, f_flag=0)),
    )
    monkeypatch.setattr(diagnostics.os, "access", MagicMock(return_value=True))
    return workspace


def payload(
    path: Path, capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, dict[str, Any]]:
    exit_code = main(["--project-root", str(path), "--json", "doctor", *args])
    captured = capsys.readouterr()
    assert not captured.err and "\x1b" not in captured.out
    assert "must-not-appear" not in captured.out
    report: dict[str, Any] = json.loads(captured.out)
    return exit_code, report


def statuses(report: dict[str, Any]) -> dict[str, str]:
    return {check["id"]: check["status"] for check in report["checks"]}


@pytest.mark.parametrize(
    ("selection", "testing"), [((), False), (("--production",), False), (("--testing",), True)]
)
def test_healthy_environment_and_legacy_json(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    selection: tuple[str, ...],
    testing: bool,
) -> None:
    before = set(ready_workspace.rglob("*"))
    code, report = payload(ready_workspace, capsys, *selection)
    assert code == 0
    purpose = "testing" if testing else "production"
    assert report["environment"] == purpose
    assert report["readiness"] == "ready"
    assert report["summary"]["passed"] == len(report["checks"])
    assert report["python_ready"]
    assert report["storage_writable"]
    assert report["engine_readiness"]["targets"]
    assert before == set(ready_workspace.rglob("*"))


def test_invalid_path_and_invalid_configuration_are_reported(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = ready_workspace / "data/.config/forge/finthesis.toml"
    config.parent.mkdir(parents=True)
    config.write_text('version = 99\nunknown = "must-not-appear"\n')
    code, report = payload(ready_workspace, capsys)
    checks = statuses(report)
    assert code == 1
    assert checks["environment.config"] == "failed"
    assert checks["engine.merge"] == "passed"
    assert checks["storage.root"] == "unknown"


def test_invalid_workspace_still_checks_python_and_storage(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    destination = tmp_path / "absent"
    code, report = payload(destination, capsys)
    assert code == 1
    assert statuses(report)["environment.workspace"] == "failed"
    assert not [name for name in statuses(report) if name.startswith("database")]
    assert not destination.exists()


def test_missing_engines_and_recorded_smoke_failure_preserve_storage_checks(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = ready_workspace / ".bin/manifest.json"
    metadata = json.loads(manifest.read_text())
    metadata["targets"]["merge"]["smoke"]["exit_code"] = 1
    manifest.write_text(json.dumps(metadata))
    for target in ("normalize", "convert"):
        (ready_workspace / ".bin" / TARGETS[target].installed_filename).unlink()
    code, report = payload(ready_workspace, capsys)
    assert code == 1
    assert all(statuses(report)[f"engine.{target}"] == "failed" for target in TARGETS)
    assert statuses(report)["storage.root"] == "passed"
    assert "Recorded smoke check incompatible" in json.dumps(report)


@pytest.mark.parametrize(
    ("condition", "expected", "required_status"),
    [
        ("missing", "indeterminate", "unknown"),
        ("readonly", "not_ready", "failed"),
        ("low", "ready_with_warnings", "passed"),
    ],
)
def test_read_only_storage(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    condition: str,
    expected: str,
    required_status: str,
) -> None:
    if condition == "missing":
        (ready_workspace / "data").rmdir()
    if condition in {"low", "readonly"}:
        monkeypatch.setattr(
            diagnostics.os,
            "statvfs",
            MagicMock(
                return_value=SimpleNamespace(
                    f_bavail=1024, f_frsize=4096, f_flag=1 if condition == "readonly" else 0
                )
            ),
        )
    code, report = payload(ready_workspace, capsys)
    assert report["readiness"] == expected
    assert code == int(expected in {"indeterminate", "not_ready"})
    assert statuses(report)["storage.root"] == required_status
    if condition == "missing":
        assert report["storage_writable"] is None
        assert report["storage_parent"] == str(ready_workspace)
        assert not (ready_workspace / "data").exists()
    if condition == "low":
        assert statuses(report)["storage.capacity"] == "warning"


def test_unsupported_python_remains_a_required_failure(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        diagnostics, "sys", SimpleNamespace(version="3.11.0", version_info=(3, 11, 0))
    )
    code, report = payload(ready_workspace, capsys)
    assert code == 1 and not report["python_ready"]
    assert statuses(report)["environment.python"] == "failed"


@pytest.mark.parametrize("width", [80, 120, 160])
@pytest.mark.parametrize("scenario", ["healthy", "broken"])
def test_terminal_readiness_matches_json(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scenario: str,
    width: int,
) -> None:
    monkeypatch.setenv("COLUMNS", str(width))
    if scenario == "broken":
        (ready_workspace / ".bin" / TARGETS["merge"].installed_filename).unlink()
    code, report = payload(ready_workspace, capsys)
    assert main(["--project-root", str(ready_workspace), "doctor"]) == code
    output = capsys.readouterr().out
    assert "FinThesis · Doctor" in output and "PRODUCTION" in output
    assert "Status: " + report["readiness"].replace("_", " ").upper() in output
    assert "must-not-appear" not in output and '"checks"' not in output
    assert all(cell_len(line) <= width for line in output.splitlines())
    if scenario == "healthy":
        assert "Next steps" not in output
        assert len(output.splitlines()) <= 15
    else:
        assert "Next steps" in output and "engine build merge" in " ".join(output.split())


def test_color_marks_warnings_and_failures(
    ready_workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        diagnostics.os,
        "statvfs",
        MagicMock(return_value=SimpleNamespace(f_bavail=1024, f_frsize=4096, f_flag=0)),
    )
    (ready_workspace / ".bin" / TARGETS["merge"].installed_filename).unlink()
    config = ready_workspace / "color.toml"
    config.write_text('[presentation]\ncolor = "always"\n')
    output = io.StringIO()
    monkeypatch.setattr("sys.stdout", output)
    assert main(["--project-root", str(ready_workspace), "--config", str(config), "doctor"]) == 1
    assert "\x1b[38;2;224;175;104m" in output.getvalue()
    assert "\x1b[38;2;247;118;142m" in output.getvalue()


def test_help_and_conflicting_database_flags_exit_before_checks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit, match="0"):
        main(["doctor", "--help"])
    assert "FinThesis · Doctor" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="2"):
        main(["doctor", "--production", "--testing"])
    assert "not allowed with argument" in capsys.readouterr().err
