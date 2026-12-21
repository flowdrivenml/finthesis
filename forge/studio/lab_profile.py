"""Private, project-scoped Jupyter configuration. Never touch the user's Lab settings."""

import hashlib
import json
import os
import sys
import tomllib
from contextlib import suppress
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from forge.lab.projects import Project
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.lab_install import KERNEL, SHARE, THEME, kernel_spec


def diagnostics() -> dict[str, object]:
    result: dict[str, object] = {}
    for package in (
        "jupyterlab",
        "jupyterlab-lsp",
        "jupyter-lsp",
        "python-lsp-server",
        "python-lsp-ruff",
        "ruff",
        "jupyterlab-code-formatter",
        "ipykernel",
        "debugpy",
        "polars",
        "pyarrow",
        "optuna",
    ):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    result["kernel"] = False
    with suppress(ValueError, OSError):
        result["kernel"] = (
            json.loads((SHARE / "kernels" / KERNEL / "kernel.json").read_bytes()) == kernel_spec()
        )
    extension = SHARE / "labextensions" / THEME
    result["theme"] = False
    with suppress(ValueError, OSError, KeyError, TypeError):
        entry = json.loads((extension / "package.json").read_bytes())["jupyterlab"]["_build"][
            "load"
        ]
        result["theme"] = (extension / entry).is_file() and (
            extension / "themes" / THEME / "index.css"
        ).is_file()
    result["formatter"] = (SHARE / "labextensions/jupyterlab_code_formatter/package.json").is_file()
    result["language_provider"] = (
        SHARE / "labextensions/@jupyter-lsp/jupyterlab-lsp/package.json"
    ).is_file()
    return result


def profile(context: ApplicationContext, project: Project, registry: str) -> Path:
    key = hashlib.sha256(
        json.dumps(
            [
                str(context.paths.root),
                project.id,
                context.testing,
                registry,
                str(context.paths.data_root),
                str(context.settings_file),
            ]
        ).encode()
    ).hexdigest()[:32]
    return Path.home() / ".local/share/finthesis/lab" / key


def _seed(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with suppress(FileExistsError):
        with path.open("x") as stream:
            json.dump(value, stream, indent=2)


def process_environment(
    context: ApplicationContext, project: Project, registry: str
) -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("JUPYTER", "FINTHESIS_RESEARCH_", "IPYTHON", "MARIMO_", "OTEL_")):
            del env[key]
    env.update(
        PATH=str(Path(sys.executable).parent) + os.pathsep + os.defpath,
        FINTHESIS_PROJECT_ROOT=str(context.paths.root),
        FINTHESIS_RESEARCH_PROJECT=project.id,
        FINTHESIS_RESEARCH_REGISTRY=("testing" if context.testing else "production")
        + ":"
        + registry,
        FINTHESIS_RESEARCH_DATA_ROOT=str(context.paths.data_root),
    )
    if context.settings_file:
        env["FINTHESIS_RESEARCH_CONFIG"] = str(context.settings_file)
    return env


_RUFF_DEFAULT = """target-version = "py312"
line-length = 100
[lint]
select = ["E4", "E7", "E9", "F", "I", "UP", "B", "ASYNC"]
[lint.isort]
known-first-party = ["forge"]
[format]
quote-style = "double"
"""


def _ruff_defaults(directory: Path, target: Path) -> None:
    """Keep Lab's persistent plugin paths stable as the project adopts or removes Ruff."""
    baseline = target.with_suffix(".generated")
    if target.is_symlink() or baseline.is_symlink():
        return
    original = baseline.read_bytes() if baseline.is_file() else _RUFF_DEFAULT.encode()
    if target.exists() and target.read_bytes() != original:
        return  # A manually edited FinThesis profile takes precedence.
    value = _RUFF_DEFAULT
    for name in (".ruff.toml", "ruff.toml", "pyproject.toml"):
        source = directory / name
        if not source.is_file():
            continue
        if name == "pyproject.toml":
            try:
                tool = tomllib.loads(source.read_text()).get("tool")
            except (OSError, ValueError):
                continue
            if not isinstance(tool, dict) or "ruff" not in tool:
                continue
        value = f"extend = {json.dumps(str(source), ensure_ascii=False)}\n"
        break
    if target.exists() and original == value.encode():
        return
    # Launch holds the profile lock. Replace only generated files, never Lab settings.
    with TemporaryDirectory(dir=target.parent) as temp:
        for path in (target, baseline):
            fresh = Path(temp) / path.name
            fresh.write_text(value)
            fresh.replace(path)


