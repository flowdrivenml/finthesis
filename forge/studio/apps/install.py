"""Plan an install on the server, show it, then run exactly that.

The browser sends a tool ID and a project. Commands come from the recommended
list, run as argument lists, never through a shell, and never as root.
"""

import re
import shlex
import shutil
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from packaging.utils import canonicalize_name

from forge.lab import environments, projects
from forge.lab.environments import management, planning, selection
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.studio.apps import catalogue, discovery, jobs, launch

FLATHUB_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
OS_RELEASE = Path("/etc/os-release")
INSTALL = {
    "debian": "sudo apt install",
    "fedora": "sudo dnf install",
    "arch": "sudo pacman -S",
}

type Method = Literal[
    "flatpak", "uv_tool", "distro", "project", "new_environment", "container", "website"
]


@dataclass(frozen=True)
class Plan:
    method: Method
    command: str
    where: str
    notes: tuple[str, ...] = ()
    changes: tuple[str, ...] = ()
    blocked: str = ""
    # Where to read how to lift what blocks it.
    help: str = ""
    # None when Studio does not run anything itself.
    task: jobs.Task | None = None
    # Whether an environment install worked. None for installs on the computer.
    check: Callable[[], bool] | None = None


def family(release: Path = OS_RELEASE) -> str:
    """The distribution family whose package names apply, or empty."""
    values: dict[str, str] = {}
    try:
        for line in release.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            values[key] = value.strip().strip("\"'")
    except OSError:
        return ""
    for name in [values.get("ID", ""), *values.get("ID_LIKE", "").split()]:
        if name in ("debian", "ubuntu"):
            return "debian"
        if name in ("fedora", "rhel"):
            return "fedora"
        if name == "arch":
            return "arch"
    return ""


def method(tool: catalogue.Tool, distro: str) -> Method:
    """How someone without this tool would get it."""
    if tool.install.container:
        return "container"
    if tool.install.project and tool.kind == "python":
        return "project"
    if tool.install.uv_tool:
        return "uv_tool"
    if tool.install.flathub:
        return "flatpak"
    if distro in tool.install.distro:
        return "distro"
    return "website"


