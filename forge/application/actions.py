"""Allowed application operations and ownership requirements."""

from dataclasses import dataclass
from typing import Literal

Value = str | int | float | bool
Values = dict[str, Value]
type Effect = Literal["read", "write", "network", "engine", "guarded"]


@dataclass(frozen=True, slots=True)
class Action:
    key: str
    effect: Effect


EFFECTS: dict[str, Effect] = {
    "acquisition download": "network",
    "acquisition import inspect": "read",
    "acquisition import new": "write",
    "acquisition import plan": "read",
    "acquisition import run": "write",
    "acquisition import validate": "read",
    "acquisition list": "read",
    "acquisition map": "network",
    "acquisition new": "write",
    "acquisition plan": "read",
    "acquisition register inspect": "read",
    "acquisition register new": "write",
    "acquisition register plan": "write",
    "acquisition register run": "write",
    "acquisition register validate": "read",
    "acquisition sources": "read",
    "acquisition validate": "read",
    "canonical merge": "engine",
    "canonical merge prepare": "write",
    "canonical normalize": "engine",
    "canonical normalize prepare": "write",
    "convert list": "read",
    "convert new": "write",
    "convert prepare": "write",
    "convert run": "engine",
    "convert show": "read",
    "convert validate": "read",
    "engine build": "engine",
    "engine runtime": "read",
    "engine status": "read",
    "init": "network",
    "markets ensure": "network",
    "markets list": "read",
    "markets rank build": "write",
    "markets rank delete": "guarded",
    "markets rank list": "read",
    "markets rank new": "write",
    "markets rank show": "read",
    "markets rank update": "network",
    "markets rank validate": "read",
    "markets refresh": "network",
    "markets show": "read",
    "markets sync": "network",
    "merge list": "read",
    "merge new": "write",
    "merge prepare": "write",
    "merge register": "write",
    "merge run": "engine",
    "merge show": "read",
    "merge validate": "read",
    "normalize execute": "engine",
    "normalize list": "read",
    "normalize new": "write",
    "normalize prepare": "write",
    "normalize profiles add": "write",
    "normalize profiles inspect": "read",
    "normalize profiles list": "read",
    "normalize profiles new": "write",
    "normalize profiles register": "write",
    "normalize profiles sample": "read",
    "normalize profiles validate": "read",
    "normalize register": "write",
    "normalize run": "engine",
    "normalize show": "read",
    "normalize validate": "read",
    "pipeline list": "read",
    "pipeline new": "write",
    "pipeline plan": "read",
    "pipeline resume": "engine",
    "pipeline run": "engine",
    "pipeline status": "read",
    "pipeline validate": "read",
    "research replay": "engine",
}

BY_KEY = {key: Action(key, effect) for key, effect in EFFECTS.items()}


def read_only(action: Action, values: Values) -> bool:
    return action.effect == "read" or (
        action.key
        in {
            "normalize prepare",
            "normalize execute",
            "engine build",
            "merge prepare",
            "convert prepare",
        }
        and bool(values.get("dry_run"))
        and not values.get("from_acquisition")
    )


WORKFLOW_CONTROLS = {
    "acquisition": ("validate", "plan", "map", "download"),
    "acquisition import": ("inspect", "validate", "plan", "run"),
    "acquisition register": ("inspect", "validate", "plan", "run"),
    "normalize": ("validate", "prepare", "run"),
    "merge": ("validate", "prepare", "run"),
    "convert": ("validate", "prepare", "run"),
    "pipeline": ("validate", "plan", "run"),
}
