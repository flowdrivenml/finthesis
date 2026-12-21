"""Constrain Studio policy edits to managed, reviewed ranking configurations."""

import tomllib
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.historical.authoring import publish_new, recipe_writer, replace_reviewed
from forge.markets.ranking import policy
from forge.markets.ranking.workflow import STANDARD_POLICIES, reason
from forge.shared.config.library import config_filename, list_config_names
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text
from forge.studio.operation_recipes import SENSITIVE, Source

type Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")]
LIMIT = 65536


class PolicyDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Name
    version: str = Field(pattern=r"^([a-f0-9]{64})?$")
    text: str = Field(min_length=1, max_length=LIMIT)


class PublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["build", "update"]
    name: Name | None = None
    version: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    def names(self) -> tuple[str, ...]:
        if not self.name and self.action == "build":
            raise HTTPException(422, "Select a stored policy to build.")
        if self.name and self.action == "update" and self.name not in STANDARD_POLICIES:
            raise HTTPException(422, "Select a preset for a full statistics update.")
        return (self.name,) if self.name else STANDARD_POLICIES


class DeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["delete"]
    selector: Name | None = None
    all_snapshots: bool = False


def directory(paths: ProjectPaths) -> Path:
    root = paths.config_dir / "markets/rankings"
    if root.resolve() != root:
        raise HTTPException(409, "Choose a managed policy library without symbolic links.")
    return root


def library(paths: ProjectPaths) -> dict[str, object]:
    root = directory(paths)
    names = [n for n in list_config_names(root) if not (root / config_filename(n)).is_symlink()]
    return {"names": names, "template": policy.TEMPLATE, "presets": STANDARD_POLICIES}


def checked(text: str) -> str:
    if (
        len(text.encode()) > LIMIT
        or SENSITIVE.search(text)
        or safe_text(text, multiline=True) != text
    ):
        raise HTTPException(
            422, "Use a policy under 64 KiB without credentials or control characters."
        )
    return text


def load(paths: ProjectPaths, name: str) -> Source:
    path = directory(paths) / config_filename(name)
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise HTTPException(409, "Select an existing, regular managed policy.")
    try:
        with path.open("rb") as stream:
            content = stream.read(LIMIT + 1)
        checked(content.decode())
    except (OSError, UnicodeError) as exc:
        raise HTTPException(409, "Check that this policy is a readable UTF-8 file.") from exc
    return Source(path, content)


def validate(text: str) -> dict[str, object]:
    try:
        value = policy.RankingPolicy.model_validate(tomllib.loads(checked(text)))
    except (ValidationError, tomllib.TOMLDecodeError) as exc:
        raise HTTPException(422, reason(exc)) from exc
    return policy.policy_document(value)


def inspect(paths: ProjectPaths, draft: PolicyDraft) -> dict[str, object]:
    path = directory(paths) / config_filename(draft.name)
    if draft.version:
        if load(paths, draft.name).digest != draft.version:
            raise HTTPException(409, "Policy changed. Open the latest version before saving.")
    elif path.exists() or path.is_symlink():
        raise HTTPException(409, "Choose an unused policy name.")
    return {"policy": draft.name, **validate(draft.text)}


def save(paths: ProjectPaths, draft: PolicyDraft) -> None:
    inspect(paths, draft)
    path = directory(paths) / config_filename(draft.name)
    if not draft.version:
        publish_new(path, draft.text)
        return
    with recipe_writer(path):
        source = load(paths, draft.name)
        if source.digest != draft.version:
            raise HTTPException(409, "Policy changed. Open the latest version before saving.")
        replace_reviewed(path, source.submitted, draft.text)


def publications(paths: ProjectPaths, request: PublishRequest) -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in request.names():
        source = load(paths, name)
        if request.version and request.version != source.digest:
            raise HTTPException(
                409, "The displayed policy changed. Reload the policy and review it again."
            )
        validate(source.submitted.decode())
        versions[name] = source.digest
    return versions