def _flathub_ready(program: str) -> bool:
    try:
        listed = subprocess.run(
            [program, "remotes", "--user", "--columns=name"],
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            env=launch.clean_environment(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "flathub" in listed.stdout.split()


def flatpak(app: str, *, verified: bool) -> Plan:
    command = ["flatpak", "install", "--user", "--noninteractive", "-y", "flathub", app]
    where = "From Flathub, for your user account only."
    notes = ["Flatpak may also download a shared runtime that the app needs."]
    if not verified:
        notes.append("Flathub does not list this package as verified by its publisher.")
    program = shutil.which("flatpak")
    blocked, shown = "", shlex.join(command)
    if not program:
        blocked = (
            "Flatpak is not installed. Install it with your software manager, "
            "then choose Install again."
        )
    elif not _flathub_ready(program):
        blocked = "Flathub is not set up for your account. Run this once, then try again."
        shown = shlex.join(
            ["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB_REPO]
        )
    return Plan(
        "flatpak",
        shown,
        where,
        notes=tuple(notes),
        blocked=blocked,
        task=None
        if blocked
        else jobs.command_task([str(program), *command[1:]], launch.clean_environment()),
    )


def uv_tool(tool: catalogue.Tool) -> Plan:
    spec = tool.install.uv_tool
    assert spec
    command = ["uv", "tool", "install"]
    if spec.python:
        command += ["--python", spec.python]
    for name in spec.extra:
        command += ["--with", name]
    command.append(spec.package)
    program = shutil.which("uv", path=discovery.search_path())
    blocked = "" if program else "uv was not found. Run ./install.sh to repair it."
    env = launch.clean_environment()
    env["UV_TOOL_BIN_DIR"] = str(discovery.bin_folder())
    return Plan(
        "uv_tool",
        shlex.join(command),
        f"In its own environment. The program goes to {discovery.bin_folder()}.",
        blocked=blocked,
        task=None if blocked else jobs.command_task([str(program), *command[1:]], env),
    )


def distro_package(tool: catalogue.Tool, distro: str) -> Plan:
    package = tool.install.distro[distro]  # type: ignore[index]
    return Plan(
        "distro",
        f"{INSTALL[distro]} {package}",
        "For the whole computer, by your package manager.",
        notes=(
            "Studio never runs sudo or asks for a password. Copy the command, run it "
            "in a terminal, then choose Check again.",
        ),
    )


def website(tool: catalogue.Tool) -> Plan:
    return Plan(
        "website",
        "",
        "",
        notes=(
            f"Studio has no safe way to install {tool.name} on this computer. "
            "Follow the instructions on its official website, then choose Check again.",
        ),
    )


def environment_name(paths: ProjectPaths, project: projects.Project) -> str:
    """A free environment name made from the project's name."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", project.name).strip("-_")[:56] or "project"
    if base.lower() == environments.STANDARD:
        base += "-env"
    taken = {item.name.casefold() for item in management.all_managed(paths)}
    name, number = base, 2
    while name.casefold() in taken:
        name, number = f"{base}-{number}", number + 1
    return name


def _cancellable(work: Callable[[Callable[[str], None]], None]) -> jobs.Task:
    def run(write: Callable[[str], None], cancel: threading.Event) -> None:
        token = management.cancellation.set(cancel)
        try:
            work(write)
        finally:
            management.cancellation.reset(token)

    return run


def _ft(*words: str) -> str:
    return shlex.join(["ft", *words])


def environment_has(paths: ProjectPaths, environment: str, package: str) -> bool:
    try:
        python = environments.interpreter(paths, environment)
    except (FinThesisError, OSError):
        return False
    return canonicalize_name(package) in discovery.environment_packages(python)


def into_environment(
    paths: ProjectPaths, tool: catalogue.Tool, environment: str, project: projects.Project | None
) -> Plan:
    """One managed environment, changed the way FinThesis already does it."""
    package = tool.install.project
    record = selection.load(paths, environment)
    if environment_has(paths, environment, package):
        raise FinThesisError(f"{tool.name} is already in “{record.name}”.")
    preview = planning.preview(paths, environment, requirements=[package])
    users = [
        item.name
        for item in projects.discover(paths).projects
        if environments.selected(item) == environment and (not project or item.id != project.id)
    ]

    def apply(write: Callable[[str], None]) -> None:
        planning.apply_preview(paths, environment, preview.plan_id, progress=write)

    used = bool(project) and environments.selected(project) == environment
    notes = list(preview.messages)
    if users:
        also = "also " if used else ""
        notes.append(f"This environment is {also}used by {', '.join(users)}.")
    notes.append("Stop notebooks that use this environment before adding.")
    where = f"Environment “{record.name}”"
    return Plan(
        "project",
        _ft("env", "install", record.name, package),
        f"{where}, used by {project.name}." if used and project else where + ".",
        notes=tuple(notes),
        changes=tuple(
            f"{c.name} {c.proposed_version or ''} ({c.action})".replace("  ", " ")
            for c in preview.changes
        ),
        task=_cancellable(apply),
        check=lambda: environment_has(paths, environment, package),
    )


def project_package(paths: ProjectPaths, tool: catalogue.Tool, project: projects.Project) -> Plan:
    """The project's own environment, or a new one when it uses Standard research."""
    package = tool.install.project
    chosen = environments.selected(project)
    if chosen != environments.STANDARD:
        return into_environment(paths, tool, chosen, project)
    if environment_has(paths, chosen, package):
        raise FinThesisError(f"{tool.name} is already in this project.")
    name = environment_name(paths, project)

    def create(write: Callable[[str], None]) -> None:
        made = environments.create(paths, name, packages=[package], progress=write)
        write("Choosing the new environment for the project")
        environments.assign(paths, project, made.id)

    return Plan(
        "new_environment",
        "\n".join(
            (
                _ft("env", "create", name, "--package", package),
                _ft("env", "assign", name, project.name),
            )
        ),
        f"A new environment “{name}”, used by {project.name}.",
        notes=(
            "Standard research is protected, so the project gets its own environment. "
            "Its notebooks then use it, without the other Standard research libraries.",
        ),
        task=_cancellable(create),
        check=lambda: environment_has(paths, environments.selected(project), package),
    )


def plan(
    paths: ProjectPaths,
    tool: catalogue.Tool,
    project: projects.Project | None,
    distro: str,
    environment: str = "",
) -> Plan:
    """`environment` is empty for the usual way, "project", or an environment's ID."""
    how = method(tool, distro)
    if environment or how == "project":
        if not tool.install.project:
            raise FinThesisError(f"{tool.name} cannot be added to an environment.")
        if environment and environment != "project":
            return into_environment(paths, tool, environment, project)
        if not project:
            raise FinThesisError("Choose an environment, or open a project first.")
        return project_package(paths, tool, project)
    if how == "uv_tool":
        return uv_tool(tool)
    if how == "flatpak":
        return flatpak(tool.install.flathub, verified=tool.install.flathub_verified)
    if how == "distro":
        return distro_package(tool, distro)
    return website(tool)
