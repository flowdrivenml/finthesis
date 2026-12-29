"""Studio adapter for Practice. Everything stays on this computer.

There is no route that answers, grades or marks anything as known for the person:
an answer is shown only after theirs, and only their rating is saved.
"""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from forge.practice.anki import Anki
from forge.practice.errors import PracticeError
from forge.practice.helpers import Action, Helpers
from forge.practice.models import (
    PracticeAnki,
    PracticeBroughtBack,
    PracticeCardFields,
    PracticeExplained,
    PracticeHelp,
    PracticeHelperChoice,
    PracticeHelpers,
    PracticeIdea,
    PracticeIdeaFields,
    PracticeIdeas,
    PracticeImported,
    PracticeInbox,
    PracticeMentions,
    PracticeModels,
    PracticeMyCards,
    PracticeNoteFields,
    PracticeNotes,
    PracticeQuestion,
    PracticeSend,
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


class PracticeAskHelper(_Body):
    action: Action
    card: str = Field(default="", max_length=80)
    turn: int = Field(default=0, ge=0)
    text: str = Field(default="", max_length=20_000)


class PracticePort(_Body):
    port: int = Field(ge=1, le=65535)


class PracticeKey(_Body):
    # No limits here: a rejected value must never come back in an error.
    key: str


def router(
    practice: Practice, helpers: Helpers | None = None, anki: Anki | None = None
) -> APIRouter:
    api = APIRouter(prefix="/practice")
    chosen = helpers or Helpers(practice)
    phone = anki or Anki()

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

    @api.get("/inbox")
    def inbox() -> PracticeInbox:
        return safely(practice.inbox)

    @api.post("/inbox/{identity}/keep")
    def keep(identity: int, body: PracticeCardFields) -> PracticeAdded:
        return safely(lambda: PracticeAdded(id=practice.keep(identity, body)))

    @api.post("/inbox/{identity}/discard")
    def discard(identity: int) -> None:
        safely(lambda: practice.discard(identity))

    @api.get("/helpers")
    def helper_state() -> PracticeHelpers:
        return safely(chosen.state)

    @api.post("/helpers")
    def choose(body: PracticeHelperChoice) -> None:
        safely(lambda: chosen.choose(body))

    @api.post("/helpers/models")
    def models(body: PracticePort) -> PracticeModels:
        return safely(lambda: chosen.models(body.port))

    @api.post("/helpers/agree")
    def agree() -> None:
        safely(chosen.agree)

    @api.post("/helpers/key")
    def save_key(body: PracticeKey) -> None:
        safely(lambda: chosen.save_key(body.key))

    @api.post("/helpers/forget-key")
    def forget_key() -> None:
        safely(chosen.forget_key)

    @api.post("/helpers/ask")
    def helper_ask(body: PracticeAskHelper) -> PracticeHelp:
        return safely(
            lambda: chosen.ask(body.action, card=body.card, turn=body.turn, text=body.text)
        )

    @api.get("/anki")
    def anki_cards() -> PracticeAnki:
        return safely(practice.anki_cards)

    @api.post("/anki/send")
    def send(body: PracticeSend) -> int:
        return safely(
            lambda: practice.send_to_anki(
                subjects=body.subjects, ideas=body.ideas, own=body.own, cards_=body.cards
            )
        )

    @api.get("/anki/file")
    def anki_file() -> Response:
        return Response(
            safely(practice.anki_file),
            media_type="application/octet-stream",
            headers={"Content-Disposition": 'attachment; filename="finthesis-practice.apkg"'},
        )

    @api.post("/anki/take-back")
    def take_back(body: PracticeAsk) -> None:
        safely(lambda: practice.take_back(body.card))

    @api.post("/anki/bring-back")
    def bring_back() -> PracticeBroughtBack:
        return safely(lambda: practice.bring_back(phone))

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
