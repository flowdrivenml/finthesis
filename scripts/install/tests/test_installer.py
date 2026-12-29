"""Installer tests with mocked native tools and isolated SQLite."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.install import builds, desktop, setup

from forge.shared.errors import FinThesisError

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts/install"
USER_CONFIG = Path("data/.config/custom")


def bash(source: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", "set -Eeuo pipefail\n" + source, "fixture", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def available_editor(command: str) -> str:
    return "/fixture/editor"


def executable(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body + "\n")
    path.chmod(0o755)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "checkout with spaces"
    (root / "forge").mkdir(parents=True)
    (root / "forge/pyproject.toml").touch()
    (root / "engine").mkdir()
    return root


@pytest.mark.parametrize(
    ("arguments", "expected", "code"),
    [
        (["--dry-run"], "Environment: production", 0),
        (
            ["--dev", "--dry-run", "--skip-market-init"],
            "Environment: testing",
            0,
        ),
        (["--help"], "Usage:", 0),
        (["--dev", "--minimal"], "cannot be combined", 1),
        (["--minimal", "--dev"], "cannot be combined", 1),
        (["--minimal", "--dry-run"], "Mode: minimal", 0),
        (["--unknown"], "Unknown option", 1),
        (["--minimal", "--desktop"], "requires Studio", 1),
        (["--init-markets", "--dry-run"], "Instruments keeps the list", 0),
        (["--no-launch", "--dry-run"], "Dry run complete", 0),
    ],
)
def test_arguments_and_nonmutating_commands(
    workspace: Path, arguments: list[str], expected: str, code: int
) -> None:
    shutil.copy(ROOT / "install.sh", workspace)
    shutil.copytree(SCRIPTS, workspace / "scripts/install")
    before = sorted(workspace.rglob("*"))
    result = subprocess.run(
        [str(workspace / "install.sh"), *arguments],
        cwd=workspace.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == code
    assert expected in result.stdout + result.stderr
    assert before == sorted(workspace.rglob("*"))
    if "--dry-run" in arguments:
        assert "managed normalize/merge/convert" in result.stdout
    assert "registry" not in result.stdout.lower()


@pytest.mark.parametrize(
    ("os_name", "architecture", "message", "code"),
    [
        ("Linux", "aarch64", "APT", 0),
        ("Darwin", "arm64", "Homebrew", 0),
        ("Darwin", "x86_64", "Homebrew", 0),
        ("FreeBSD", "x86_64", "Unsupported platform", 1),
        ("Darwin", "powerpc", "Unsupported CPU", 1),
    ],
)
def test_platform_selection(
    tmp_path: Path, os_name: str, architecture: str, message: str, code: int
) -> None:
    executable(
        tmp_path / "uname",
        f'if [[ "$1" == -s ]]; then echo {os_name}; else echo {architecture}; fi',
    )
    result = bash(
        'PATH="$1:$PATH" "$2" --dry-run', str(tmp_path), str(ROOT / "install.sh")
    )
    assert result.returncode == code
    assert message in result.stdout + result.stderr


def test_linux_refuses_unsupported_distribution_or_missing_apt(tmp_path: Path) -> None:
    release = tmp_path / "os-release"
    release.write_text("ID=arch\n")
    source = 'source "$1/common.sh"; source "$1/linux.sh"; have() { return 1; }; detect_linux "$2"'
    result = bash(source, str(SCRIPTS), str(release))
    assert "unsupported" in result.stderr
    release.write_text('ID="debian"\n')
    result = bash(source, str(SCRIPTS), str(release))
    assert "Cannot find apt-get" in result.stderr


@pytest.mark.parametrize(
    ("platform", "manager"), [("linux", "apt-get"), ("macos", "brew")]
)
@pytest.mark.parametrize("installed", [True, False])
def test_native_dependencies_preserve_neovim(
    platform: str, manager: str, installed: bool
) -> None:
    result = bash(
        """
        source "$1/common.sh"; source "$1/$2.sh"
        mode=dev
        installed=$3
        have() { [[ "$1" != nvim || "$installed" == true ]]; }
        xcode-select() { :; }
        sudo() { printf '%s\\n' "$*"; }
        brew() { printf 'brew %s\\n' "$*"; }
        native_dependencies
        """,
        str(SCRIPTS),
        platform,
        str(installed).lower(),
    )
    assert result.returncode == 0
    assert ("install" in result.stdout) is not installed
    if not installed:
        assert manager in result.stdout and "neovim" in result.stdout


@pytest.mark.parametrize("installed", [False, True])
def test_tool_bootstrap_only_when_missing(tmp_path: Path, installed: bool) -> None:
    for tool, version in (
        ("cargo", "cargo 1.94.0"),
        ("rustc", "rustc 1.94.0"),
        ("uv", "uv 0.13.0"),
    ):
        executable(tmp_path / tool, f'echo "{version} (fixture)"')
    result = bash(
        """
        source "$1/common.sh"
        export PATH="$2:$PATH"
        mode=runtime
        installed=$3
        have() {
            [[ "$installed" == true || "$1" == "$available_uv" || "$available_rust" == true ]]
        }
        available_uv=
        available_rust=false
        bootstrap() {
            printf 'bootstrapped %s\\n' "$1"
            if [[ "$1" == *uv* ]]; then available_uv=uv; else available_rust=true; fi
        }
        ensure_uv
        ensure_rust
        """,
        str(SCRIPTS),
        str(tmp_path),
        str(installed).lower(),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("bootstrapped") == (0 if installed else 2)


@pytest.mark.parametrize("python_found", [True, False])
@pytest.mark.parametrize("mode", ["runtime", "minimal", "dev"])
def test_python_resolution_and_locked_sync(
    tmp_path: Path, python_found: bool, mode: str
) -> None:
    executable(tmp_path / "python", "exit 0")
    executable(tmp_path / "ft", 'echo "finthesis 0.1.0"')
    result = bash(
        """
        source "$1/common.sh"
        fixture=$2; root="$fixture/workspace with spaces"; mode=$4
        found=$3
        uv() {
            case "$*" in
                "python find >=3.12") if [[ $found == true || -f "$fixture/installed" ]]; then echo "$fixture/python"; else return 1; fi ;;
                "python install 3.13") touch "$fixture/installed" ;;
                "python find --managed-python 3.13") [[ -f "$fixture/installed" ]] && echo "$fixture/python" ;;
                sync*) printf '%s\\n' "$*"; mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"; for name in ft finthesis python jupyter ruff pyright; do cp "$fixture/ft" "$UV_PROJECT_ENVIRONMENT/bin/$name"; done ;;
            esac
        }
        install_forge
        """,
        str(SCRIPTS),
        str(tmp_path),
        str(python_found).lower(),
        mode,
    )
    assert result.returncode == 0, result.stderr
    assert ("--group studio" in result.stdout) == (mode != "minimal")
    assert ("--group dev" in result.stdout) == (mode == "dev")
    assert "--locked" in result.stdout
    assert "--no-default-groups" in result.stdout
    assert (tmp_path / "installed").exists() is not python_found


def test_workspace_migrates_research(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", available_editor)
    monkeypatch.setenv("HOME", str(workspace.parent / "home"))
    old = workspace / "workspace/research/analysis"
    old.mkdir(parents=True)
    descriptor = (
        b'schema_version = 1\n[project]\nname = "analysis"\n'
        b'id = "3b04d598-c946-4be0-ae80-484448d062b6"\n'
    )
    (old / "project.toml").write_bytes(descriptor)
    (old / ".preferences").write_bytes(b"private")
    setup.workspace(workspace)
    setup.workspace(workspace)
    assert (workspace / "research/analysis/project.toml").read_bytes() == descriptor
    assert (workspace / "research/analysis/.preferences").read_bytes() == b"private"
    assert (workspace / "research/templates/notebooks").is_dir()
    assert (workspace / "research/templates/projects").is_dir()
    assert not (workspace / "workspace").exists()


def test_workspace_and_launcher_reuse(
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", available_editor)
    setup.workspace(workspace)
    target = workspace / USER_CONFIG / "general.toml"
    assert not target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    operator_config = b"unmanaged prototype settings"
    target.write_bytes(operator_config)
    config = workspace / "data/.config/forge/finthesis.toml"
    assert 'editor = "nvim"' in config.read_text()
    config.write_text('[presentation]\neditor = "custom-editor"\n')
    raw = workspace / "data/raw/user-record"
    raw.write_bytes(b"preserve")
    setup.workspace(workspace)
    assert 'editor = "custom-editor"' in config.read_text()
    assert raw.read_bytes() == b"preserve"
    assert target.read_bytes() == operator_config
    profile = tmp_path / "profile"
    monkeypatch.setenv("HOME", str(profile))
    setup.launchers(workspace, "runtime")
    setup.launchers(workspace, "dev")
    launcher = profile / ".local/bin/ft"
    assert launcher.read_bytes() == setup.launcher_script(workspace, "dev", "ft")
    launcher.unlink()
    launcher.write_text("unrelated")
    with pytest.raises(FinThesisError):
        setup.launchers(workspace, "dev")
    assert launcher.read_text() == "unrelated"


def test_launcher_upgrade(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    directory = tmp_path / ".local/bin"
    directory.mkdir(parents=True)
    original = directory / "mf"
    original.symlink_to(workspace / ".install/runtime/bin/mf")
    other = directory / "marketforge"
    other.symlink_to(tmp_path / "another checkout/.install/dev/bin/marketforge")
    conflict = directory / "finthesis"
    conflict.write_bytes(b"personal")
    with pytest.raises(FinThesisError):
        setup.launchers(workspace, "runtime")
    assert original.is_symlink() and not (directory / "ft").is_symlink()
    assert conflict.read_bytes() == b"personal"
    conflict.unlink()
    setup.launchers(workspace, "runtime", check_only=True)
    assert original.is_symlink()
    setup.launchers(workspace, "runtime")
    assert not original.is_symlink()
    assert other.is_symlink()
    original.write_bytes(b"personal")
    setup.launchers(workspace, "runtime")
    assert original.read_bytes() == b"personal"
    for name in ("ft", "finthesis"):
        assert (directory / name).read_bytes() == setup.launcher_script(
            workspace, "runtime", name
        )


def test_minimal_upgrade_without_accidental_downgrade(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    setup.launchers(workspace, "minimal")
    setup.launchers(workspace, "runtime")
    with pytest.raises(FinThesisError, match="Studio launchers"):
        setup.launchers(workspace, "minimal")
    for name in ("ft", "finthesis"):
        assert (tmp_path / ".local/bin" / name).read_bytes() == setup.launcher_script(
            workspace, "runtime", name
        )


def test_workspace_seeds_missing_runtime_files_only(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", available_editor)
    config = workspace / "data/.config/engine"
    config.mkdir(parents=True)
    custom = config / "merge.toml"
    custom.write_bytes(b"# hand edited\n")
    setup.workspace(workspace)
    assert custom.read_bytes() == b"# hand edited\n"
    assert (config / "pipeline.toml").read_text() == "schema_version = 1\n"
    assert (config / "normalize.toml").read_text().count('action = "fail"') == 7
    assert "[parquet]" in (config / "convert.toml").read_text()


def test_workspace_seeds_missing_rankings_only(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", available_editor)
    policies = workspace / "data/.config/markets/rankings"
    setup.workspace(workspace)
    for name in ("volume.toml", "turnover.toml"):
        assert (policies / name).read_bytes() == (
            SCRIPTS / "rankings" / name
        ).read_bytes()
    (policies / "volume.toml").write_bytes(b"# custom policy")
    (policies / "turnover.toml").unlink()
    setup.workspace(workspace)
    assert (policies / "volume.toml").read_bytes() == b"# custom policy"
    assert (policies / "turnover.toml").read_bytes() == (
        SCRIPTS / "rankings/turnover.toml"
    ).read_bytes()


def test_runtime_seed_preserves_migration_guard(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", available_editor)
    legacy = workspace / "data/.config/historical/general.toml"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"# previous runtime")
    with pytest.raises(FinThesisError, match="migration required"):
        setup.workspace(workspace)
    assert not (workspace / "data/.config/engine/normalize.toml").exists()
    assert legacy.read_bytes() == b"# previous runtime"


def test_studio_build_rejects_bad_toolchain(workspace: Path, tmp_path: Path) -> None:
    shutil.copytree(SCRIPTS, workspace / "scripts/install")

    (workspace / ".install").mkdir()
    result = bash(
        """
        source "$1/common.sh"; source "$1/studio.sh"
        root=$2; install_python=$3
        node() { echo v22; }
        curl() { echo invalid > "${!#}"; }
        tar() { echo extracted; }
        build_studio
        """,
        str(SCRIPTS),
        str(workspace),
        sys.executable,
    )
    assert result.returncode == 1
    assert "checksum verification" in result.stderr
    assert "extracted" not in result.stdout
    assert not list((workspace / ".install").iterdir())


def test_studio_build_installs_only_completed_assets(workspace: Path) -> None:
    (workspace / "studio/lab-theme").mkdir(parents=True)
    (workspace / "forge/studio/assets").mkdir(parents=True)
    (workspace / "forge/studio/assets/index.html").write_text("application")
    source = """
        source "$1/common.sh"; source "$1/studio.sh"
        root=$2; install_env="$root/.install/runtime"; install_python=fixture
        node() { echo v24.22.0; }
        npm() { printf '%s %s %s\\n' "$PWD" "$*" "${FINTHESIS_LAB_PREFIX-}"; }
        fixture() { echo "$*"; }
        build_studio
    """
    result = bash(source, str(SCRIPTS), str(workspace))
    assert result.returncode == 1 and "Missing JupyterLab theme" in result.stderr
    assert "lab_install" not in result.stdout
    (workspace / "forge/studio/labextension").mkdir()
    (workspace / "forge/studio/labextension/package.json").write_text("{}")
    result = bash(source, str(SCRIPTS), str(workspace))
    assert result.returncode == 0
    assert result.stdout.count("ci --include=dev") == 2
    assert f"studio/lab-theme run build {workspace}/.install/runtime" in result.stdout
    assert "-I -m forge.studio.lab_install" in result.stdout


@pytest.mark.parametrize("relocated", [False, True])
def test_upgrade_keeps_existing_python(workspace: Path, relocated: bool) -> None:
    env = workspace / ".install/minimal"
    original = workspace.parent / "previous checkout" if relocated else workspace
    pth = env / "lib/python3.13/site-packages/_finthesis.pth"
    pth.parent.mkdir(parents=True)
    pth.write_text(str(original))
    (env / "bin").mkdir(parents=True)
    (env / "pyvenv.cfg").touch()
    executable(env / "bin/python", "exit 0")
    executable(env / "bin/ft", "exit 0")
    executable(env / "bin/finthesis", "exit 0")
    result = bash(
        """
        source "$1/common.sh"
        root=$2; mode=minimal
        uv() {
            [[ $1 == sync ]] || exit 11
            printf '%s\\n' "$*"
        }
        install_forge
        """,
        str(SCRIPTS),
        str(workspace),
    )
    assert result.returncode == 0
    assert f"--python {env}/bin/python" in result.stdout
    assert ("--reinstall" in result.stdout) == relocated
    if relocated:
        assert (workspace / ".install/launcher-root").read_text() == str(original)


def test_launcher_repairs_moved_installation(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    directory = tmp_path / ".local/bin"
    directory.mkdir(parents=True)
    env = workspace / ".install/runtime/bin"
    env.mkdir(parents=True)
    executable(env / "python", "exit 0")
    for name in ("ft", "finthesis"):
        (directory / name).symlink_to(env / name)
        executable(env / name, 'echo "$PWD $1"')
    setup.launchers(workspace, "runtime")
    copied = tmp_path / "duplicate"
    shutil.copytree(workspace, copied)
    with pytest.raises(FinThesisError, match="another installation"):
        setup.launchers(copied, "runtime")
    moved = workspace.rename(tmp_path / "owner's new checkout")
    for name in ("ft", "finthesis"):
        result = subprocess.run(
            [directory / name], check=False, capture_output=True, text=True
        )
        assert result.returncode == 1
        assert "Rerun ./install.sh" in result.stderr
    setup.launchers(moved, "runtime")
    for name in ("ft", "finthesis"):
        result = subprocess.run(
            [directory / name, "space separated"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        )
        assert result.stdout == f"{tmp_path} space separated\n"


def test_desktop_lifecycle(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    path = tmp_path / "data/applications/finthesis-studio.desktop"
    desktop.configure(workspace, "production", remove=False)
    assert f'--project-root "{workspace}" studio --production' in path.read_text()
    desktop.configure(workspace, "testing", remove=False)
    assert "studio --testing" in path.read_text()
    (workspace / ".install").mkdir()
    (workspace / ".install/launcher-root").write_text(str(workspace))
    moved = workspace.rename(tmp_path / "moved")
    desktop.configure(moved, "production", remove=False, repair=True)
    assert f'--project-root "{moved}" studio --testing' in path.read_text()
    desktop.configure(moved, "testing", remove=True)
    assert not path.exists()
    path.write_text("custom")
    for remove in (True, False):
        with pytest.raises(ValueError, match="Unmanaged"):
            desktop.configure(workspace, "testing", remove=remove)
        assert path.read_text() == "custom"


def test_frontend_cache_binds_inputs_tools_and_outputs(
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (workspace / ".install").mkdir()
    (workspace / "studio/src").mkdir(parents=True)
    output = workspace / "forge/studio/assets/index.html"
    output.parent.mkdir(parents=True)
    source = workspace / "studio/src/main.tsx"
    source.write_text("code")

    def state() -> str:
        builds.frontend(workspace, "studio", "v1", None)
        return capsys.readouterr().out.strip()

    before = state()
    with pytest.raises(ValueError, match="Incomplete"):
        builds.frontend(workspace, "studio", "v1", before)
    output.write_text("app")
    builds.frontend(workspace, "studio", "v1", before)
    assert state() == "verified"
    output.write_text("corrupt")
    assert state() == before
    output.write_text("app")
    assert state() == "verified"
    builds.frontend(workspace, "studio", "v2", None)
    assert capsys.readouterr().out.strip() != "verified"
    source.write_text("edit")
    assert state() not in ("verified", before)
    with pytest.raises(ValueError, match="changed during"):
        builds.frontend(workspace, "studio", "v1", before)


def test_engine_cache_binds_toolchain_flags_lock_and_sources(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def version(*args: object, **kwargs: object) -> str:
        return "fixture compiler"

    monkeypatch.setattr(subprocess, "check_output", version)
    before = builds.engine_inputs(workspace, "rustc")
    assert builds.engine_inputs(workspace, "another rustc") != before
    monkeypatch.setenv("RUSTFLAGS", "-C target-cpu=native")
    flags = builds.engine_inputs(workspace, "rustc")
    assert flags != before
    (workspace / "Cargo.lock").write_text("dependencies")
    lock = builds.engine_inputs(workspace, "rustc")
    assert lock != flags
    (workspace / "engine/src").mkdir()
    (workspace / "engine/src/lib.rs").write_text("code")
    assert builds.engine_inputs(workspace, "rustc") != lock


@pytest.mark.parametrize(
    ("arguments", "launch"),
    [
        ("export DISPLAY=:1", True),
        ("export WAYLAND_DISPLAY=wayland-0", True),
        ("", False),
        ("export DISPLAY=:1 CI=true", False),
        ("export DISPLAY=:1 SSH_CONNECTION=remote", False),
        ("export DISPLAY=:1; mode=minimal", False),
        ("export DISPLAY=:1; launch=false", False),
    ],
)
def test_interactive_desktop_detection(arguments: str, launch: bool) -> None:
    source = f"""
        source "$1/common.sh"
        unset DISPLAY WAYLAND_DISPLAY CI SSH_CONNECTION
        uname() {{ echo Linux; }}
        mode=runtime; launch=true
        {arguments}
        should_launch
    """
    assert bash(source, str(SCRIPTS)).returncode != 0
    master, slave = os.openpty()
    try:
        result = subprocess.run(
            ["bash", "-c", source, "fixture", str(SCRIPTS)],
            stdin=slave,
            check=False,
            stdout=slave,
            timeout=5,
        )
        assert (result.returncode == 0) == launch
    finally:
        os.close(slave)
        os.close(master)
