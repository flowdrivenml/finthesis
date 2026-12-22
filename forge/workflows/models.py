"""Public recipe types and lossless input handling shared by Python and Studio."""

import re
import tomllib
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, Literal, cast

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT, DateTime, InlineTable, Table

from forge.historical.archives.config import AcquisitionConfig
from forge.historical.conversion import recipes as conversion
from forge.historical.conversion.recipes import Recipe as ConversionRecipe
from forge.historical.imports.models import ImportConfig
from forge.historical.merge.config import DerivedRecipe
from forge.historical.merge.service import Recipe as MergeRecipe
from forge.historical.normalization.config import (
    ExactRecipe,
    NormalizationRecipe,
    PreparationRequest,
)
from forge.historical.pipelines.config import PipelineRecipe
from forge.historical.registration.models import Recipe as RegistrationRecipe
from forge.shared.config.library import config_filename
from forge.shared.errors import FinThesisError

type Family = Literal[
    "pipeline", "acquisition", "normalize", "merge", "convert", "import", "registration"
]
type RecipeModel = (
    PipelineRecipe
    | AcquisitionConfig
    | NormalizationRecipe
    | ExactRecipe
    | PreparationRequest
    | DerivedRecipe
    | MergeRecipe
    | ConversionRecipe
    | RegistrationRecipe
    | ImportConfig
)
FAMILIES: dict[Family, tuple[str, str]] = {
    "pipeline": ("pipeline", "pipeline"),
    "acquisition": ("acquisition", "acquisition"),
    "normalize": ("normalization", "normalize"),
    "merge": ("merge", "merge"),
    "convert": ("conversion", "convert"),
    "import": ("import", "acquisition import"),
    "registration": ("import/registration", "acquisition register"),
}
SENSITIVE = re.compile(
    r"(?i)password|credential|authorization|secret|token|\bdsn\b|database_url|api[-_ ]?key|cookie|://[^\s]+@"
)


class WorkflowError(FinThesisError):
    """An invalid request or service failure. Retained runs can be inspected by ID."""

    def __init__(self, message: str, *, action: str | None = None, run_id: str | None = None):
        super().__init__(message)
        self.action = action
        self.run_id = run_id


@contextmanager
def workflow_errors(action: str) -> Generator[None]:
    """Expose predictable failures without hiding programming or cancellation errors."""
    try:
        yield
    except WorkflowError:
        raise
    except (FinThesisError, ValueError, OSError) as exc:
        raise WorkflowError(str(exc), action=action) from exc


def check_timestamp(raw: str) -> None:
    if re.search(r"\d{2}:?\d{2}:?\d{2}[.,]\d{6}\d*[1-9]", raw):
        raise WorkflowError("Use at most microsecond precision for datetime boundaries.")


def _check_bounds(node: Any) -> None:
    # tomllib and datetime.fromisoformat silently discard sub-microsecond digits.
    if isinstance(node, (tomlkit.TOMLDocument, Table, InlineTable)):
        for name, value in cast(dict[str, Any], node).items():
            if name in {"start", "end", "as_of", "fetched_at", "valid_from", "valid_to"}:
                if isinstance(value, DateTime):
                    check_timestamp(value.as_string())
                elif isinstance(value, str):
                    check_timestamp(value)
            _check_bounds(value)
    elif isinstance(node, (AoT, list)):
        for item in cast(list[Any], node):
            _check_bounds(item)


def check_bounds(text: str) -> None:
    """Check original timestamp tokens before parsing the document."""
    try:
        _check_bounds(tomlkit.parse(text))
    except (ValueError, RecursionError, TOMLKitError) as error:
        raise WorkflowError("Check TOML syntax in the source editor.") from error


def family_of(model: RecipeModel) -> Family:
    """The managed library for a domain recipe."""
    if isinstance(model, PipelineRecipe):
        return "pipeline"
    if isinstance(model, AcquisitionConfig):
        return "acquisition"
    if isinstance(model, (ExactRecipe, NormalizationRecipe, PreparationRequest)):
        return "normalize"
    if isinstance(model, (MergeRecipe, DerivedRecipe)):
        return "merge"
    if isinstance(model, ConversionRecipe):
        return "convert"
    if isinstance(model, RegistrationRecipe):
        return "registration"
    return "import"


def parse_model(family: Family, text: str) -> RecipeModel:
    """Dispatch to the domain schemas. Source bindings are resolved during validation."""
    check_bounds(text)
    value = tomllib.loads(text)
    if family == "pipeline":
        return PipelineRecipe.model_validate(value)
    if family == "acquisition":
        return AcquisitionConfig.model_validate(value)
    if family == "normalize":
        if "archive_pins" in value:
            return ExactRecipe.model_validate(value)
        if "job_id" in value or "inputs" in value:
            return PreparationRequest.model_validate(value)
        return NormalizationRecipe.model_validate(value)
    if family == "merge":
        if "dataset_ids" in value:
            return MergeRecipe.model_validate(value)
        derived = DerivedRecipe.model_validate(value)
        config_filename(derived.selection.source)
        return derived
    if family == "convert":
        model = ConversionRecipe.model_validate(value)
        if isinstance(model.source, conversion.Source):
            config_filename(model.source.reference)
        return model
    if family == "registration":
        return RegistrationRecipe.model_validate(value)
    if family == "import":
        return ImportConfig.model_validate(value)
    raise WorkflowError("Choose a supported recipe family.")


def saved_recipe_python(
    family: Family,
    name: str,
    *,
    testing: bool,
    registry_id: str,
    expected_sha256: str | None = None,
) -> str:
    """Return concise Python that loads a saved managed recipe with revision verification."""
    from uuid import UUID

    config_filename(name)
    if type(testing) is not bool or str(UUID(registry_id)) != registry_id:
        raise WorkflowError("Choose a verified registry.")
    if expected_sha256 is not None and (
        len(expected_sha256) != 64
        or not all(ch in "0123456789abcdef" for ch in expected_sha256)
    ):
        raise WorkflowError("Invalid recipe revision digest.")
    load_args = f"{family!r}, {name!r}"
    if expected_sha256 is not None:
        load_args += f", expected_sha256={expected_sha256!r}"
    return (
        "from forge.workflows import Workflows\n\n"
        f"ft = Workflows.open(testing={testing!r}, registry_id={registry_id!r})\n"
        f"recipe = ft.load({load_args})\n"
    )


def recipe_python(family: Family, text: str, *, testing: bool, registry_id: str, name: str) -> str:
    """Return inert Python source for an exact, reviewed recipe and registry."""
    from uuid import UUID

    if SENSITIVE.search(text):
        raise WorkflowError("Remove private settings before exporting Python.")
    config_filename(name)
    if type(testing) is not bool or str(UUID(registry_id)) != registry_id:
        raise WorkflowError("Choose a verified registry.")
    parse_model(family, text)
    if '"""' not in text and "\r" not in text and "\\" not in text and not text.endswith('"'):
        return (
            "from forge.workflows import Workflows\n\n"
            f'RECIPE_TOML = """\\\n{text}"""\n\n'
            f"ft = Workflows.open(testing={testing!r}, registry_id={registry_id!r})\n"
            f"recipe = ft.parse({family!r}, RECIPE_TOML, name={name!r})\n"
        )
    lines = "\n".join(f"    {line!r}" for line in text.splitlines(keepends=True))
    return (
        "from forge.workflows import Workflows\n\n"
        f"ft = Workflows.open(testing={testing!r}, registry_id={registry_id!r})\n"
        f"recipe = ft.parse({family!r}, (\n{lines}\n), name={name!r})\n"
    )
