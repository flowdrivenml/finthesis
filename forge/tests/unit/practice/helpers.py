from __future__ import annotations

from forge.practice import numbers
from forge.practice.models import PracticeQuestion
from forge.practice.service import Practice
from forge.practice.states import Rating


def right_response(practice: Practice, question: PracticeQuestion) -> str:
    card = practice.deck.cards.get(question.card)
    if card and card.kind == "number":
        return repr(numbers.make(card.maker, f"{card.id}:{question.turn}").expected)
    if card and card.kind == "code":
        return str(question.options.index(card.options[card.right]))
    if card and card.kind == "mistake":
        return str(card.right)
    return "in my own words"


def answer(
    practice: Practice, card: str, rating: Rating = "knew", *, claim: bool = False
) -> PracticeQuestion:
    question = practice.ask(card=card)
    if rating == "forgot":
        shown = practice.check(card, question.turn, gave_up=True, claim=claim)
    else:
        shown = practice.check(card, question.turn, right_response(practice, question), claim=claim)
    practice.rate(card, question.turn, rating)
    return shown
