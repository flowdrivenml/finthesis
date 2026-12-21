"""Database-wide ranking maintenance coordination, inside existing workspace ownership."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from forge.shared.database.sqlite import AsyncConnection, TupleRow


@asynccontextmanager
async def ranking_lock(
    c: AsyncConnection[TupleRow], *, shared: bool = False
) -> AsyncGenerator[None]:
    """Session lock spans collection's separate transactions and artifact publication."""
    async with c.file_lock("ranking", shared=shared):
        yield
