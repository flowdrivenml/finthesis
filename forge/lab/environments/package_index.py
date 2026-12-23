"""Bounded PyPI discovery and metadata cache; never executes package code."""

from __future__ import annotations

import bisect
import difflib
import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import Tag, compatible_tags, cpython_tags, sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, Field

from forge.shared.errors import FinThesisError

from .catalogue import CURATED_CATEGORIES, CURATED_NAMES, category, normalize_name

INDEX_URL = "https://pypi.org/simple/"
INDEX_ACCEPT = "application/vnd.pypi.simple.v1+json"
PYPI_JSON = "https://pypi.org/pypi"
PYPI_INTEGRITY = "https://pypi.org/integrity"
INDEX_TTL = 24 * 60 * 60
METADATA_TTL = 12 * 60 * 60
MAX_INDEX_BYTES = 96 * 1024 * 1024
MAX_METADATA_BYTES = 8 * 1024 * 1024
MAX_METADATA_ENTRIES = 256
MAX_METADATA_CACHE_BYTES = 64 * 1024 * 1024
MAX_RESULTS = 12
MAX_FUZZY_CANDIDATES = 2048
NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?$")
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="finthesis-pypi")


class PackageSuggestion(BaseModel):
    name: str
    normalized_name: str
    category: str
    exact: bool = False
    fuzzy: bool = False
    curated: bool = False


class PackageSearchResponse(BaseModel):
    query: str
    normalized_query: str
    results: list[PackageSuggestion]
    state: str
    stale: bool = False
    message: str | None = None


class PackageCategory(BaseModel):
    name: str
    packages: list[str]


class PackageCacheStatus(BaseModel):
    state: str
    package_count: int = 0
    fetched_at: int | None = None
    stale: bool = False
    message: str | None = None


class PackageVersion(BaseModel):
    version: str
    requires_python: str | None = None
    python_compatible: bool = False
    wheel_available: bool = False
    compatible: bool = False
    pre_release: bool = False
    yanked: bool = False
    yanked_reason: str | None = None
    download_size: int | None = None
    selectable: bool = False


class PyPIProject(BaseModel):
    name: str
    normalized_name: str
    available: bool
    state: str
    summary: str | None = None
    installed_version: str | None = None
    latest_version: str | None = None
    latest_stable: str | None = None
    latest_compatible: str | None = None
    requires_python: str | None = None
    license: str | None = None
    direct_dependencies: list[str] = Field(default_factory=list[str])
    extras: list[str] = Field(default_factory=list[str])
    homepage_url: str | None = None
    documentation_url: str | None = None
    repository_url: str | None = None
    pypi_url: str
    versions: list[PackageVersion] = Field(default_factory=list[PackageVersion])
    error: str | None = None


def mapping(value: object) -> dict[str, Any]:
    """A JSON object from an untrusted document, or an empty one."""
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def sequence(value: object) -> list[Any]:
    """A JSON array from an untrusted document, or an empty one."""
    return cast(list[Any], value) if isinstance(value, list) else []


def package_name(value: str) -> str:
    """Validate a project name before constructing a fixed PyPI endpoint."""
    if not value or len(value) > 128 or not NAME.fullmatch(value):
        raise FinThesisError("Enter a valid Python package name.")
    return str(canonicalize_name(value))


def _cache_root() -> Path:
    configured = os.environ.get("XDG_CACHE_HOME")
    return (
        (Path(configured).expanduser() if configured else Path.home() / ".cache")
        / "finthesis"
        / "packages"
    )


def _read_json(path: Path, limit: int) -> dict[str, object] | None:
    try:
        if not path.is_file() or path.stat().st_size > limit:
            return None
        value = json.loads(path.read_bytes())
    except (OSError, ValueError, TypeError):
        return None
    return mapping(cast(object, value)) if isinstance(value, dict) else None


def _write_json(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid4().hex}.tmp")
    try:
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _safe_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    candidate = value.strip()
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        return None
    return candidate


def _python_tuple(value: str) -> tuple[int, int]:
    if value not in {"3.12", "3.13", "3.14"}:
        raise FinThesisError("Choose Python 3.12, 3.13 or 3.14.")
    major, minor = value.split(".")
    return int(major), int(minor)


