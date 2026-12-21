"""Composable requests compiled to the historical recipe schemas."""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self

from forge.historical.archives.config import AcquisitionConfig, AcquisitionInterval, ArchiveRequest
from forge.historical.archives.sources.exchanges import validate_request
from forge.historical.authoring import publish_new
from forge.historical.merge.config import TimelineOrdering
from forge.historical.pipelines.config import MergeOptions, NormalizeOptions, PipelineRecipe
from forge.shared.config.library import config_filename
from forge.shared.config.toml import dumps
from forge.shared.errors import FinThesisError
from forge.workflows.models import (
    Family,
    RecipeModel,
    WorkflowError,
    check_timestamp,
    family_of,
    parse_model,
    workflow_errors,
)
from forge.workflows.results import Observer, Result
from forge.workflows.session import Monitor, Session

type StreamKind = Literal["trades", "order_book_l2"]
type Market = Literal["spot", "linear", "inverse", "option"]
type Kind = Literal["spot", "perpetual", "future", "option"]
type Boundary = str | datetime


def _instant(value: Boundary) -> datetime:
    if isinstance(value, datetime):
        return value
    check_timestamp(value)
    try:
        instant = datetime.fromisoformat(value)
    except ValueError as exc:
        raise WorkflowError("Use an ISO date or timezone-aware datetime.") from exc
    return instant.replace(tzinfo=UTC) if re.fullmatch(r"\d{4}-\d\d-\d\d", value) else instant


def _requests(
    exchange: str,
    market: Market,
    instruments: Sequence[str],
    streams: Sequence[StreamKind],
    instrument_type: Kind | None,
) -> list[ArchiveRequest]:
    if not instruments or not streams or isinstance(instruments, str) or isinstance(streams, str):
        raise WorkflowError("Provide nonempty sequences of instruments and streams.")
    kind = instrument_type or ("perpetual" if market in ("linear", "inverse") else market)
    requests: list[ArchiveRequest] = []
    seen: set[ArchiveRequest] = set()
    try:
        for symbol in instruments:
            for stream in streams:
                request = ArchiveRequest.model_validate(
                    {
                        "exchange": exchange,
                        "market_category": market,
                        "instrument_type": kind,
                        "data_type": stream,
                        "scope": {"kind": "instrument", "identifier": symbol},
                    }
                )
                validate_request(request)
                if request in seen:
                    raise WorkflowError("Archive requests must be unique.")
                seen.add(request)
                requests.append(request)
    except (ValueError, FinThesisError) as exc:
        raise WorkflowError(str(exc)) from exc
    return requests


def references(
    reference_stream_ids: Sequence[str] | None, reference_publication_id: int | None
) -> dict[str, object]:
    payload: dict[str, object] = {"reference_publication_id": reference_publication_id}
    if isinstance(reference_stream_ids, str):
        raise WorkflowError("Provide a sequence of reference stream IDs.")
    if reference_stream_ids is not None:
        payload["reference_stream_ids"] = list(reference_stream_ids)
    return payload


def _rate(value: float | None) -> float | None:
    if value is not None and (not math.isfinite(value) or value <= 0):
        raise WorkflowError("Requests per second must be positive and finite.")
    return value


