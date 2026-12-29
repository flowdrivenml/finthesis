"""Studio adapter for Practice. Everything stays on this computer.

There is no route that answers, grades or marks anything as known for the person:
an answer is shown only after theirs, and only their rating is saved.
"""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from forge.practice.errors import PracticeError
from forge.practice.models import (
    PracticeCardFields,
    PracticeExplained,
    PracticeIdea,
    PracticeIdeaFields,
    PracticeIdeas,
    PracticeImported,
    PracticeMentions,
    PracticeMyCards,
    PracticeNoteFields,
    PracticeNotes,
    PracticeQuestion,
    PracticeStudied,
    PracticeStudy,
    PracticeSubjects,
    PracticeToday,
    PracticeWaiting,
)
from forge.practice.service import Moved, Practice
from forge.practice.states import Rating, State


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PracticeCheck(_Body):
    card: str = Field(max_length=80)
    turn: int = Field(ge=0)
    response: str = Field(default="", max_length=4000)
    gave_up: bool = False
    claim: bool = False


class PracticeRate(_Body):
    card: str = Field(max_length=80)
    turn: int = Field(ge=0)
    rating: Rating


class PracticeAsk(_Body):
    idea: str = Field(default="", max_length=80)
    card: str = Field(default="", max_length=80)


class PracticeSwitch(_Body):
    on: bool


class PracticeAdded(_Body):
    id: str


class PracticeApply(_Body):
    kind: str = Field(max_length=10)
    text: str = Field(max_length=2000)


class PracticeMerge(_Body):
    target: str = Field(max_length=80)


class PracticeText(_Body):
    text: str = Field(max_length=20_000)


class PracticeImport(_Body):
    content: str = Field(max_length=30 * 1024**2)


def router(practice: Practice) -> APIRouter:
    api = APIRouter(prefix="/practice")

    def safely[Result](work: Callable[[], Result]) -> Result:
        # Not 409: Studio reads that as a question about the database.
        try:
            return work()
        except Moved as error:
            raise HTTPException(410, str(error)) from error
        except PracticeError as error:
            raise HTTPException(422, str(error)) from error

    @api.get("/today")
    def today() -> PracticeToday:
        return safely(practice.today)

    @api.get("/waiting")
    def waiting() -> PracticeWaiting:
        try:
            return PracticeWaiting(waiting=practice.waiting())
        except PracticeError:
            # The page says what is wrong; the sidebar stays quiet.
            return PracticeWaiting(waiting=0)

    @api.post("/check")
    def check(body: PracticeCheck) -> PracticeQuestion:
        return safely(
            lambda: practice.check(
                body.card, body.turn, body.response, gave_up=body.gave_up, claim=body.claim
            )
        )

    @api.post("/rate")
    def rate(body: PracticeRate) -> None:
        safely(lambda: practice.rate(body.card, body.turn, body.rating))

    @api.post("/undo")
    def undo() -> None:
        safely(practice.undo)

    @api.post("/ask")
    def ask(body: PracticeAsk) -> PracticeQuestion:
        return safely(lambda: practice.ask(idea=body.idea, card=body.card))

    @api.post("/hand")
    def hand(body: PracticeSwitch) -> None:
        safely(lambda: practice.hand(body.on))

    @api.post("/badge")
    def badge(body: PracticeSwitch) -> None:
        safely(lambda: practice.badge(body.on))

    @api.get("/subjects")
    def subjects() -> PracticeSubjects:
        return safely(practice.subjects)

    @api.post("/subjects/{subject}")
    def switch(subject: str, body: PracticeSwitch) -> None:
        safely(lambda: practice.switch(subject, body.on))

    @api.get("/ideas")
    def ideas(
        search: str = "", state: State | None = None, subject: str = "", offset: int = 0
    ) -> PracticeIdeas:
        return safely(
            lambda: practice.ideas(
                search=search[:200], state=state, subject=subject, offset=max(0, offset)
            )
        )

    @api.post("/ideas")
    def add(body: PracticeIdeaFields) -> PracticeAdded:
        return safely(lambda: PracticeAdded(id=practice.add(body)))

    @api.get("/ideas/{identity}")
    def idea(identity: str) -> PracticeIdea:
        return safely(lambda: practice.idea(identity))

    @api.post("/ideas/{identity}")
    def edit(identity: str, body: PracticeIdeaFields) -> None:
        safely(lambda: practice.edit(identity, body))

    @api.post("/ideas/{identity}/claim")
    def claim(identity: str) -> None:
        safely(lambda: practice.claim(identity))

    @api.post("/ideas/{identity}/use")
    def use(identity: str, body: PracticeApply) -> None:
        safely(lambda: practice.use(identity, body.kind, body.text))

    @api.post("/ideas/{identity}/merge")
    def merge(identity: str, body: PracticeMerge) -> None:
        safely(lambda: practice.merge(identity, body.target))

    @api.post("/ideas/{identity}/unmerge")
    def unmerge(identity: str) -> None:
        safely(lambda: practice.unmerge(identity))

    @api.post("/ideas/{identity}/remove")
    def remove(identity: str) -> None:
        safely(lambda: practice.remove(identity))

    @api.get("/mine")
    def mine() -> PracticeMyCards:
        return safely(practice.mine)

    @api.post("/mine")
    def add_card(body: PracticeCardFields) -> PracticeAdded:
        return safely(lambda: PracticeAdded(id=practice.add_card(body)))

    @api.post("/study")
    def study(body: PracticeStudy) -> PracticeStudied:
        return safely(lambda: practice.study(body))

    @api.post("/explain")
    def explain(body: PracticeText) -> PracticeExplained:
        return safely(lambda: practice.explain(body.text[:1000]))

    @api.post("/mentions")
    def mentions(body: PracticeText) -> PracticeMentions:
        try:
            return practice.mentions(body.text)
        except PracticeError:
            return PracticeMentions(found=0, known=0, fading=0)

    @api.post("/paper-line")
    def paper_line(body: PracticeSwitch) -> None:
        safely(lambda: practice.paper_line(body.on))

    @api.get("/notes")
    def notes(search: str = "") -> PracticeNotes:
        return safely(lambda: practice.notes(search[:200]))

    @api.post("/notes")
    def add_note(body: PracticeNoteFields) -> PracticeAdded:
        return safely(lambda: PracticeAdded(id=practice.add_note(body)))

    @api.post("/notes/{identity}")
    def edit_note(identity: str, body: PracticeText) -> None:
        safely(lambda: practice.edit_note(identity, body.text))

    @api.post("/notes/{identity}/remove")
    def remove_note(identity: str) -> None:
        safely(lambda: practice.remove_note(identity))

    @api.get("/export")
    def export() -> Response:
        return Response(
            safely(practice.export),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="finthesis-practice.json"'},
        )

    @api.post("/import")
    def take_in(body: PracticeImport) -> PracticeImported:
        return safely(lambda: practice.take_in(body.content))

    return api
