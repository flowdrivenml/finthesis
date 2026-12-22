"""Public historical workflow entry point for Python scripts and managed notebooks."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Self

from forge.datasets import Dataset
from forge.datasets.catalog import ManagedRegistry
from forge.historical.archives.sources.capabilities import SourceCapability, source_capabilities
from forge.historical.archives.storage.files import disk
from forge.historical.conversion.evidence import inspect_publication_source
from forge.historical.merge.config import TimelineOrdering
from forge.historical.merge.service import publication_recipe
from forge.historical.normalization.batch import inspect_exact_archives
from forge.historical.normalization.prerequisites import prerequisites
from forge.markets import repository
from forge.markets.models import Exchange
from forge.markets.models import Market as ProviderMarket
from forge.markets.progress import ProgressCallback
from forge.shared.config.library import config_filename, list_config_names, resolve_config_file
from forge.shared.database.connection import database_connection, database_dsn, is_testing
from forge.shared.errors import FinThesisError
from forge.startup.context import build_context
from forge.workflows.canonical import Schemas
from forge.workflows.discovery import Catalogue, Datasets, Profiles, Runs
from forge.workflows.models import (
    FAMILIES,
    ConversionRecipe,
    ExactRecipe,
    Family,
    RecipeModel,
    WorkflowError,
    workflow_errors,
)
from forge.workflows.recipes import Boundary, Kind, Market, Pipeline, Recipe, StreamKind, references
from forge.workflows.results import Observer, Result
from forge.workflows.session import Monitor, Session, validate_monitor

if TYPE_CHECKING:
    from forge.markets.readiness import ScopeStatus


@dataclass(frozen=True, slots=True)
class InstrumentInfo:
    """A local catalogue entry with its canonical reference and original metadata."""

    symbol: str
    exchange: str
    market: str
    instrument_type: str
    reference: str
    metadata: dict[str, object] = field(repr=False)


class Workflows:
    """In-process adapter to the historical application services. Open with Workflows.open()."""

    def __init__(self, session: Session):
        self._session = session
        self.datasets = Datasets(session)
        self.runs = Runs(session)
        self.profiles = Profiles(session)
        self.catalogue = Catalogue(session)
        self.schemas = Schemas(session)

    @classmethod
    def open(
        cls,
        *,
        project_root: Path | None = None,
        testing: bool | None = None,
        registry_id: str | None = None,
    ) -> Self:
        """Bind to the managed notebook environment or an explicit workspace.

        Outside notebooks production is the default. The first async operation
        verifies and pins the SQLite UUID. No server or network is started.
        """
        try:
            managed = ManagedRegistry.current()
            if testing is not None and type(testing) is not bool:
                raise WorkflowError("Testing must be a boolean.")
            selected = (
                testing if testing is not None else (managed.testing if managed else is_testing())
            )
            if registry_id is None and managed:
                registry_id = managed.identity
            session = Session(
                build_context(project_root=project_root, testing=selected), managed, registry_id
            )
            session.check_environment()
        except (ValueError, FinThesisError, OSError) as exc:
            raise WorkflowError(str(exc)) from exc
        return cls(session)

    @property
    def project_root(self) -> Path:
        """Resolved checkout containing the managed configuration and examples."""
        return self._session.paths.root

    @property
    def testing(self) -> bool:
        return self._session.context.testing

    async def registry_id(self) -> str:
        """Verify and return this workspace's SQLite registry UUID."""
        async with self._session.scope() as identity:
            return identity

    def capabilities(self) -> tuple[SourceCapability, ...]:
        """Supported archive combinations, independent of provider availability."""
        return source_capabilities()

    async def exchanges(self) -> tuple[str, ...]:
        return tuple(sorted({item.exchange for item in self.capabilities()}))

    async def markets(self, *, exchange: str) -> tuple[str, ...]:
        return tuple(
            sorted(
                {item.market_category for item in self.capabilities() if item.exchange == exchange}
            )
        )

    async def instruments(
        self,
        *,
        exchange: str,
        market: str,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[InstrumentInfo, ...]:
        """Browse cached instruments. Call sync explicitly to refresh a provider scope."""
        async with (
            self._session.scope(),
            database_connection(database_dsn(self._session.paths.root)) as connection,
        ):
            entries = await repository.browse(
                connection,
                exchange=exchange,
                market=market,
                search=search,
                limit=limit,
                offset=offset,
            )
            return tuple(
                InstrumentInfo(
                    str(item["symbol"]),
                    str(item["exchange"]),
                    str(item["market_category"]),
                    str(item["instrument_type"]),
                    str(item["reference"]),
                    item,
                )
                for item in entries
            )

    async def readiness(self) -> tuple["ScopeStatus", ...]:
        """Read cached scope freshness without contacting providers."""
        from forge.markets.readiness import scope_status

        async with self._session.scope():
            return await scope_status(database_dsn(self._session.paths.root))

    async def sync(
        self,
        *,
        exchange: Exchange,
        market: ProviderMarket,
        progress: ProgressCallback | None = None,
    ) -> dict[str, object]:
        """Sync the selected scope and enrich retained local historical metadata."""
        from forge.markets.readiness import ensure_metadata

        async with self._session.scope(write=True):
            return await ensure_metadata(
                database_dsn(self._session.paths.root),
                self._session.context.settings.http,
                paths=self._session.paths,
                exchanges=[exchange],
                markets=[market],
                progress=progress,
            )

    def recipes(self, family: Family) -> tuple[str, ...]:
        """List managed TOML names in a workflow family."""
        with workflow_errors("list"):
            return list_config_names(self._library(family))

    def _library(self, family: Family) -> Path:
        if family not in FAMILIES:
            raise WorkflowError("Choose a supported recipe family.")
        return self._session.paths.workflow_dir(FAMILIES[family][0])

    def load(
        self, family: Family, name: str, *, expected_sha256: str | None = None
    ) -> Recipe:
        """Capture a managed recipe and reject changes between review and execution."""
        try:
            import hashlib

            path = resolve_config_file(self._library(family), name)
            raw = path.read_bytes()
            if expected_sha256 is not None:
                actual = hashlib.sha256(raw).hexdigest()
                if actual != expected_sha256:
                    raise WorkflowError(
                        f"Recipe '{name}' changed since export (expected {expected_sha256[:12]}…, got {actual[:12]}…)."
                    )
            return Recipe(
                self._session, family, raw.decode(), config_filename(name)[:-5], True
            )
        except (OSError, ValueError, FinThesisError) as exc:
            raise WorkflowError(str(exc)) from exc

    def parse(self, family: Family, text: str, *, name: str = "python") -> Recipe:
        """Validate a TOML snapshot without saving a persistent editable recipe."""
        with workflow_errors("parse"):
            return Recipe(self._session, family, text, config_filename(name)[:-5])

    def recipe(self, model: RecipeModel, *, name: str = "python") -> Recipe:
        """Use a typed domain recipe, including import and registration models."""
        return Recipe.build(self._session, model, name)

    def pipeline(self) -> Pipeline:
        """Start a composable acquisition, normalization, merge and conversion request."""
        return Pipeline(self._session)

    def acquisition(
        self,
        *,
        exchange: str,
        market: Market,
        instruments: Sequence[str],
        streams: Sequence[StreamKind],
        start: Boundary,
        end: Boundary,
        instrument_type: Kind | None = None,
    ) -> Recipe:
        """Build a standalone recipe to map, plan or download."""
        return (
            self.pipeline()
            .acquire(
                exchange=exchange,
                market=market,
                instruments=instruments,
                streams=streams,
                start=start,
                end=end,
                instrument_type=instrument_type,
            )
            .acquisition()
        )

    async def download(
        self,
        *,
        exchange: str,
        market: Market,
        instruments: Sequence[str],
        streams: Sequence[StreamKind],
        start: Boundary,
        end: Boundary,
        instrument_type: Kind | None = None,
        progress: Observer = None,
        refresh: bool = False,
        requests_per_second: float | None = None,
    ) -> Result:
        """Download or reuse verified archives on a half-open interval."""
        recipe = self.acquisition(
            exchange=exchange,
            market=market,
            instruments=instruments,
            streams=streams,
            start=start,
            end=end,
            instrument_type=instrument_type,
        )
        return await recipe.run(
            progress=progress, refresh=refresh, requests_per_second=requests_per_second
        )

    async def normalization(
        self, raw: Result | Sequence[int], *, ranking_policy: str = "turnover"
    ) -> Recipe:
        """Bind exact managed archive IDs and fingerprints without collecting metadata."""
        return await self._normalization(raw, ranking_policy, execute=False)

    async def _normalization(
        self, raw: Result | Sequence[int], ranking_policy: str, *, execute: bool
    ) -> Recipe:
        async with self._session.scope(write=execute, action="normalize"):
            if isinstance(raw, Result):
                self._session.check_result(raw)
                raw = raw.archive_ids
            if not raw or any(type(value) is not int or value <= 0 for value in raw):
                raise WorkflowError("Select positive local archive IDs.")
            ids = tuple(raw)
            if execute:
                # The exact selection fingerprint includes the immutable specification.
                # Establish its evidence before binding a freshly downloaded archive.
                await prerequisites(self._session.paths, self._session.context.settings.http, ids)
            identity, entries = await inspect_exact_archives(self._session.paths, ids)
            return self.recipe(
                ExactRecipe.model_validate(
                    {
                        "registry_id": identity,
                        "ranking_policy": ranking_policy,
                        "archive_pins": [
                            {k: v for k, v in entry.items() if k != "source"} for entry in entries
                        ],
                    }
                )
            )

    async def normalize(
        self,
        raw: Result | Sequence[int],
        *,
        ranking_policy: str = "turnover",
        progress: Observer = None,
        monitor: Monitor = None,
    ) -> Result:
        """Run normalization and register its verified primary files."""
        validate_monitor(monitor)
        return await (await self._normalization(raw, ranking_policy, execute=True)).run(
            progress=progress, monitor=monitor
        )

    async def merging(
        self,
        normalized: Result | Sequence[int],
        *,
        file_ids: Sequence[int] | None = None,
        start_ns: int | None = None,
        end_ns: int | None = None,
        stream_ranks: dict[str, int] | None = None,
        timeline_ordering: TimelineOrdering | None = None,
    ) -> Recipe:
        """Pin whole normalized publications or precise primary files from those publications."""
        async with self._session.scope():
            if isinstance(normalized, Result):
                self._session.check_result(normalized)
                normalized = normalized.publication_ids
            if not normalized or (file_ids is not None and not file_ids):
                raise WorkflowError("Select publications and a nonempty file subset if specified.")
            recipe, _ = await publication_recipe(
                self._session.paths,
                list(normalized),
                dataset_ids=list(file_ids) if file_ids is not None else None,
                start_ns=start_ns,
                end_ns=end_ns,
                stream_ranks=stream_ranks,
                timeline_ordering=timeline_ordering,
            )
            return self.recipe(recipe)

    async def merge(
        self,
        normalized: Result | Sequence[int],
        *,
        file_ids: Sequence[int] | None = None,
        start_ns: int | None = None,
        end_ns: int | None = None,
        stream_ranks: dict[str, int] | None = None,
        timeline_ordering: TimelineOrdering | None = None,
        progress: Observer = None,
        monitor: Monitor = None,
    ) -> Result:
        """Prepare, run and register an exact merge."""
        validate_monitor(monitor)
        recipe = await self.merging(
            normalized,
            file_ids=file_ids,
            start_ns=start_ns,
            end_ns=end_ns,
            stream_ranks=stream_ranks,
            timeline_ordering=timeline_ordering,
        )
        return await recipe.run(progress=progress, monitor=monitor)

    async def conversion(
        self,
        merged: Result | int,
        *,
        target: str,
        max_staleness_ns: int,
        reference_stream_ids: Sequence[str] | None = None,
        reference_publication_id: int | None = None,
    ) -> Recipe:
        """Bind one merged publication. Omitted stream IDs use automatic selection."""
        async with self._session.scope():
            if isinstance(merged, Result):
                self._session.check_result(merged)
                if len(merged.publication_ids) != 1:
                    raise WorkflowError("Select one merged publication.")
                (merged,) = merged.publication_ids
            if type(merged) is not int or merged <= 0:
                raise WorkflowError("Select a positive registry publication ID.")
            binding = await inspect_publication_source(self._session.paths, merged)
            return self.recipe(
                ConversionRecipe.model_validate(
                    {
                        "version": 2,
                        "source": binding,
                        "interval": binding.interval,
                        "selection": {"whole_publication": True},
                        "conversion": {
                            "target_quote": target,
                            "max_staleness_ns": max_staleness_ns,
                        },
                        **references(reference_stream_ids, reference_publication_id),
                    }
                )
            )

    async def convert(
        self,
        merged: Result | int,
        *,
        target: str,
        max_staleness_ns: int,
        reference_stream_ids: Sequence[str] | None = None,
        reference_publication_id: int | None = None,
        progress: Observer = None,
        monitor: Monitor = None,
    ) -> Result:
        """Convert with a maximum reference age in nanoseconds."""
        validate_monitor(monitor)
        recipe = await self.conversion(
            merged,
            target=target,
            max_staleness_ns=max_staleness_ns,
            reference_stream_ids=reference_stream_ids,
            reference_publication_id=reference_publication_id,
        )
        return await recipe.run(progress=progress, monitor=monitor)

    async def execute(
        self,
        family: Literal["normalize", "merge", "convert"],
        prepared: Result | Path,
        *,
        allow_partial: bool = False,
        progress: Observer = None,
        monitor: Monitor = None,
    ) -> Result:
        """Execute a previously prepared standalone batch or job."""
        validate_monitor(monitor)
        if family not in {"normalize", "merge", "convert"} or (
            allow_partial and family != "normalize"
        ):
            raise WorkflowError("Choose a supported Engine job and execution policy.")
        if isinstance(prepared, Result):
            async with self._session.scope():
                self._session.check_result(prepared)
                path = prepared.prepared_path
                if prepared.family != family or prepared.action != "prepare":
                    raise WorkflowError("Choose a prepared result of the same family.")
                if path is None:
                    detail = (
                        "Preparation reused an existing publication."
                        if prepared.report.get("disposition") == "reused"
                        else "No executable artifact was prepared."
                    )
                    raise WorkflowError(
                        detail
                        + " Inspect the prepared result or call recipe.run() to recheck reuse.",
                        action="execute",
                        run_id=prepared.run_id,
                    )
        else:
            path = prepared
        with workflow_errors("execute"):
            source = await disk(path.resolve, strict=True)
        if source.suffix != ".json":
            raise WorkflowError("Select a prepared JSON batch or job.")
        return await self._session.invoke(
            family,
            "run",
            str(source),
            progress=progress,
            monitor=monitor,
            options={"allow_partial": allow_partial},
        )

    async def register(
        self, family: Literal["normalize", "merge"], evidence: Path, *, progress: Observer = None
    ) -> Result:
        """Recover registration from retained normalization or merge evidence."""
        if family not in {"normalize", "merge"}:
            raise WorkflowError("Registration recovery requires normalize or merge.")
        with workflow_errors("register"):
            source = await disk(evidence.resolve, strict=True)
        return await self._session.invoke(family, "register", str(source), progress=progress)

    async def resume(
        self, run_id: str, *, progress: Observer = None, monitor: Monitor = None
    ) -> Result:
        """Continue a retained pipeline in its original registry with an optional terminal monitor."""
        return await self._session.invoke(
            "pipeline", "resume", run_id, progress=progress, monitor=monitor
        )

    async def open_dataset(self, result: Result) -> Dataset:
        """Open one output for lazy Arrow or Polars queries."""
        return await self.datasets.open(result)
