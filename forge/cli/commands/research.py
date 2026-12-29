"""Local project commands."""

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from rich.text import Text

from forge.cli.commands.template import parameters
from forge.cli.environment import add_database_options
from forge.features import workloads
from forge.lab import Research, editors, environments, projects, tracking
from forge.lab.optimization import baselines
from forge.lab.projects import bundles, templates
from forge.lab.tracking import registry
from forge.shared.database import old_registry
from forge.shared.database.connection import registry_id
from forge.shared.errors import FinThesisError
from forge.shared.presentation.redaction import redact_fields
from forge.shared.presentation.template import requirements
from forge.startup.context import ApplicationContext


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="research_command", required=True)
    commands.add_parser("list", help="List local research projects and discovery issues.")
    replay = commands.add_parser("replay", help="Run a managed local Spectra or paper workload.")
    replay.add_argument("target", choices=("spectra", "paper"))
    replay.add_argument("input", type=Path, help="Local JSON workload file.")
    snapshots = commands.add_parser("snapshots", help="List or verify local unregistered results.")
    snapshots.add_argument("project", help="Project name or UUID.")
    snapshots.add_argument("run", nargs="?", help="Run UUID to verify, including artifacts.")
    snapshots.add_argument("--offset", type=int, help="Skip this many candidates.")
    snapshots.add_argument("--limit", type=int, help="Page size from 1 to 100 (default 25).")
    for action, description in (
        ("studies", "List local study declarations and storage availability."),
        ("trials", "Inspect inactive local study trials without resuming."),
        ("results", "List registered results for a local project."),
        ("result", "Read one registered result."),
        ("compare", "Compare two registered results."),
    ):
        command = commands.add_parser(action, help=description)
        if action in {"results", "result", "compare"}:
            add_database_options(command)
        if action in {"studies", "trials", "results"}:
            command.add_argument("project", help="Project name or UUID.")
            command.add_argument("--offset", type=int, default=0, help="Skip this many entries.")
            command.add_argument("--limit", type=int, default=25, help="Page size from 1 to 100.")
        if action == "trials":
            command.add_argument("study", help="Study UUID.")
            command.add_argument("--digest", required=True, help="Pinned study definition digest.")
        if action in {"result", "compare"}:
            command.add_argument("result", help="Registered result UUID.")
            if action == "compare":
                command.add_argument("other", help="Second registered result UUID.")
    conversion = commands.add_parser(
        "convert", help="Copy a notebook to the other format without running its cells."
    )
    conversion.add_argument("project", help="Project name or UUID.")
    conversion.add_argument(
        "source", help="Existing .ipynb or marimo .py filename under notebooks/."
    )
    conversion.add_argument("destination", help="New filename with the opposite extension.")
    init = commands.add_parser("init", help="Create a local research project.")
    init.add_argument("name", help="New project name.")
    _template_options(init)
    for action, description in (
        ("show", "Show local project metadata."),
        ("notebook", "Create a Python notebook."),
        ("open", "Open a notebook editor for this project."),
    ):
        command = commands.add_parser(action, help=description)
        command.add_argument("project", help="Project name or UUID.")
        if action in ("notebook", "open"):
            command.add_argument(
                "--editor",
                choices=("marimo", "jupyter"),
                help="Use marimo (.py) or JupyterLab (.ipynb, CLI default).",
            )
        if action == "open":
            add_database_options(command)
            command.add_argument(
                "--environment",
                help="Use this Python environment for one launch (name, UUID or standard).",
            )
            command.add_argument(
                "--notebook", help="Infer the editor from a project notebook filename."
            )
            command.add_argument(
                "--no-browser", action="store_true", help="Print a one-use, two-minute local link."
            )
        if action == "notebook":
            command.add_argument("name", help="Notebook name without the extension.")
            _template_options(command)
    parser.set_defaults(service_handler=run)


def _template_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--environment", help="Assign a Python environment by name, UUID or standard."
    )
    command.add_argument("--template", help="Template name or qualified reference.")
    command.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="NAME=JSON",
        help="Set a declared parameter.",
    )
    mode = command.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview", action="store_true", help="Show destination and confirmation digest."
    )
    mode.add_argument("--confirm", metavar="DIGEST", help="Publish the previewed files.")


def _identity(value: str) -> UUID:
    try:
        key = UUID(value)
        if str(key) != value:
            raise ValueError
        return key
    except ValueError as exc:
        raise FinThesisError("Expected a canonical UUID.") from exc