def _python_tags(value: str) -> set[Tag]:
    version = _python_tuple(value)
    interpreter = f"cp{version[0]}{version[1]}"
    platforms = tuple(dict.fromkeys(tag.platform for tag in sys_tags()))
    tags = set(
        cpython_tags(
            python_version=version,
            abis=(interpreter, "abi3", "none"),
            platforms=platforms,
        )
    )
    tags.update(
        compatible_tags(
            python_version=version,
            interpreter=interpreter,
            platforms=platforms,
        )
    )
    return tags


def _python_compatible(specifier: object, python: str) -> bool:
    if not isinstance(specifier, str) or not specifier.strip():
        return True
    try:
        return SpecifierSet(specifier).contains(python + ".0", prereleases=True)
    except (InvalidSpecifier, ValueError):
        return False


@dataclass(frozen=True)
class _Index:
    """One immutable view of the name index. Searches never copy or mutate it."""

    display: Mapping[str, str]
    names: tuple[str, ...]
    buckets: Mapping[tuple[str, int], tuple[str, ...]]


def _starting(names: tuple[str, ...], prefix: str) -> Iterator[str]:
    """Names sharing a prefix, found by bisection without slicing the index."""
    for position in range(bisect.bisect_left(names, prefix), len(names)):
        name = names[position]
        if not name.startswith(prefix):
            return
        yield name


