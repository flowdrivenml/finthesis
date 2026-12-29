"""``ft doctor``: whether this computer is ready."""

import argparse
import json
from pathlib import Path

from forge.cli.environment import add_database_options
from forge.shared.terminal.console import create_console
from forge.shared.terminal.doctor import render_doctor
from forge.startup.diagnostics import doctor


def configure(parser: argparse.ArgumentParser) -> None:
    add_database_options(parser)


def run_doctor(
    *, project_root: Path | None, config_file: Path | None, testing: bool, as_json: bool
) -> int:
    report = doctor(project_root=project_root, config_file=config_file, testing=testing)
    if as_json:
        print(json.dumps(report.payload(), indent=2, ensure_ascii=False))
    else:
        render_doctor(create_console(report.presentation), report)
    return report.exit_code
