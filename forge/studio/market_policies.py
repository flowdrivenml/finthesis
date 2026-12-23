"""Constrain Studio policy edits to managed, reviewed ranking configurations."""

import tomllib
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, cast

import tomlkit
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from tomlkit.exceptions import TOMLKitError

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
    return {
        "names": names,
        "template": policy.TEMPLATE,
        "template_policy": structured(policy.TEMPLATE)["policy"],
        "presets": STANDARD_POLICIES,
    }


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


class StructuredPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    version: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")
    document: dict[str, Any]


_KNOWN_POLICY_KEYS = {
    "version",
    "metric",
    "volume_unit",
    "group_by",
    "exchanges",
    "markets",
    "instruments",
    "max_age_seconds",
    "max_window_skew_seconds",
    "comparison_currency",
    "estimates",
    "allow_partial_universe",
    "manual_preferences",
    "conversion",
    "conversion_rates",
    "conversion_as_of",
    "conversion_source",
}

_KNOWN_CONVERSION_KEYS = {
    "automatic",
    "max_price_age_seconds",
    "max_leg_skew_seconds",
    "max_hops",
    "bridge_assets",
    "prefer_same_exchange",
    "allow_cross_exchange",
    "allow_mixed_exchanges",
    "source_exchanges",
    "equivalent_currencies",
    "manual_rates",
    "valuation",
}

_VOLUME_FORBIDDEN_KEYS = (
    "conversion",
    "conversion_rates",
    "conversion_as_of",
    "conversion_source",
    "comparison_currency",
)


def _jsonify(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonify(v) for k, v in cast(dict[Any, Any], value).items()}
    if isinstance(value, list):
        return [_jsonify(v) for v in cast(list[Any], value)]
    return value


def structured(text: str) -> dict[str, object]:
    """Parse a ranking policy into structured JSON while preserving exact values and unknown keys."""
    checked_text = checked(text)
    try:
        raw = tomllib.loads(checked_text)
        model = policy.RankingPolicy.model_validate(raw)
    except (ValidationError, tomllib.TOMLDecodeError) as exc:
        raise HTTPException(422, reason(exc)) from exc
    document = policy.policy_document(model)
    unknown_top = sorted(k for k in raw if k not in _KNOWN_POLICY_KEYS)
    unknown_conv: list[str] = []
    if isinstance(raw.get("conversion"), dict):
        unknown_conv = sorted(
            k for k in cast(dict[str, Any], raw["conversion"]) if k not in _KNOWN_CONVERSION_KEYS
        )
    # Preserve exact Decimal string forms from manual_rates and conversion_rates
    raw_rates = raw.get("conversion_rates")
    if isinstance(raw_rates, dict) and "conversion_rates" in document:
        document["conversion_rates"] = {
            k: str(v) for k, v in cast(dict[str, Any], raw_rates).items()
        }
    if model.metric != "volume" and isinstance(document.get("conversion"), dict):
        conv_doc = cast(dict[str, Any], document["conversion"])
        raw_conv = cast(dict[str, Any], raw.get("conversion", {}))
        raw_manual = raw_conv.get("manual_rates")
        if isinstance(raw_manual, dict) and isinstance(conv_doc.get("manual_rates"), dict):
            for key, entry in cast(dict[str, Any], raw_manual).items():
                if isinstance(entry, dict) and key in conv_doc["manual_rates"]:
                    conv_doc["manual_rates"][key]["rate"] = str(
                        cast(dict[str, Any], entry).get(
                            "rate", conv_doc["manual_rates"][key]["rate"]
                        )
                    )
    return {
        "policy": _jsonify(document),
        "unknown_fields": [
            *unknown_top,
            *(f"conversion.{k}" for k in unknown_conv),
        ],
        "has_legacy_rates": bool(model.conversion_rates),
    }


def _to_toml_value(value: Any) -> Any:
    if isinstance(value, bool) or isinstance(value, int) or isinstance(value, float):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        arr = tomlkit.array()
        for item in cast(list[Any], value):
            arr.append(_to_toml_value(item))  # pyright: ignore[reportUnknownMemberType]
        return arr
    if isinstance(value, dict):
        tbl = tomlkit.table()
        for k, v in cast(dict[str, Any], value).items():
            if v is not None:
                tbl[k] = _to_toml_value(v)
        return tbl
    return value


