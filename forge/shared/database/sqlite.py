"""Registry storage types, connection policy and serialized asynchronous I/O."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import re
import sqlite3
import threading
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Self, cast, overload
from uuid import UUID, uuid4

type TupleRow = tuple[Any, ...]
type DictRow = dict[str, Any]
type Parameters = Sequence[Any] | Mapping[str, Any]


def timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("A registry timestamp must have a time zone.")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def json_text(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def valid_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def finite_decimal(value: str | None) -> bool:
    try:
        return value is None or Decimal(value).is_finite()
    except InvalidOperation:
        return False


def contains(value: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(value, dict) and all(
            k in value and contains(value[k], v) for k, v in cast(DictRow, expected).items()
        )
    if isinstance(expected, list):
        return isinstance(value, list) and all(
            any(contains(x, y) for x in cast(list[Any], value)) for y in cast(list[Any], expected)
        )
    return type(value) is type(expected) and value == expected


sqlite3.register_converter("DECIMAL_TEXT", lambda b: Decimal(b.decode()))
sqlite3.register_converter("JSON_TEXT", json.loads)
sqlite3.register_converter("UTC_TEXT", lambda b: datetime.fromisoformat(b.decode()))
sqlite3.register_converter("UUID_TEXT", lambda b: UUID(b.decode()))
sqlite3.register_converter("BOOLEAN", lambda b: bool(int(b)))


def bind(value: Any) -> Any:
    if isinstance(value, timedelta):
        return value // timedelta(microseconds=1)
    if isinstance(value, datetime):
        return timestamp(value)
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (list, tuple, dict)):
        return json_text(
            [bind(v) for v in cast(Sequence[Any], value)]
            if isinstance(value, (list, tuple))
            else value
        )
    return value


def parameters(values: Parameters) -> dict[str, Any] | tuple[Any, ...]:
    if isinstance(values, Mapping):
        return {key: bind(value) for key, value in values.items()}
    return tuple(map(bind, values))


# SQLite before 3.51.2 takes two internal mutexes in opposite orders when one thread
# opens a database while another closes a WAL connection, and both then wait for
# ever. Holding one process lock around just those two calls prevents it.
_handles = threading.RLock()


class _Connection(sqlite3.Connection):
    def close(self) -> None:
        with _handles:
            super().close()


def connect(database: str | Path, **options: Any) -> sqlite3.Connection:
    """sqlite3.connect for code that may open and close databases on several threads."""
    with _handles:
        return sqlite3.connect(database, factory=_Connection, **options)


def open_database(path: Path, *, mode: str = "rw") -> sqlite3.Connection:
    if sqlite3.sqlite_version_info < (3, 45, 0):
        raise sqlite3.NotSupportedError(
            "The registry requires SQLite 3.45 or newer for ordered JSON aggregates."
        )
    db = connect(
        path.absolute().as_uri() + "?mode=" + mode,
        uri=True,
        timeout=10,
        isolation_level=None,
        check_same_thread=False,
        detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
    )
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA recursive_triggers=ON")

        def repeat(text: str, count: int) -> str:
            return text * count

        def regexp(pattern: str, value: object) -> bool | None:
            return None if value is None else bool(re.search(pattern, str(value)))

        def sha256_hex(value: str | bytes) -> str:
            return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()

        def initcap(value: str | None) -> str | None:
            return value.title() if value else value

        def json_contains(a: str | None, b: str | None) -> bool:
            return contains(json.loads(a), json.loads(b)) if a and b else False

        def instrument_reference(identity: str) -> str:
            return identity.replace("/", ".", 3)

        db.create_function("instrument_reference", 1, instrument_reference, deterministic=True)
        db.create_function("repeat", 2, repeat, deterministic=True)
        clock = [datetime.now(UTC)]

        def statement_time(_: str) -> None:
            clock[0] = datetime.now(UTC)

        db.set_trace_callback(statement_time)

        def utc_after(us: int) -> str:
            return timestamp(clock[0] + timedelta(microseconds=us))

        db.create_function("utc_after", 1, utc_after)
        db.create_function("utc_now", 0, lambda: timestamp(clock[0]))
        db.create_function("valid_uuid", 1, valid_uuid, deterministic=True)
        db.create_function("finite_decimal", 1, finite_decimal, deterministic=True)
        db.create_collation("exact_decimal", lambda a, b: int(Decimal(a).compare(Decimal(b))))
        db.create_function("regexp", 2, regexp, deterministic=True)
        db.create_function(
            "num_nonnulls", -1, lambda *vs: sum(v is not None for v in vs), deterministic=True
        )
        db.create_function("sha256_hex", 1, sha256_hex, deterministic=True)
        db.create_function("initcap", 1, initcap, deterministic=True)
        db.create_function("json_contains", 2, json_contains, deterministic=True)
        db.create_function("maintenance_target", 0, lambda: None)
        return db
    except BaseException:
        db.close()
        raise


def dict_row(cursor: sqlite3.Cursor, row: TupleRow) -> DictRow:
    return dict(zip((c[0] for c in cursor.description), row, strict=True))


def class_row[T](model: type[T]) -> Callable[[sqlite3.Cursor, TupleRow], T]:
    return lambda cursor, row: model(**dict_row(cursor, row))


class AsyncCursor[T]:
    def __init__(self, connection: AsyncConnection[Any], factory: Callable[..., T] | None = None):
        self.connection = connection
        self.raw = connection.raw.cursor()
        self.raw.row_factory = factory

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.connection.run(self.raw.close)

    @property
    def rowcount(self) -> int:
        return self.raw.rowcount

    async def execute(self, query: str, params: Parameters = ()) -> Self:
        await self.connection.run(self.raw.execute, query, parameters(params))
        return self

    async def executemany(self, query: str, params: Iterable[Parameters]) -> None:
        await self.connection.run(self.raw.executemany, query, map(parameters, params))

    async def fetchone(self) -> T | None:
        return await self.connection.run(self.raw.fetchone)

    async def fetchall(self) -> list[T]:
        return await self.connection.run(self.raw.fetchall)

    async def fetchmany(self, size: int) -> list[T]:
        return await self.connection.run(self.raw.fetchmany, size)

    async def __aiter__(self) -> AsyncIterator[T]:
        while (row := await self.fetchone()) is not None:
            yield row


class AsyncConnection[T]:
    """One operation owns a connection. Nested transactions use savepoints."""

    def __init__(self, raw: sqlite3.Connection, path: Path):
        self.raw = raw
        self.path = path
        self.lock = asyncio.Lock()
        self.target: str | None = None
        raw.create_function("maintenance_target", 0, lambda: self.target)

    async def run[R](self, fn: Callable[..., R], *args: Any, interruptible: bool = True) -> R:
        async with self.lock:
            task = asyncio.create_task(asyncio.to_thread(fn, *args))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # close() may have completed before its Future delivers the result.
                # Interrupting an already closed handle masks the cancellation.
                if interruptible:
                    self.raw.interrupt()
                drained = asyncio.gather(task, return_exceptions=True)
                while not drained.done():
                    try:
                        await asyncio.shield(drained)
                    except asyncio.CancelledError:
                        continue
                raise

    @property
    def in_transaction(self) -> bool:
        return self.raw.in_transaction

    @overload
    def cursor(self) -> AsyncCursor[T]: ...
    @overload
    def cursor[R](self, *, row_factory: Callable[..., R]) -> AsyncCursor[R]: ...
    def cursor(self, *, row_factory: Callable[..., Any] | None = None) -> AsyncCursor[Any]:
        return AsyncCursor(self, row_factory)

    async def execute(self, query: str, params: Parameters = ()) -> AsyncCursor[T]:
        return await AsyncCursor[T](self).execute(query, params)

    @asynccontextmanager
    async def transaction(
        self, *, force_rollback: bool = False, readonly: bool = False
    ) -> AsyncGenerator[None]:
        nested = self.in_transaction
        name = "sp_" + uuid4().hex
        restore_writes = readonly and await (
            await self.execute("PRAGMA query_only")
        ).fetchone() == (0,)
        if restore_writes:
            await self.execute("PRAGMA query_only=ON")
        try:
            await self.execute(
                f"SAVEPOINT {name}" if nested else "BEGIN" if readonly else "BEGIN IMMEDIATE"
            )
            success = False
            try:
                yield
                success = not force_rollback
            finally:
                if nested:
                    if not success:
                        await self.execute(f"ROLLBACK TO {name}")
                    await self.execute(f"RELEASE {name}")
                elif self.in_transaction:
                    await self.execute("COMMIT" if success else "ROLLBACK")
        finally:
            if restore_writes:
                await self.execute("PRAGMA query_only=OFF")

    @asynccontextmanager
    async def file_lock(
        self, name: str, *, shared: bool = False, wait: bool = True
    ) -> AsyncGenerator[None]:
        """Coordinate multi-transaction work, including filesystem publication."""
        file = await asyncio.to_thread(self.path.with_suffix("." + name + ".lock").open, "a")
        try:
            while True:
                try:
                    fcntl.flock(file, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if not wait:
                        raise
                    await asyncio.sleep(0.05)
            yield
        finally:
            file.close()


@asynccontextmanager
async def open_registry_file(
    path: Path, *, mode: str = "rw"
) -> AsyncGenerator[AsyncConnection[TupleRow]]:
    raw = await asyncio.to_thread(open_database, path, mode=mode)
    connection = AsyncConnection[TupleRow](raw, path)
    try:
        yield connection
    finally:
        await connection.run(raw.close, interruptible=False)
