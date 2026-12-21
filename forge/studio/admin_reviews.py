"""One-use, registry-bound reviews of a server-selected action."""

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.shared.errors import FinThesisError


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AdminApproval(Input):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    target: str = Field(max_length=128)


class AdminReview(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    registry: str
    effect: str
    rows: list[dict[str, str]]
    target: str = ""
    plan: str = ""


class AdminResult(BaseModel):
    message: str
    rows: list[dict[str, str]] = Field(default_factory=list[dict[str, str]])


type Apply = Callable[[], Awaitable[AdminResult]]


@dataclass(frozen=True)
class Pending:
    review: AdminReview
    expires: float
    apply: Apply


class Reviews:
    """Hold only actionable reviews. No client-supplied paths or plans are applied."""

    def __init__(self) -> None:
        self.entries: OrderedDict[str, Pending] = OrderedDict()
        self.lock = Lock()

    def register(self, review: AdminReview, apply: Apply) -> AdminReview:
        if review.target:
            with self.lock:
                if len(self.entries) >= 16:
                    self.entries.popitem(last=False)
                self.entries[review.id] = Pending(review, time.monotonic() + 300, apply)
        return review

    async def confirm(self, request: AdminApproval, registry: str) -> AdminResult:
        with self.lock:
            pending = self.entries.pop(request.id, None)
        if (
            not pending
            or pending.expires < time.monotonic()
            or pending.review.target != request.target
            or pending.review.registry != registry
        ):
            raise HTTPException(409, "Review expired, changed or already used. Review again.")
        try:
            return await pending.apply()
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(
                409, "Workspace busy or evidence changed. Check current status before retrying."
            ) from exc
