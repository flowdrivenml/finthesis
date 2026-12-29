"""`ft practice`: what a coding agent may do with Practice.

It can look at counts and titles, read the rules, and suggest cards. There is no
command to answer, grade or keep a card, and none shows an answer.
"""

import argparse
import json
import sys
from pathlib import Path

from forge.practice import inbox
from forge.practice.errors import PracticeError


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="practice_action", required=True)
    commands.add_parser("today", help="How many questions are waiting, by subject. No answers.")
    commands.add_parser("weak", help="What is often forgotten, by subject and title.")
    commands.add_parser("guide", help="The form of a card and the rules, for an agent.")
    suggest = commands.add_parser("suggest", help="Put cards in “Waiting for you”.")
    suggest.add_argument("file", help="A JSON file of cards, or - for standard input.")


def _read(name: str) -> str:
    try:
        if name == "-":
            return sys.stdin.read(inbox.LARGEST_FILE + 1)
        with Path(name).open(encoding="utf-8") as file:
            return file.read(inbox.LARGEST_FILE + 1)
    except (OSError, UnicodeDecodeError) as error:
        raise PracticeError(f"The file cannot be read: {name}") from error


def run(arguments: argparse.Namespace) -> int:
    # Loaded here: every other command must work without what Practice needs.
    try:
        from forge.practice.service import Practice
    except ModuleNotFoundError as error:
        raise PracticeError(
            f"Practice needs {error.name}. It is installed with Studio: update your install."
        ) from error
    practice = Practice()
    action = arguments.practice_action
    result: dict[str, object]
    if action == "guide":
        result = {"guide": inbox.GUIDE}
        lines = [inbox.GUIDE.rstrip()]
    elif action == "today":
        today = practice.agent_today()
        result = today
        lines = [f"Waiting today: {today['waiting']}"] + [
            f"  {subject}: {count}" for subject, count in today["by_subject"].items()
        ]
    elif action == "weak":
        found = practice.agent_weak()["often_forgotten"]
        result = {"often_forgotten": found}
        lines = [
            f"  {each['subject']}: {each['title']} (forgotten {each['forgotten']}×)"
            for each in found
        ] or ["Nothing has been forgotten yet."]
    else:
        added = practice.suggest(inbox.read(_read(arguments.file)), "a coding agent")
        result = {"waiting_for_you": added}
        lines = [f"{added} waiting. The person decides in Practice whether to keep them."]
    print(json.dumps(result, ensure_ascii=False) if arguments.as_json else "\n".join(lines))
    return 0