async def _registered(
    arguments: argparse.Namespace, context: ApplicationContext, payload: dict[str, object]
) -> None:
    action = arguments.research_command
    key = (
        UUID(projects.resolve(context.paths, arguments.project).id)
        if action == "results"
        else _identity(arguments.result)
    )
    other = _identity(arguments.other) if action == "compare" else None
    async with old_registry.reading(context.paths.root, testing=context.testing) as connection:
        if connection is None:
            raise FinThesisError("There are no registered results on this computer.")
        payload.update(
            registry=await registry_id(connection),
            environment="testing" if context.testing else "production",
        )
        if action == "results":
            page = await registry.results(
                connection, key, limit=arguments.limit, offset=arguments.offset
            )
            payload.update(project_id=str(key), results=page)
        elif other is not None:
            payload["comparison"] = await registry.compare(connection, key, other)
        else:
            payload["result"] = await registry.detail(connection, key)


def _history(
    arguments: argparse.Namespace, context: ApplicationContext, payload: dict[str, object]
) -> str:
    paths = context.paths
    action = arguments.research_command
    if action in {"studies", "trials", "results"}:
        if not 1 <= arguments.limit <= 100 or not 0 <= arguments.offset < 2**63 - 101:
            raise FinThesisError("Use a nonnegative page offset and a limit from 1 to 100.")
    try:
        if action in {"studies", "trials"}:
            project = Research.open(arguments.project, root=paths.root, data_root=paths.data_root)
            payload.update(project_id=project.project.id)
            if action == "studies":
                page = baselines.discover(project, limit=arguments.limit, offset=arguments.offset)
            else:
                from forge.lab.optimization.sessions import history

                page = history(
                    project,
                    _identity(arguments.study),
                    digest=arguments.digest,
                    limit=arguments.limit,
                    offset=arguments.offset,
                )
                payload.update(study_id=arguments.study, digest=arguments.digest)
            payload.update(page)
        else:
            asyncio.run(_registered(arguments, context, payload))
    except ImportError as exc:
        raise FinThesisError("Install Forge's lab group to inspect Optuna trials.") from exc
    except (ValueError, KeyError) as exc:
        raise FinThesisError(
            "Cannot verify research history. Check the identifiers, digest and storage."
        ) from exc
    payload.update({key: redact_fields(value) for key, value in payload.items()})
    try:
        return json.dumps(payload, indent=2, allow_nan=False)
    except ValueError as exc:
        raise FinThesisError("History contains a nonfinite value. Inspect it in Python.") from exc


def _line(project: projects.Project) -> str:
    return f"{project.name}  {project.id}  {project.directory}"


def _snapshots(
    arguments: argparse.Namespace, context: ApplicationContext, payload: dict[str, object]
) -> str:
    paths = context.paths
    project = Research.open(arguments.project, root=paths.root, data_root=paths.data_root)
    if arguments.run is not None:
        if arguments.offset is not None or arguments.limit is not None:
            raise FinThesisError("Paging options apply only to snapshot listings.")
        try:
            run = UUID(arguments.run)
            if str(run) != arguments.run:
                raise ValueError
        except ValueError as exc:
            raise FinThesisError("Expected a canonical run UUID.") from exc
        try:
            saved = tracking.inspect(project, run)
        except (ValueError, OSError) as exc:
            raise FinThesisError(
                f"Cannot verify snapshot {run}. Check its manifest and files."
            ) from exc
        payload.update(manifest=redact_fields(saved.manifest), changes=saved.changes)
        return "Verified local snapshot (unregistered)\n" + json.dumps(payload, indent=2)
    try:
        page = tracking.discover(
            project,
            offset=arguments.offset if arguments.offset is not None else 0,
            limit=arguments.limit if arguments.limit is not None else 25,
        )
    except ValueError as exc:
        raise FinThesisError(str(exc)) from exc
    payload.update(asdict(page))
    lines = ["Unregistered local snapshots (manifest only)"]
    lines.extend(
        f"{item.run_id}  {item.created_ns} ns  {item.metrics} metrics  {item.artifacts} artifacts"
        for item in page.summaries
    )
    lines.extend(f"{ascii(issue.entry)}  {issue.reason}" for issue in page.issues)
    if not page.summaries and not page.issues:
        lines.append("No snapshots on this page.")
    if page.next_offset is not None:
        lines.append(f"Continue with --offset {page.next_offset}")
    if page.truncated:
        lines.append("Incomplete inventory. Directory scan limit reached.")
    return "\n".join(lines)


