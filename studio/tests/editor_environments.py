"""Private fixtures for the opt-in browser test of two isolated Python installations."""

import asyncio
import json
from contextlib import ExitStack
from pathlib import Path
from textwrap import indent

from forge.lab import environments, projects
from forge.lab.environments.selection import locked
from forge.shared.database.connection import database_environment, selected_registry_id
from forge.shared.database.migrations import migrate_database
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext, build_context
from forge.studio import lab, marimo_server
from forge.tests.integration.inspection_fixture import starter


async def main() -> None:
    root = Path.home() / "checkout"
    if not root.parent.name.startswith("ft-editor-test-") or root.exists():
        raise ValueError("Run node tests/editor-environments.mts in Studio")
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    context = build_context(project_root=root, testing=True)
    paths = context.paths
    migrate_database(project_root=root, testing=True)
    with database_environment(testing=True):
        publication = await starter(paths)
        registry = await selected_registry_id(root)
    for name, package, excluded in (
        ("alpha", "pytest", "pyright"),
        ("beta", "pyright", "pytest"),
    ):
        project = projects.initialize(paths, name)
        env = environments.create(paths, name, packages=[package])
        environments.assign(paths, project, env.id)
        interpreter = environments.interpreter(paths, env.id)
        version = next(
            pin.split("==")[1]
            for pin in env.lock.packages
            if pin.startswith(package + "==")
        )
        code = f"""import sys, os, shutil, json
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from forge.workflows import Workflows
from forge.lab import Research

print(sys.executable)
print(sys.prefix)
assert sys.executable == {str(interpreter)!r}
assert sys.prefix == {str(interpreter.parent.parent)!r}
assert os.environ["VIRTUAL_ENV"] == sys.prefix
assert os.environ["FINTHESIS_RESEARCH_ENVIRONMENT"] == {env.id!r}
assert version({package!r}) == {version!r}
assert find_spec({excluded!r}) is None
for tool in ("ruff", "pylsp"):
    assert Path(shutil.which(tool)).parent == Path(sys.executable).parent
ft = Workflows.open()
assert ft.testing and await ft.registry_id() == {registry!r}
study = Research.open({name!r})
assert study.project.id == {project.id!r}
dataset = await ft.datasets.open(publication_id={publication})
assert len(dataset.streams()) > 0
(study.directory / "result.json").write_text(json.dumps({{"env": {name!r}, "package": {package!r}, "version": version({package!r})}}))
print("Verified interpreter and research context")"""
        marimo = project.directory / "notebooks/check.py"
        marimo.parent.mkdir(exist_ok=True)
        marimo.write_text(
            "import marimo\n\napp = marimo.App()\n\n\n@app.cell\nasync def _():\n"
            + indent(code, "    ")
            + '\n    return\n\n\nif __name__ == "__main__":\n    app.run()\n'
        )
        lab = projects.notebook(paths, project.id, "check")
        document = json.loads(lab.read_bytes())
        document["cells"] = [
            {
                "cell_type": "code",
                "metadata": {},
                "outputs": [],
                "execution_count": None,
                "source": code.splitlines(keepends=True),
                "id": "check",
            }
        ]
        lab.write_text(json.dumps(document))

    await asyncio.to_thread(check_restart, context, registry)


def check_restart(context: ApplicationContext, registry: str) -> None:
    """Changing a file override must never reuse the previous interpreter."""
    paths = context.paths
    project = projects.resolve(paths, "alpha")
    first = environments.resolve(paths, "alpha")
    second = environments.resolve(paths, "beta")
    for server, file in [
        (marimo_server.MarimoServer(project.id, "notebooks/check.py"), "check.py"),
        (lab.Server(project.id), "check.ipynb"),
    ]:
        path = "notebooks/" + file
        with ExitStack() as stack:
            stack.callback(environments.assign, paths, project, "", file)
            stack.callback(server.stop)
            current = server.open(context, registry, path)
            assert current.environment == first and current.instance
            try:
                with locked(paths, first):
                    raise AssertionError(
                        "Package manager acquired a running interpreter"
                    )
            except FinThesisError as exc:
                assert "in use" in str(exc)
            environments.assign(paths, project, second, file)
            try:
                server.open(context, registry, path)
                raise AssertionError("Reused the wrong environment")
            except FinThesisError as exc:
                assert "restart" in str(exc)
            switched = server.open(context, registry, path, restart=current.instance)
            assert (
                switched.environment == second and switched.instance != current.instance
            )
            assert server.process
            binary = str(environments.interpreter(paths, second))
            assert isinstance(server.process.child.args, list)
            assert server.process.child.args[0] == binary
            if server.editor == "jupyter":
                runtime = server.process.runtime
                config = json.loads(
                    (runtime / "config/jupyter_server_config.json").read_bytes()
                )
                language = config["LanguageServerManager"]["language_servers"]["pylsp"]
                assert language["argv"][0] == binary
                for kernel in ("finthesis-research", "python3"):
                    spec = runtime / "components/kernels" / kernel / "kernel.json"
                    assert json.loads(spec.read_bytes())["argv"][0] == binary
            print(server.editor, "switched interpreters after confirmation")


if __name__ == "__main__":
    asyncio.run(main())