def environment(
    context: ApplicationContext, project: Project, registry: str, runtime: Path
) -> dict[str, str]:
    base = runtime.parent
    env = process_environment(context, project, registry)
    env.update(
        JUPYTER_CONFIG_DIR=str(runtime / "config"),
        JUPYTER_RUNTIME_DIR=str(runtime),
        JUPYTER_DATA_DIR=str(base / "data"),
        JUPYTER_PATH=str(runtime / "components"),
        JUPYTERLAB_SETTINGS_DIR=str(base / "settings"),
        JUPYTERLAB_WORKSPACES_DIR=str(base / "workspaces"),
        IPYTHONDIR=str(base / "ipython"),
    )
    settings = base / "settings"
    _seed(
        settings / "@jupyterlab/apputils-extension/notification.jupyterlab-settings",
        {"checkForUpdates": False, "fetchNews": "false"},
    )
    if diagnostics()["theme"]:
        _seed(
            settings / "@jupyterlab/apputils-extension/themes.jupyterlab-settings",
            {"theme": "FinThesis Research", "adaptive-theme": False},
        )
    _seed(
        settings / "@jupyterlab/notebook-extension/tracker.jupyterlab-settings",
        {
            "codeCellConfig": {"lineNumbers": True, "matchBrackets": True},
            "autoStartDefaultKernel": True,
        },
    )
    default_ruff = base / "ruff.toml"
    _ruff_defaults(project.directory, default_ruff)
    args = [f"--config={default_ruff}"]
    ruff: dict[str, object] = {"enabled": True, "formatEnabled": False, "config": str(default_ruff)}
    plugins: dict[str, object] = {
        name: {"enabled": False}
        for name in (
            "pyflakes",
            "pycodestyle",
            "flake8",
            "autopep8",
            "yapf",
            "black",
            "mccabe",
            "pydocstyle",
        )
    }
    plugins["ruff"] = ruff
    plugins["jedi"] = {
        "environment": sys.executable,
        "extra_paths": [str(Path(__file__).resolve().parents[2])],
    }
    _seed(
        settings / "@jupyterlab/completer-extension/manager.jupyterlab-settings",
        {"autoCompletion": True, "providerTimeout": 5000, "showDocumentationPanel": True},
    )
    _seed(
        settings / "@jupyter-lsp/jupyterlab-lsp/completion.jupyterlab-settings",
        {"continuousHinting": True},
    )
    _seed(
        settings / "@jupyter-lsp/jupyterlab-lsp/plugin.jupyterlab-settings",
        {
            "language_servers": {
                "pylsp": {"priority": 100, "serverSettings": {"pylsp": {"plugins": plugins}}}
            }
        },
    )
    _seed(
        settings / "jupyterlab_code_formatter/settings.jupyterlab-settings",
        {
            "preferences": {"default_formatter": {"python": ["ruffformat"]}},
            "ruffformat": {"args": args},
            "ruff": {"args": [*args, "--select=I001"]},
        },
    )
    _seed(
        runtime / "config/jupyter_server_config.json",
        {
            "LanguageServerManager": {
                "autodetect": False,
                "language_servers": {
                    "pylsp": {
                        "version": 2,
                        "argv": [sys.executable, "-I", "-m", "pylsp"],
                        "languages": ["python"],
                        "mime_types": ["text/python", "text/x-ipython"],
                        "display_name": "FinThesis Python",
                    }
                },
            },
            "KernelSpecManager": {
                "ensure_native_kernel": False,
                "allowed_kernelspecs": [KERNEL, "python3", "marketforge-research"],
            },
            "MappingKernelManager": {"default_kernel_name": KERNEL},
        },
    )
    # Private aliases resolve previously saved notebook metadata without changing files.
    for name in (KERNEL, "marketforge-research", "python3"):
        _seed(runtime / "components/kernels" / name / "kernel.json", kernel_spec())
    return env


def ensure_private(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise FinThesisError("Lab profile requires a private owner-only directory.")