def _open(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    if arguments.as_json:
        raise FinThesisError("Interactive notebook editors are incompatible with --json.")
    project = projects.resolve(context.paths, arguments.project)
    editor = arguments.editor
    notebook = None
    if arguments.notebook is not None:
        name = arguments.notebook.removeprefix("notebooks/")
        if name not in editors.notebooks(project):
            raise FinThesisError("Select an existing project notebook.")
        inferred = "marimo" if name.endswith(".py") else "jupyter"
        if editor and editor != inferred:
            raise FinThesisError("The requested editor does not match the notebook format.")
        editor = inferred
        notebook = "notebooks/" + name
    try:
        if editor == "marimo":
            from forge.studio.marimo_server import open_cli
        else:
            from forge.studio.lab import open_cli
    except ImportError as exc:
        raise FinThesisError("Run ./install.sh without --minimal to use managed editors.") from exc
    return open_cli(
        context,
        project.id,
        notebook,
        browser=not arguments.no_browser,
        override=environments.resolve(context.paths, arguments.environment)
        if arguments.environment is not None
        else None,
    )


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    paths = context.paths
    action = arguments.research_command
    payload: dict[str, object] = {"schema_version": 1}
    if action == "open":
        return _open(arguments, context)
    if action in {"init", "notebook"} and arguments.environment is not None:
        arguments.environment = environments.resolve(paths, arguments.environment)
        environments.interpreter(paths, arguments.environment)
        payload["environment"] = arguments.environment
    if action in {"init", "notebook"} and arguments.template is None:
        if arguments.param or arguments.preview or arguments.confirm is not None:
            raise FinThesisError("Specify --template for template options.")
    if action in {"studies", "trials", "results", "result", "compare"}:
        message = _history(arguments, context, payload)
    elif action == "convert":
        from forge.lab.conversion import convert

        path = convert(paths, arguments.project, arguments.source, arguments.destination)
        payload["notebook"] = path
        message = f"{path}\nReview cell order, widgets and variable definitions before running."
    elif action == "replay":
        request = workloads.read(arguments.target, arguments.input)
        payload = asyncio.run(workloads.run(paths, arguments.target, request))
        message = json.dumps(payload, indent=2)
    elif action == "snapshots":
        message = _snapshots(arguments, context, payload)
    elif action == "list":
        inventory = projects.discover(paths)
        payload.update(asdict(inventory))
        lines = [_line(p) for p in inventory.projects]
        lines.extend(f"{issue.directory}: {issue.reason}" for issue in inventory.issues)
        message = "\n".join(lines) or "No local research projects."
    elif action in {"init", "notebook"} and arguments.template is not None:
        if not arguments.preview and arguments.confirm is None:
            raise FinThesisError("Choose --preview or --confirm DIGEST with --template.")
        inputs = parameters(arguments.param)
        if action == "init":
            result = bundles.generate(
                paths, arguments.name, arguments.template, inputs, arguments.confirm
            )
            if arguments.environment is not None and result.project is not None:
                environments.assign(paths, result.project, arguments.environment)
            message = f"{result.reference}  {result.directory}\n" + "\n".join(result.files)
        else:
            result = templates.generate(
                paths,
                arguments.project,
                arguments.name,
                arguments.template,
                inputs,
                arguments.confirm,
                editor=arguments.editor or "jupyter",
            )
            if arguments.environment is not None and arguments.confirm is not None:
                environments.assign(
                    paths,
                    projects.resolve(paths, arguments.project),
                    arguments.environment,
                    result.notebook.name,
                )
            message = f"{result.reference}  {result.cells} cells\n{result.notebook}"
        payload.update(asdict(result), published=not arguments.preview)
        payload["parameters"] = redact_fields(result.parameters)
        message += "\n" + requirements(result.parameters, result.dependencies)
        if arguments.preview:
            message += f"\nConfirm with --confirm {result.preview}"
    elif action == "notebook":
        path = editors.notebook(
            paths, arguments.project, arguments.name, arguments.editor or "jupyter"
        )
        if arguments.environment is not None:
            environments.assign(
                paths, projects.resolve(paths, arguments.project), arguments.environment, path.name
            )
        payload["notebook"] = path
        message = str(path)
    else:
        project = (
            projects.initialize(paths, arguments.name)
            if action == "init"
            else projects.resolve(paths, arguments.project)
        )
        if action == "init" and arguments.environment is not None:
            environments.assign(paths, project, arguments.environment)
        payload["project"] = asdict(project)
        payload["environment"] = environments.selected(project)
        message = _line(project)
    if arguments.as_json:
        print(json.dumps(payload, default=str))
    else:
        context.console.print(Text(message))
    return 0
