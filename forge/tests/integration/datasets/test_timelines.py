"""Timeline grouping and historical references over rollback-only registry evidence."""

from sqlite3 import OperationalError
from typing import Any
from unittest.mock import Mock

import pytest

from forge.datasets import query, views
from forge.shared.database.sqlite import AsyncConnection, AsyncCursor, TupleRow

pytestmark = [pytest.mark.integration, pytest.mark.database]
START = 1793059200123456789


@pytest.mark.asyncio
async def test_timeline_query_errors_do_not_become_empty_pages(
    database: AsyncConnection[TupleRow],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    execute = Mock(wraps=AsyncCursor[Any].execute)

    async def fail_page(self: AsyncCursor[Any], sql: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(sql, str) and "WITH registered" in sql:
            raise OperationalError("test timeline query failure")
        return await execute(self, sql, *args, **kwargs)

    monkeypatch.setattr(AsyncCursor, "execute", fail_page)
    with pytest.raises(OperationalError, match="test timeline query failure"):
        await views.page(
            database, query.DatasetRequest("list", view="timelines", operation="normalize")
        )
