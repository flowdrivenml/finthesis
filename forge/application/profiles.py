"""Schema-driven edits and atomic updates of normalization profile drafts."""

from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import cast

import tomlkit
from tomlkit.exceptions import TOMLKitError

from forge.application.actions import Value, Values
from forge.application.controller import document
from forge.historical.authoring import recipe_writer, replace_reviewed
from forge.historical.profiles import service as profiles
from forge.historical.profiles.schema import load_schema
from forge.shared.config.toml import value
from forge.shared.documentation import SITE_URL
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    label: str
    choices: tuple[str, ...] = ()
    group: str = ""
    help: str = ""
    required_when: Callable[[Mapping[str, Value]], bool] | None = None
    visible_when: Callable[[Mapping[str, Value]], bool] | None = None
    documentation_url: str = ""

    def parse(self, raw: str) -> str:
        if raw and self.choices and raw not in self.choices:
            raise FinThesisError(f"Choose a supported {self.label.lower()}.")
        return raw


def draft_path(paths: ProjectPaths, profile_id: str) -> Path:
    profiles.identity(profile_id)
    return profiles.require_safe_path(
        paths, paths.engine_config_dir / "normalize/profile-drafts" / f"{profile_id}.toml"
    )


def clone_profile(paths: ProjectPaths, original: Path, profile_id: str) -> Path:
    exchange, instrument_type, market_category, kind = profiles.identity(profile_id).split(".")
    entry = profiles.inspect(original)
    if profile_id == entry["id"] or kind != str(entry["id"]).rsplit(".", 1)[1]:
        raise FinThesisError("Use a new profile ID with the same trades or depth kind.")
    if profiles.installed(paths, profile_id).exists():
        raise FinThesisError("A profile with that ID is already installed.")
    original_bytes = original.read_bytes()
    if sha256(original_bytes).hexdigest() != entry["sha256"]:
        raise FinThesisError("Source profile changed while cloning.")
    draft = tomlkit.parse(original_bytes.decode())
    draft["id"] = profile_id
    draft["exchange"] = exchange
    draft["instrument_type"] = instrument_type
    draft["market_category"] = market_category
    return profiles.write_draft(paths, profile_id, tomlkit.dumps(draft).encode())


def change_profile_field(source: bytes, key: str, text: str) -> str:
    if any(token in key for token in ("<", "[")):
        raise FinThesisError("Edit repeated mappings and dynamic source field names as TOML.")
    definition = tomlkit.parse(source.decode())
    parent = cast(MutableMapping[str, object], definition)
    *parents, leaf = key.split(".")
    for segment in parents:
        child = parent.get(segment)
        if not isinstance(child, MutableMapping):
            child = tomlkit.table()
            parent[segment] = child
        parent = cast(MutableMapping[str, object], child)
    if text:
        parent[leaf] = tomlkit.parse("value = " + text)["value"]
    elif leaf in parent:
        del parent[leaf]
    return tomlkit.dumps(definition)


def update_draft(path: Path, original: bytes, updated: str) -> None:
    with recipe_writer(path):
        replace_reviewed(path, original, updated)


def profile_form(
    definition: Mapping[str, object], profile_id: str
) -> tuple[tuple[Field, ...], Values]:
    """Expose concrete Rust schema fields and keep dynamic structures editable as TOML."""
    from functools import partial

    schema = load_schema()
    kind = profile_id.rsplit(".", 1)[1]
    fields: list[Field] = []
    preset: Values = {"profile": profile_id}
    fields.append(Field("profile", "Profile ID", group="Identity"))

    def applies(formats: frozenset[str], values: Mapping[str, Value]) -> bool:
        selected = values.get("source--format")
        return not selected or selected in formats

    for item in schema.parameters(profile_type=kind):
        path = item.path
        if path in {
            "id",
            "exchange",
            "instrument_type",
            "market_category",
            "schema_version",
            "kind",
        }:
            continue
        if (
            "<" in path
            or "[" in path
            or (item.children and path not in {"fields", "feeds", "normalization.rules"})
        ):
            continue
        variants = item.variants
        key = path.replace(".", "--")
        formats = frozenset(name for variant in variants for name in variant.source_formats)
        mandatory = frozenset(
            name
            for name in formats
            if all(
                variant.required == "required"
                for variant in variants
                if name in variant.source_formats
            )
        )
        options = (
            tuple(
                dict.fromkeys(
                    str(choice.value)
                    for variant in variants
                    for choice in variant.allowed_values
                    if isinstance(choice.value, str)
                )
            )
            if all(variant.control == "select" for variant in variants)
            else ()
        )
        current: object = definition
        for segment in path.split("."):
            current = document(current).get(segment)
        if options and isinstance(current, str) and current not in options:
            options = (*options, current)
        preset[key] = "" if current is None else str(current) if options else value(current)
        describe = tuple(
            dict.fromkeys(
                line
                for variant in variants
                for line in (
                    variant.description,
                    *(variant.constraints),
                    *(variant.dependencies),
                    *((f"Default: {variant.default}",) if variant.default is not None else ()),
                )
            )
        )
        group = (
            "Timestamp interpretation"
            if "timestamp" in path
            else "Normalization target"
            if path == "normalization.target"
            else "Trade interpretation"
            if item.section == "normalization" and kind == "trades"
            else "Depth interpretation"
            if item.section in {"normalization", "feeds"}
            else "Field mapping"
            if item.section == "fields"
            else "Record structure"
            if item.section == "source" and path != "source.format"
            else "Source format"
            if path == "source.format"
            else "Identity"
        )
        fields.append(
            Field(
                key,
                item.title,
                options,
                group=group,
                help="\n".join(describe),
                visible_when=partial(applies, formats) if path != "source.format" else None,
                required_when=partial(applies, mandatory) if mandatory else None,
                documentation_url=SITE_URL
                + "reference/configuration/profile-fields/#"
                + item.documentation.partition("#")[2],
            )
        )
    return tuple(fields), preset


def profile_form_candidate(
    original: bytes, fields: tuple[Field, ...], preset: Values, values: Values
) -> tuple[bytes, dict[str, str]]:
    updated = original
    issues: dict[str, str] = {}
    for field in fields:
        key = field.key
        if key == "profile" or key not in values or values[key] == preset[key]:
            continue
        current = values[key]
        try:
            updated = change_profile_field(
                updated,
                key.replace("--", "."),
                value(current) if field.choices and current else str(current),
            ).encode()
        except (ValueError, TOMLKitError) as error:
            issues[key] = str(error)
    return updated, issues
