"""Run the Rust clean step. It owns every rule about reading the user's file."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from forge.historical.engine.managed import resolve
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


class CleanError(FinThesisError):
    """The file was refused, with the line and value when one row caused it."""

    def __init__(
        self, code: str, message: str, line: int | None = None, value: str | None = None
    ) -> None:
        self.code, self.message, self.line, self.value = code, message, line, value
        where = f"Line {line}: " if line else ""
        shown = f" (value: {value!r})" if value else ""
        super().__init__(where + message + shown)

    def document(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "line": self.line, "value": self.value}


def run(
    paths: ProjectPaths,
    flag: str,
    request: dict[str, Any],
    *,
    executable: Path | None = None,
) -> dict[str, Any]:
    binary = executable or resolve(paths)
    with tempfile.TemporaryDirectory(prefix="finthesis-clean-") as temporary:
        document = Path(temporary) / "request.json"
        document.write_text(json.dumps(request))
        # No time limit: a large file takes as long as it takes.
        process = subprocess.run(
            [str(binary), flag, str(document)],
            cwd=paths.root,
            capture_output=True,
            text=True,
        )
    try:
        result = json.loads(process.stdout)
    except ValueError:
        if "unexpected argument" in process.stderr:
            raise FinThesisError(
                "This Engine cannot read your own files yet. Run ft engine build normalize."
            ) from None
        raise FinThesisError(
            f"The clean step stopped unexpectedly: {process.stderr.strip()[-2000:]}"
        ) from None
    if process.returncode:
        error = result["error"]
        raise CleanError(error["code"], error["message"], error.get("line"), error.get("value"))
    return result


def inspect(
    paths: ProjectPaths,
    source: Path,
    *,
    answers: dict[str, Any] | None = None,
    data: str | None = None,
    scratch: Path | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    request: dict[str, Any] = {"input": str(source)}
    if answers is not None:
        request["answers"] = answers
    if data is not None:
        request["data"] = data
    if scratch is not None:
        scratch.mkdir(parents=True, exist_ok=True)
        request["scratch"] = str(scratch)
    return run(paths, "--inspect-source", request, executable=executable)


def clean(
    paths: ProjectPaths,
    source: Path,
    answers: dict[str, Any],
    output: Path,
    *,
    executable: Path | None = None,
) -> dict[str, Any]:
    return run(
        paths,
        "--clean-source",
        {"input": str(source), "answers": answers, "output": str(output)},
        executable=executable,
    )