class PackageCatalog:
    """Local normalized name index and independently cached PyPI project metadata."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        client_factory: Callable[[], httpx.Client] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cache_dir = cache_dir or _cache_root()
        self.index_file = self.cache_dir / "simple-index.json"
        self.metadata_dir = self.cache_dir / "metadata"
        self._client_factory = client_factory or self._new_client
        self._clock = clock
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._index: _Index | None = None
        self._index_meta: dict[str, object] = {}
        self._future: Future[bool] | None = None
        self._last_error: str | None = None

    @staticmethod
    def _new_client() -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(connect=5, read=30, write=5, pool=5),
            follow_redirects=False,
            headers={"User-Agent": "FinThesis-Studio/0.1 (Python package discovery)"},
        )

    def _set_names(
        self,
        names: Mapping[str, str],
        metadata: Mapping[str, object],
        *,
        only_if_empty: bool = False,
    ) -> None:
        combined = dict(names)
        for _, curated_names in CURATED_CATEGORIES:
            for display in curated_names:
                combined.setdefault(normalize_name(display), display)
        buckets: dict[tuple[str, int], list[str]] = {}
        for name in combined:
            buckets.setdefault((name[0], len(name)), []).append(name)
        index = _Index(
            combined,
            tuple(sorted(combined)),
            {key: tuple(sorted(items)) for key, items in buckets.items()},
        )
        with self._lock:
            # A slow first load must not replace a newer refresh.
            if only_if_empty and self._index is not None:
                return
            self._index = index
            self._index_meta = dict(metadata)

    def _load_index(self) -> None:
        with self._lock:
            if self._index is not None:
                return
        cached = _read_json(self.index_file, MAX_INDEX_BYTES)
        names_value = sequence(cached.get("names")) if cached else []
        normalized: dict[str, str] = {}
        for value in names_value:
            if isinstance(value, str) and NAME.fullmatch(value):
                normalized.setdefault(normalize_name(value), value)
        metadata = cached or {}
        self._set_names(normalized, metadata, only_if_empty=True)

    def _status(self, *, offline: bool = False) -> PackageCacheStatus:
        self._load_index()
        now = int(self._clock())
        metadata = self._index_meta
        fetched = metadata.get("fetched_at")
        fetched_at = fetched if isinstance(fetched, int) else None
        stale = fetched_at is None or now - fetched_at >= INDEX_TTL
        with self._lock:
            count = max(0, len(self._index.names if self._index else ()) - len(CURATED_NAMES))
            pending = self._future is not None and not self._future.done()
            error = self._last_error
        if offline:
            state = "offline" if fetched_at is not None else "unavailable"
            message = (
                "Offline · using cached package names."
                if fetched_at is not None
                else "No cached PyPI package index is available offline."
            )
        elif pending:
            state = "refreshing"
            message = error or (
                "Showing cached names while the PyPI index refreshes."
                if fetched_at
                else "Building the local PyPI index in the background."
            )
        elif error and stale:
            state = "unavailable" if fetched_at is None else "stale"
            message = (
                "PyPI is unavailable; showing the last successful cache."
                if fetched_at
                else "PyPI is unavailable and no package index is cached."
            )
        else:
            state = "ready" if fetched_at is not None else "refreshing"
            message = (
                None
                if fetched_at is not None
                else "Building the local PyPI index in the background."
            )
        return PackageCacheStatus(
            state=state,
            package_count=count,
            fetched_at=fetched_at,
            stale=stale,
            message=message,
        )

    def _schedule_refresh(self) -> None:
        self._load_index()
        with self._lock:
            if self._future is not None and not self._future.done():
                return
            self._last_error = None
            self._future = _EXECUTOR.submit(self._refresh_index)

    def refresh(self) -> PackageCacheStatus:
        """Refresh explicitly without blocking the FastAPI request or event loop."""
        self._schedule_refresh()
        return self._status()

    def refresh_now(self) -> bool:
        """Synchronous refresh helper for deterministic tests and maintenance."""
        self._load_index()
        return self._refresh_index()

    def _refresh_index(self) -> bool:
        with self._refresh_lock:
            cached = _read_json(self.index_file, MAX_INDEX_BYTES) or {}
            headers = {"Accept": INDEX_ACCEPT}
            cached_names = sequence(cached.get("names"))
            for key, header in (("etag", "If-None-Match"), ("last_modified", "If-Modified-Since")):
                value = cached.get(key)
                if isinstance(value, str) and value:
                    headers[header] = value
            try:
                with self._client_factory() as client:
                    with client.stream("GET", INDEX_URL, headers=headers) as response:
                        if response.status_code == 304 and cached_names:
                            value = {**cached, "fetched_at": int(self._clock())}
                            _write_json(self.index_file, value)
                            self._set_names(
                                {normalize_name(n): n for n in cached_names if isinstance(n, str)},
                                value,
                            )
                            with self._lock:
                                self._last_error = None
                            return True
                        if response.status_code != 200:
                            response.raise_for_status()
                        content_type = response.headers.get("content-type", "").lower()
                        if INDEX_ACCEPT not in content_type:
                            raise ValueError("PyPI did not return the PEP 691 JSON index.")
                        declared = response.headers.get("content-length")
                        if declared and int(declared) > MAX_INDEX_BYTES:
                            raise ValueError(
                                "PyPI package index exceeds the configured cache limit."
                            )
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body.extend(chunk)
                            if len(body) > MAX_INDEX_BYTES:
                                raise ValueError(
                                    "PyPI package index exceeds the configured cache limit."
                                )
                        payload = json.loads(body)
                        projects = sequence(mapping(payload).get("projects"))
                        if not projects:
                            raise ValueError("PyPI returned an invalid PEP 691 package index.")
                        names: dict[str, str] = {}
                        for item in projects:
                            name = mapping(item).get("name")
                            if isinstance(name, str) and NAME.fullmatch(name):
                                names.setdefault(normalize_name(name), name)
                        if not names:
                            raise ValueError("PyPI returned an empty package index.")
                        value = {
                            "names": sorted(names.values(), key=normalize_name),
                            "etag": response.headers.get("etag"),
                            "last_modified": response.headers.get("last-modified"),
                            "fetched_at": int(self._clock()),
                            "api_version": mapping(mapping(payload).get("meta")).get("api-version"),
                        }
                _write_json(self.index_file, value)
                self._set_names(names, value)
                with self._lock:
                    self._last_error = None
                return True
            except (httpx.HTTPError, OSError, ValueError, TypeError) as exc:
                with self._lock:
                    self._last_error = str(exc)[:300]
                return False

    def _match(self, index: _Index, query: str, limit: int) -> list[tuple[str, bool, bool]]:
        """Rank exact, curated prefix, prefix, then approximate names."""
        chosen: dict[str, tuple[bool, bool]] = {}
        if query in index.display:
            chosen[query] = (True, False)
        for name in sorted(CURATED_NAMES):
            if name.startswith(query) and name in index.display:
                chosen.setdefault(name, (False, False))
        for name in _starting(index.names, query):
            if len(chosen) >= limit:
                break
            chosen.setdefault(name, (False, False))
        if len(chosen) < limit and len(query) >= 4:
            matcher = difflib.SequenceMatcher(None, "", query, autojunk=False)
            threshold = 0.78 if len(query) >= 6 else 0.72
            scored: list[tuple[float, str]] = []
            for name in self._near(index, query):
                if name in chosen:
                    continue
                matcher.set_seq1(name)
                # The cheap upper bounds reject most candidates.
                if matcher.real_quick_ratio() < threshold or matcher.quick_ratio() < threshold:
                    continue
                if (score := matcher.ratio()) >= threshold:
                    scored.append((score, name))
            for _, name in sorted(scored, key=lambda item: (-item[0], item[1])):
                if len(chosen) >= limit:
                    break
                chosen[name] = (False, True)
        return [(name, exact, fuzzy) for name, (exact, fuzzy) in chosen.items()][:limit]

    @staticmethod
    def _near(index: _Index, query: str) -> Iterator[str]:
        """A bounded set of similarly spelled names of similar length."""
        for length in range(max(1, len(query) - 1), len(query) + 2):
            group = index.buckets.get((query[0], length), ())
            close = list(islice(_starting(group, query[:2]), MAX_FUZZY_CANDIDATES))
            yield from close
            yield from islice(group, MAX_FUZZY_CANDIDATES - len(close))

    def search(
        self, query: str, *, offline: bool = False, limit: int = 10
    ) -> PackageSearchResponse:
        text = query.strip()
        if len(text) > 128:
            raise FinThesisError("Package search is limited to 128 characters.")
        normalized = normalize_name(text)
        if normalized and not re.fullmatch(r"[a-z0-9-]+", normalized):
            normalized = ""
        if not offline:
            status = self._status()
            if status.stale:
                self._schedule_refresh()
        else:
            status = self._status(offline=True)
        limit = max(1, min(limit, MAX_RESULTS))
        with self._lock:
            index = self._index
        results = (
            [
                PackageSuggestion(
                    name=index.display.get(name, name),
                    normalized_name=name,
                    category=category(name),
                    exact=is_exact,
                    fuzzy=is_fuzzy,
                    curated=name in CURATED_NAMES,
                )
                for name, is_exact, is_fuzzy in self._match(index, normalized, limit)
            ]
            if normalized and index
            else []
        )
        state = status.state
        message = status.message
        if not normalized:
            message = message or "Type a package name to search."
        elif not results and state == "ready":
            message = "No packages match this search."
        return PackageSearchResponse(
            query=text,
            normalized_query=normalized,
            results=results,
            state=state,
            stale=status.stale,
            message=message,
        )

    @staticmethod
    def curated() -> list[PackageCategory]:
        return [
            PackageCategory(name=label, packages=list(packages))
            for label, packages in CURATED_CATEGORIES
        ]

    def _metadata_path(self, name: str) -> Path:
        return self.metadata_dir / f"{name}.json"

    def _fetch_metadata(self, name: str, cached: dict[str, object] | None) -> dict[str, object]:
        headers = {"Accept": "application/json"}
        if cached:
            for key, header in (("etag", "If-None-Match"), ("last_modified", "If-Modified-Since")):
                value = cached.get(key)
                if isinstance(value, str) and value:
                    headers[header] = value
        url = f"{PYPI_JSON}/{name}/json"
        with self._client_factory() as client:
            with client.stream("GET", url, headers=headers) as response:
                if response.status_code == 304 and cached and mapping(cached.get("data")):
                    value = {**cached, "fetched_at": int(self._clock())}
                    _write_json(self._metadata_path(name), value)
                    return value
                if response.status_code != 200:
                    response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    raise ValueError("PyPI did not return JSON package metadata.")
                declared = response.headers.get("content-length")
                if declared and int(declared) > MAX_METADATA_BYTES:
                    raise ValueError("PyPI package metadata exceeds the cache limit.")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_METADATA_BYTES:
                        raise ValueError("PyPI package metadata exceeds the cache limit.")
                data = json.loads(body)
        document = mapping(data)
        if not mapping(document.get("info")):
            raise ValueError("PyPI returned invalid project metadata.")
        info_name = mapping(document.get("info")).get("name")
        if not isinstance(info_name, str) or normalize_name(info_name) != name:
            raise ValueError("PyPI metadata did not match the requested package name.")
        record: dict[str, object] = {
            "etag": response.headers.get("etag"),
            "last_modified": response.headers.get("last-modified"),
            "fetched_at": int(self._clock()),
            "data": document,
        }
        _write_json(self._metadata_path(name), record)
        self._prune_metadata()
        return record

    def _prune_metadata(self) -> None:
        try:
            entries = sorted(
                self.metadata_dir.glob("*.json"),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            total = 0
            retained = 0
            for path in entries:
                size = path.stat().st_size
                if retained >= MAX_METADATA_ENTRIES or total + size > MAX_METADATA_CACHE_BYTES:
                    path.unlink(missing_ok=True)
                    continue
                retained += 1
                total += size
        except OSError:
            return

    def metadata(
        self,
        value: str,
        *,
        python: str = "3.13",
        offline: bool = False,
        include_prereleases: bool = False,
    ) -> PyPIProject:
        name = package_name(value)
        _python_tuple(python)
        path = self._metadata_path(name)
        cached = _read_json(path, MAX_METADATA_BYTES)
        fetched = cached.get("fetched_at") if cached else None
        stale = not isinstance(fetched, int) or int(self._clock()) - fetched >= METADATA_TTL
        error: str | None = None
        state = "cached" if cached else "unavailable"
        if offline:
            state = "offline" if cached else "unavailable"
        elif stale:
            try:
                cached = self._fetch_metadata(name, cached)
                state = "fresh"
            except (httpx.HTTPError, OSError, ValueError, TypeError) as exc:
                error = str(exc)[:300]
                state = "stale" if cached else "unavailable"
        data = mapping(cached.get("data")) if cached else {}
        if not data:
            return PyPIProject(
                name=value,
                normalized_name=name,
                available=False,
                state=state,
                pypi_url=f"https://pypi.org/project/{name}/",
                error=error
                or (
                    "No cached metadata is available offline."
                    if offline
                    else "Package metadata is unavailable."
                ),
            )
        return self._project_info(
            name,
            data,
            python,
            state,
            include_prereleases=include_prereleases,
            error=error,
        )

    def record(self, value: str) -> dict[str, Any]:
        """The cached raw project document for ``value``, or an empty mapping."""
        cached = _read_json(self._metadata_path(package_name(value)), MAX_METADATA_BYTES)
        return mapping(cached.get("data")) if cached else {}

    def publisher(self, value: str) -> str | None:
        """The GitHub ``owner/name`` that trusted-published the current release, if attested."""
        name = package_name(value)
        data = self.record(name)
        version = mapping(data.get("info")).get("version")
        filename = next(
            (
                item
                for item in (mapping(f).get("filename") for f in sequence(data.get("urls")))
                if isinstance(item, str) and NAME.fullmatch(item.replace("+", "."))
            ),
            None,
        )
        if not filename or not isinstance(version, str) or not re.fullmatch(r"[\w.!+-]+", version):
            return None
        url = f"{PYPI_INTEGRITY}/{name}/{version}/{filename}/provenance"
        try:
            with self._client_factory() as client:
                response = client.get(
                    url, headers={"Accept": "application/vnd.pypi.integrity.v1+json"}
                )
            if response.status_code != 200 or len(response.content) > MAX_METADATA_BYTES:
                return None
            document = mapping(response.json())
        except (httpx.HTTPError, ValueError):
            return None
        for bundle in sequence(document.get("attestation_bundles")):
            source = mapping(mapping(bundle).get("publisher"))
            repository = source.get("repository")
            if source.get("kind") == "GitHub" and isinstance(repository, str):
                return repository
        return None

    def _project_info(
        self,
        name: str,
        data: Mapping[str, object],
        python: str,
        state: str,
        *,
        include_prereleases: bool,
        error: str | None,
    ) -> PyPIProject:
        info = mapping(data.get("info"))
        releases = mapping(data.get("releases"))
        current = info.get("version") if isinstance(info.get("version"), str) else None
        target_tags = _python_tags(python)
        candidates: list[tuple[Version, PackageVersion]] = []
        for release, raw_files in releases.items():
            if not isinstance(raw_files, list):
                continue
            try:
                parsed_version = Version(release)
            except InvalidVersion:
                continue
            files = [
                mapping(cast(object, item))
                for item in cast(list[object], raw_files)
                if isinstance(item, dict)
            ]
            wheels: list[dict[str, Any]] = []
            all_python_compatible = False
            python_specs: set[str] = set()
            for file in files:
                spec = file.get("requires_python")
                if isinstance(spec, str) and spec:
                    python_specs.add(spec)
                fallback = info.get("requires_python") if release == current else None
                if _python_compatible(spec if spec is not None else fallback, python):
                    all_python_compatible = True
                filename = file.get("filename")
                if not isinstance(filename, str) or file.get("packagetype") != "bdist_wheel":
                    continue
                try:
                    wheel_name, wheel_version, _, wheel_tags = parse_wheel_filename(filename)
                except (InvalidVersion, ValueError):
                    continue
                if (
                    str(canonicalize_name(wheel_name)) == name
                    and wheel_version == parsed_version
                    and bool(wheel_tags.intersection(target_tags))
                    and _python_compatible(spec if spec is not None else fallback, python)
                ):
                    wheels.append(file)
            if (
                not python_specs
                and release == current
                and isinstance(info.get("requires_python"), str)
            ):
                python_specs.add(str(info["requires_python"]))
            wheel_available = bool(wheels)
            compatible = all_python_compatible and wheel_available
            yanked_wheels = wheels or files
            yanked = bool(yanked_wheels) and all(bool(file.get("yanked")) for file in yanked_wheels)
            yanked_reasons = sorted(
                {
                    str(file.get("yanked_reason"))
                    for file in yanked_wheels
                    if file.get("yanked_reason")
                }
            )
            sizes: list[int] = []
            for file in wheels:
                file_size = file.get("size")
                if isinstance(file_size, int) and file_size >= 0:
                    sizes.append(file_size)
            record = PackageVersion(
                version=release,
                requires_python="; ".join(sorted(python_specs)) or None,
                python_compatible=all_python_compatible,
                wheel_available=wheel_available,
                compatible=compatible,
                pre_release=parsed_version.is_prerelease or parsed_version.is_devrelease,
                yanked=yanked,
                yanked_reason="; ".join(yanked_reasons) or None,
                download_size=min(sizes) if sizes else None,
                selectable=compatible
                and not yanked
                and (
                    include_prereleases
                    or not parsed_version.is_prerelease
                    and not parsed_version.is_devrelease
                ),
            )
            candidates.append((parsed_version, record))
        candidates.sort(key=lambda item: item[0], reverse=True)
        stable = [
            item
            for item in candidates
            if not item[0].is_prerelease and not item[0].is_devrelease and not item[1].yanked
        ]
        compatible_stable = [item for item in stable if item[1].compatible]
        visible = [
            item
            for item in candidates
            if include_prereleases or not item[0].is_prerelease and not item[0].is_devrelease
        ]
        versions = [item[1] for item in visible[:50]]
        urls = mapping(info.get("project_urls"))
        docs = next(
            (
                _safe_url(url)
                for label, url in urls.items()
                if any(word in label.lower() for word in ("doc", "manual"))
            ),
            None,
        )
        repository = next(
            (
                _safe_url(url)
                for label, url in urls.items()
                if any(word in label.lower() for word in ("source", "repository", "code"))
            ),
            None,
        )
        dependencies = [
            item[:500]
            for item in sequence(info.get("requires_dist"))[:80]
            if isinstance(item, str) and item.strip()
        ]
        extras = sorted(
            {
                item
                for item in sequence(info.get("provides_extra"))
                if isinstance(item, str) and item.strip()
            }
        )
        license_value = info.get("license")
        if (
            not isinstance(license_value, str)
            or not license_value.strip()
            or len(license_value) > 300
        ):
            license_value = None
        home = _safe_url(info.get("home_page"))
        if home is None:
            home = next(
                (_safe_url(url) for label, url in urls.items() if "home" in label.lower()),
                None,
            )
        name_value = info.get("name")
        display_name = name_value if isinstance(name_value, str) else name
        summary = info.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            summary = None
        elif len(summary) > 500:
            summary = summary[:497] + "…"
        latest_stable = stable[0][1].version if stable else None
        latest_compatible = compatible_stable[0][1].version if compatible_stable else None
        latest = candidates[0][1].version if candidates else (current or None)
        return PyPIProject(
            name=display_name,
            normalized_name=name,
            available=True,
            state=state,
            summary=summary,
            latest_version=latest,
            latest_stable=latest_stable,
            latest_compatible=latest_compatible,
            requires_python=info.get("requires_python")
            if isinstance(info.get("requires_python"), str)
            else None,
            license=license_value.strip() if isinstance(license_value, str) else None,
            direct_dependencies=dependencies,
            extras=extras,
            homepage_url=home,
            documentation_url=docs,
            repository_url=repository,
            pypi_url=f"https://pypi.org/project/{name}/",
            versions=versions,
            error=error,
        )


catalog = PackageCatalog()


def search(query: str, *, offline: bool = False, limit: int = 10) -> PackageSearchResponse:
    return catalog.search(query, offline=offline, limit=limit)


def metadata(
    name: str,
    *,
    python: str = "3.13",
    offline: bool = False,
    include_prereleases: bool = False,
) -> PyPIProject:
    return catalog.metadata(
        name,
        python=python,
        offline=offline,
        include_prereleases=include_prereleases,
    )


def refresh() -> PackageCacheStatus:
    return catalog.refresh()


def discover() -> list[PackageCategory]:
    return catalog.curated()