@dataclass(frozen=True, slots=True)
class Recipe:
    """Immutable TOML snapshot bound to one workspace. No execution during construction."""

    _session: Session = field(repr=False)
    family: Family
    _text: str = field(repr=False)
    name: str = "python"
    _loaded: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        with workflow_errors("parse"):
            config_filename(self.name)
            _ = self.model

    @property
    def model(self) -> RecipeModel:
        """Read a fresh domain model. Editing a returned list cannot change this recipe."""
        with workflow_errors("parse"):
            return parse_model(self.family, self._text)

    @classmethod
    def build(cls, session: Session, model: RecipeModel, name: str = "python") -> Self:
        with workflow_errors("serialize"):
            return cls(session, family_of(model), dumps(model.model_dump(exclude_none=True)), name)

    def to_toml(self) -> str:
        """Return the exact UTF-8 source submitted to the workflow service."""
        return self._text

    def export(self, path: Path) -> Path:
        """Publish a new recipe file atomically. Never overwrites an existing file."""
        with workflow_errors("export"):
            return publish_new(path, self._text)

    async def validate(self) -> Result:
        """Run service validation, including upstream checks where supported."""
        return await self._session.invoke(
            self.family, "validate", self.name, text=self._text, loaded=self._loaded
        )

    async def inspect(self) -> Result:
        """Inspect external sources and samples before import or registration."""
        if self.family not in {"import", "registration"}:
            raise WorkflowError("Source inspection requires an import or registration recipe.")
        return await self._session.invoke(
            self.family, "inspect", self.name, text=self._text, loaded=self._loaded
        )

    async def map(
        self,
        *,
        refresh: bool = False,
        requests_per_second: float | None = None,
        progress: Observer = None,
    ) -> Result:
        """Discover remote archives for an acquisition, without downloading them."""
        if self.family != "acquisition":
            raise WorkflowError("Mapping requires an acquisition recipe.")
        return await self._session.invoke(
            self.family,
            "map",
            self.name,
            text=self._text,
            loaded=self._loaded,
            progress=progress,
            options={"refresh": refresh, "rate": _rate(requests_per_second) or 0},
        )

    async def plan(
        self, *, verify_local: bool = False, limit: int = 100, progress: Observer = None
    ) -> Result:
        """Plan or dry-prepare. Registration planning retains frozen evidence."""
        if self.family != "acquisition" and (verify_local or limit != 100):
            raise WorkflowError("Local verification and limit are acquisition plan options.")
        return await self._session.invoke(
            self.family,
            "plan",
            self.name,
            text=self._text,
            loaded=self._loaded,
            progress=progress,
            options={"verify_local": verify_local, "limit": limit},
        )

    async def prepare(self, *, progress: Observer = None) -> Result:
        """Prepare a standalone Engine batch or job without executing it."""
        if self.family not in {"normalize", "merge", "convert"}:
            raise WorkflowError("Only normalization, merge and conversion prepare standalone jobs.")
        return await self._session.invoke(
            self.family,
            "prepare",
            self.name,
            text=self._text,
            loaded=self._loaded,
            progress=progress,
        )

    async def run(
        self,
        *,
        progress: Observer = None,
        monitor: Monitor = None,
        stop_after: Literal["normalize.prepare"] | None = None,
        refresh: bool = False,
        requests_per_second: float | None = None,
        allow_partial: bool = False,
    ) -> Result:
        """Execute explicitly. Cancel the awaiting task to request cooperative shutdown.

        For Rust processing, monitor="terminal" requests a separate native monitor.
        The default leaves terminal output untouched. Check Result.warnings if launch fails.
        """
        if stop_after is not None and (
            self.family != "pipeline" or stop_after != "normalize.prepare"
        ):
            raise WorkflowError("Only a pipeline can stop after normalize.prepare.")
        if self.family != "acquisition" and (refresh or requests_per_second is not None):
            raise WorkflowError("Refresh and request budgets require an acquisition.")
        if self.family != "normalize" and allow_partial:
            raise WorkflowError("Only standalone normalization supports partial execution.")
        return await self._session.invoke(
            self.family,
            "run",
            self.name,
            text=self._text,
            loaded=self._loaded,
            progress=progress,
            monitor=monitor,
            options={
                "stop_after": stop_after or "",
                "refresh": refresh,
                "rate": _rate(requests_per_second) or 0,
                "allow_partial": allow_partial,
            },
        )

    def convert(
        self,
        *,
        target: str,
        max_staleness_ns: int,
        reference_stream_ids: Sequence[str] | None = None,
        reference_publication_id: int | None = None,
    ) -> "Recipe":
        """Add quote conversion to a merged pipeline, preserving reference-selection semantics."""
        model = self.model
        if not isinstance(model, PipelineRecipe) or model.convert is not None:
            raise WorkflowError("Choose a pipeline without a conversion policy.")
        payload = model.model_dump()
        payload["convert"] = {
            "target_quote": target,
            "max_staleness_ns": max_staleness_ns,
            **references(reference_stream_ids, reference_publication_id),
        }
        with workflow_errors("convert"):
            return self.build(self._session, PipelineRecipe.model_validate(payload), self.name)


@dataclass(frozen=True, slots=True)
class Pipeline:
    """Start a pipeline by defining a common half-open UTC interval."""

    _session: Session = field(repr=False)

    def acquire(
        self,
        *,
        exchange: str,
        market: Market,
        instruments: Sequence[str],
        streams: Sequence[StreamKind],
        start: Boundary,
        end: Boundary,
        instrument_type: Kind | None = None,
    ) -> "Inputs":
        """Date-only strings select UTC midnight. Other timestamps require an offset."""
        try:
            interval = AcquisitionInterval(start=_instant(start), end=_instant(end))
        except ValueError as exc:
            raise WorkflowError(str(exc)) from exc
        return Inputs(
            self._session,
            interval,
            tuple(_requests(exchange, market, instruments, streams, instrument_type)),
        )


@dataclass(frozen=True, slots=True)
class Inputs:
    """Selected requests. Include more markets, or stop at a standalone acquisition."""

    _session: Session = field(repr=False)
    interval: AcquisitionInterval
    requests: tuple[ArchiveRequest, ...] = field(repr=False)

    def include(
        self,
        *,
        exchange: str,
        market: Market,
        instruments: Sequence[str],
        streams: Sequence[StreamKind],
        instrument_type: Kind | None = None,
    ) -> Self:
        """Add instruments or a second exchange on the same interval."""
        more = _requests(exchange, market, instruments, streams, instrument_type)
        if not set(self.requests).isdisjoint(more):
            raise WorkflowError("Archive requests must be unique.")
        return type(self)(self._session, self.interval, (*self.requests, *more))

    def acquisition(self) -> Recipe:
        """Get a download-only recipe for these inputs."""
        return Recipe.build(
            self._session, AcquisitionConfig(interval=self.interval, requests=list(self.requests))
        )

    def normalize(self, *, ranking_policy: str = "turnover") -> "Normalization":
        with workflow_errors("normalize"):
            return Normalization(
                self._session, self, NormalizeOptions(ranking_policy=ranking_policy)
            )


@dataclass(frozen=True, slots=True)
class Normalization:
    """Normalization policy for selected requests. Merging completes the pipeline."""

    _session: Session = field(repr=False)
    inputs: Inputs
    options: NormalizeOptions

    def merge(self, *, timeline_ordering: TimelineOrdering | None = None) -> Recipe:
        """Compile to the standard pipeline. No jobs are launched."""
        with workflow_errors("merge"):
            return Recipe.build(
                self._session,
                PipelineRecipe(
                    version=2,
                    interval=self.inputs.interval,
                    requests=list(self.inputs.requests),
                    normalize=self.options,
                    merge=MergeOptions(timeline_ordering=timeline_ordering),
                ),
            )
