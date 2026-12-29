"""Managed notebook defaults must never resolve an overlapping ID in another registry."""

from pathlib import Path
from uuid import uuid4

import pytest

from forge.datasets import MarketData

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.mark.parametrize("value", ["", "unknown:0", "production:invalid", None])
def test_bad_launch_context(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv("FINTHESIS_RESEARCH_PROJECT", str(uuid4()))
    if value is not None:
        monkeypatch.setenv("FINTHESIS_RESEARCH_REGISTRY", value)
    else:
        monkeypatch.delenv("FINTHESIS_RESEARCH_REGISTRY", raising=False)
    with pytest.raises(ValueError, match="Invalid managed research registry"):
        MarketData(root=workspace)
