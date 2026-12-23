"""Planner semantics with a fake uv, so no interpreter or index is needed."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from forge.lab.environments import management, planning
from forge.shared.errors import FinThesisError

PROJECT = "finthesis @ file:///checkout"


class Fake:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.installed: dict[str, str] = {}
        self.requested: tuple[str, ...] = ()
        self.resolves: list[dict[str, str]] = []
        self.validates: list[dict[str, str]] | None = None
        self.commands: list[tuple[str, ...]] = []

        @contextmanager
        def locked(*_: object, **__: object) -> Iterator[None]:
            yield

        def load(*_: object) -> Any:
            packages = tuple(sorted(f"{n}=={v}" for n, v in self.installed.items()))
            return SimpleNamespace(
                id="env",
                name="research",
                revision="one",
                lock=SimpleNamespace(python="3.13", packages=packages, requested=self.requested),
            )

        def run_uv(*args: str, **_: object) -> str:
            self.commands.append(args)
            changes = self.validates if "--exact" in args else self.resolves
            return json.dumps({"changes": changes or []})

        monkeypatch.setattr(planning, "locked", locked)
        monkeypatch.setattr(planning, "load", load)
        monkeypatch.setattr(planning, "interpreter", lambda *_: Path("/nowhere/bin/python"))
        monkeypatch.setattr(management, "source_checkout", lambda _: Path("/checkout"))
        monkeypatch.setattr(
            management,
            "read_inventory",
            lambda *_: (PROJECT, list(load().lock.packages)),
        )
        monkeypatch.setattr(management, "managed_names", lambda _: {"ruff"})
        monkeypatch.setattr(management, "managed_requirements", lambda _: ["ruff>=0.1"])
        monkeypatch.setattr(management, "run_uv", run_uv)

    def preview(self, **kwargs: Any) -> planning.PackagePreview:
        return planning.preview(SimpleNamespace(), "env", **kwargs)  # type: ignore[arg-type]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    return Fake(monkeypatch)


def change(name: str, action: str, version: str = "") -> dict[str, str]:
    return {"name": name, "action": action, "version": version}


@pytest.mark.parametrize(
    "requirement", ["requests<3,>=2.30", "numpy<3", "scipy>=1.14", "polars~=1.20", "pandas==2.2.3"]
)
def test_selecting_by_name_keeps_the_saved_constraint(fake: Fake, requirement: str) -> None:
    name = requirement.split("<")[0].split(">")[0].split("~")[0].split("=")[0]
    version = {"requests": "2.31.0", "numpy": "2.0.0", "scipy": "1.15.0"}.get(name, "1.21.0")
    version = "2.2.3" if name == "pandas" else version
    fake.installed, fake.requested = {name: version}, (requirement,)

    plan = fake.preview(requirements=[name], upgrade=[name])

    assert plan.requirements == []
    install = next(c for c in fake.commands if "--exact" not in c)
    assert str(planning.Requirement(requirement)) in [
        str(planning.Requirement(a)) for a in install if a.startswith(name)
    ]


def test_dropping_a_constraint_is_explicit_and_visible(fake: Fake) -> None:
    fake.installed, fake.requested = {"requests": "2.31.0"}, ("requests<3,>=2.30",)

    plan = fake.preview(requirements=["requests"], unconstrain=["requests"])

    assert plan.changes == []
    (shown,) = plan.requirements
    assert (shown.name, shown.current, shown.proposed) == (
        "requests",
        "requests<3,>=2.30",
        "requests",
    )
    assert "No dependency changes are needed." not in plan.messages
    assert planning._PLANS[plan.plan_id].requested == ("requests",)


def test_similar_names_keep_their_own_requirements(fake: Fake) -> None:
    fake.installed = {"requests": "2.31.0", "requests-toolbelt": "1.0.0"}
    fake.requested = ("requests-toolbelt<2", "requests>=2")

    plan = fake.preview(requirements=["requests==2.31.0"])

    assert [(c.name, c.current, c.proposed) for c in plan.requirements] == [
        ("requests", "requests>=2", "requests==2.31.0")
    ]


def test_install_update_and_removal_resolve_as_one_set(fake: Fake) -> None:
    fake.installed = {"alpha": "1.0", "beta": "1.0"}
    fake.requested = ("alpha", "beta")
    fake.resolves = [
        change("beta", "uninstalled", "1.0"),
        change("beta", "installed", "2.0"),
        change("gamma", "installed", "1.0"),
    ]
    fake.validates = [*fake.resolves, change("alpha", "uninstalled", "1.0")]

    plan = fake.preview(requirements=["beta", "gamma"], upgrade=["beta"], remove=["alpha"])

    assert {(c.name, c.action) for c in plan.changes} == {
        ("alpha", "remove"),
        ("beta", "upgrade"),
        ("gamma", "install"),
    }
    assert planning._PLANS[plan.plan_id].packages == ("beta==2.0", "gamma==1.0")


@pytest.mark.parametrize(
    ("validated", "reason"),
    [
        ([change("alpha", "uninstalled"), change("delta", "installed", "1.0")], "changed"),
        ([], "still required"),
        ([change("alpha", "uninstalled"), change("alpha", "installed", "1.0")], "still required"),
    ],
)
def test_unexpected_resolver_changes_are_rejected(
    fake: Fake, validated: list[dict[str, str]], reason: str
) -> None:
    fake.installed, fake.requested = {"alpha": "1.0", "beta": "1.0"}, ("alpha", "beta")
    fake.validates = validated

    with pytest.raises(FinThesisError, match=reason):
        fake.preview(remove=["alpha"])


def test_managed_packages_are_a_noop_or_explained(fake: Fake) -> None:
    fake.installed = {"ruff": "0.17.3"}

    plan = fake.preview(requirements=["ruff"])
    assert plan.messages == ["ruff 0.17.3 is already installed and managed by FinThesis."]
    assert plan.changes == [] and plan.requirements == []

    with pytest.raises(FinThesisError, match="ruff 0.17.3 is managed.*ruff==0.0.1"):
        fake.preview(requirements=["ruff==0.0.1"])
