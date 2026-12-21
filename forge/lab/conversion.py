"""Explicit notebook conversion in an empty directory, with no output execution."""

import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from forge.lab import editors, projects
from forge.lab.projects.templates import read_source
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


def convert(paths: ProjectPaths, selector: str, source: str, target: str) -> Path:
    project = projects.resolve(paths, selector)
    if source not in editors.notebooks(project):
        raise FinThesisError("Choose a notebook file in this project.")
    extension = ".py" if source.endswith(".ipynb") else ".ipynb"
    if not target.endswith(extension):
        raise FinThesisError(f"Choose a new {extension} notebook.")
    projects.validate_name(target.removesuffix(extension))
    folder = project.directory / "notebooks"
    original = read_source(folder / source)
    with TemporaryDirectory(prefix="finthesis-convert-") as directory:
        root = Path(directory)
        src = root / ("source" + Path(source).suffix)
        dest = root / ("result" + extension)
        src.write_bytes(original)

        def run(*args: str) -> None:
            try:
                subprocess.run(
                    [sys.executable, "-I", *args],
                    cwd=root,
                    env={
                        "HOME": directory,
                        "PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath,
                    },
                    check=True,
                    timeout=60,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (subprocess.SubprocessError, OSError) as exc:
                raise FinThesisError(
                    "Notebook conversion or validation failed. Check ft studio doctor, "
                    "IPython magics and duplicate definitions. The original is unchanged."
                ) from exc

        marimo = ("-m", "marimo", "-q", "-y")
        if extension == ".py":
            run(*marimo, "convert", src.name, "-o", dest.name)
            run(*marimo, "check", dest.name)
        else:
            run(
                *marimo,
                "export",
                "ipynb",
                src.name,
                "--no-include-outputs",
                "--no-sandbox",
                "-o",
                dest.name,
            )
            run(
                "-c",
                "import nbformat; nbformat.validate(nbformat.read('result.ipynb', as_version=4))",
            )
        text = read_source(dest).decode()
    with ExitStack() as stack:
        projects.checked_directory(stack, project)
        fd = projects.open_directory(stack, folder)
        if original != read_source(folder / source):
            raise FinThesisError("The source changed during conversion. Try again.")
        try:
            projects.publish_exclusive(fd, target, text)
        except FileExistsError as exc:
            raise FinThesisError("Choose a new name. The destination already exists.") from exc
    return folder / target