def _clean_document(document: dict[str, Any]) -> dict[str, Any]:
    data = dict(document)
    if data.get("metric") == "volume":
        for key in _VOLUME_FORBIDDEN_KEYS:
            data.pop(key, None)
        data.pop("manual_preferences", None)
        data["volume_unit"] = "base_asset"
        data["group_by"] = "base_asset"
    else:
        data.pop("volume_unit", None)
        data.pop("group_by", None)
        if not data.get("conversion_rates"):
            data.pop("conversion_rates", None)
        if not data.get("conversion_as_of"):
            data.pop("conversion_as_of", None)
        if not data.get("conversion_source"):
            data.pop("conversion_source", None)
        conv = data.get("conversion")
        if isinstance(conv, dict):
            cleaned_conv = {k: v for k, v in cast(dict[str, Any], conv).items() if v is not None}
            manual = cleaned_conv.get("manual_rates")
            if isinstance(manual, dict) and not manual:
                cleaned_conv.pop("manual_rates", None)
            elif isinstance(manual, dict):
                cleaned_manual: dict[str, Any] = {}
                for code, entry in cast(dict[str, Any], manual).items():
                    if isinstance(entry, dict):
                        cleaned_manual[code] = {
                            "rate": str(cast(dict[str, Any], entry).get("rate", "")),
                            "as_of": str(cast(dict[str, Any], entry).get("as_of", "")),
                            "source": str(cast(dict[str, Any], entry).get("source", "")),
                        }
                cleaned_conv["manual_rates"] = cleaned_manual
            data["conversion"] = cleaned_conv
    return data


def _update_table(target: Any, source: dict[str, Any], *, is_root: bool = False) -> None:
    if is_root and source.get("metric") == "volume":
        for key in _VOLUME_FORBIDDEN_KEYS:
            if key in target:
                del target[key]
    for key, val in source.items():
        if val is None:
            if key in target:
                del target[key]
            continue
        if isinstance(val, dict):
            val_dict = cast(dict[str, Any], val)
            if key in target and isinstance(target[key], dict):
                # Replace manual_rates/conversion_rates dictionaries cleanly so deleted keys are removed.
                if key in {"manual_rates", "conversion_rates"}:
                    new_tbl = tomlkit.table()
                    for sub_k, sub_v in val_dict.items():
                        new_tbl[sub_k] = _to_toml_value(sub_v)
                    if new_tbl:
                        target[key] = new_tbl
                    else:
                        del target[key]
                else:
                    _update_table(target[key], val_dict)
            elif val_dict:
                target[key] = _to_toml_value(val_dict)
        else:
            target[key] = _to_toml_value(val)


def render_toml(
    document: dict[str, Any], *, original: str | None = None
) -> tuple[str, dict[str, object]]:
    """Validate and serialize a structured policy document back to TOML losslessly."""
    cleaned = _clean_document(document)
    try:
        validated = policy.RankingPolicy.model_validate(cleaned)
    except ValidationError as exc:
        raise HTTPException(422, reason(exc)) from exc
    if original is not None:
        try:
            doc = tomlkit.parse(checked(original))
        except TOMLKitError as exc:
            raise HTTPException(422, "Existing policy TOML could not be parsed.") from exc
    else:
        doc = tomlkit.document()
    _update_table(doc, cleaned, is_root=True)
    # Also remove optional keys explicitly cleared on edit
    if validated.metric == "volume":
        for key in _VOLUME_FORBIDDEN_KEYS:
            if key in doc:
                del doc[key]
    else:
        for opt_key in (
            "volume_unit",
            "group_by",
            "conversion_rates",
            "conversion_as_of",
            "conversion_source",
        ):
            if opt_key not in cleaned and opt_key in doc:
                del doc[opt_key]
        if "conversion" in doc and isinstance(doc["conversion"], dict):
            conv_tbl = doc["conversion"]
            conv_clean = cast(dict[str, Any], cleaned.get("conversion", {}))
            for opt_conv in ("max_price_age_seconds", "max_leg_skew_seconds", "manual_rates"):
                if opt_conv not in conv_clean and opt_conv in conv_tbl:
                    del conv_tbl[opt_conv]
    rendered = tomlkit.dumps(doc)
    checked(rendered)
    # Re-verify round-trip validation matches
    parsed = policy.RankingPolicy.model_validate(tomllib.loads(rendered))
    return rendered, policy.policy_document(parsed)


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
