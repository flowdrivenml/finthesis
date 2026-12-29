"""Invented bars and a project, for the programs browser test, in its temporary home."""

from pathlib import Path

from forge.startup.context import build_context
from forge.tests.integration.programs_data import add_bars, project

context = build_context(project_root=Path.home() / "empty checkout", testing=True)
add_bars(context)
project(context, "momentum_study")
