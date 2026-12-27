"""The trading filter against labelled examples and its stated precedence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from forge.lab.discovery import relevance
from forge.lab.discovery.definitions import Subject, builtin
from forge.shared.errors import FinThesisError

from .test_discovery import record

EXAMPLES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "relevance_examples.json").read_text(encoding="utf-8")
)
BUILTIN = {item.id for item in builtin()}


def judge(
    name: str = "thing",
    description: str = "",
    topics: list[str] | None = None,
    categories: list[str] | None = None,
    tagged: bool = False,
) -> relevance.Verdict:
    subject = Subject(record(1, name, description=description, topics=topics or []))
    rules = relevance.Relevance(relevance.builtin())
    return rules.judge(subject, categories or [], builtin=BUILTIN, tagged=tagged)


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e["full_name"])
def test_confirmed_examples_are_classified_correctly(example: dict[str, Any]) -> None:
    verdict = judge(
        example["full_name"].split("/")[1],
        example["description"],
        example["topics"],
        example["categories"],
    )
    assert (verdict.label == "trading") is (example["expected"] == "trading"), verdict


def test_general_categories_exist() -> None:
    assert set(relevance.builtin().general_categories) <= BUILTIN


def test_weak_evidence_needs_two_different_signals() -> None:
    assert judge(topics=["risk-management"], description="Risk management").label == "unrelated"
    assert judge(topics=["risk-management", "volatility"]).label == "trading"


def test_blocking_overrides_weak_evidence_and_phrases_but_not_a_strong_topic() -> None:
    assert judge(description="Price trading cards").label == "unrelated"
    assert judge(description="An order book for a video game").label == "unrelated"
    assert judge(topics=["trading", "games"]).label == "trading"


def test_a_tool_needs_a_general_or_custom_category() -> None:
    assert judge(categories=["machine-learning"]).label == "tool"
    assert judge(categories=["my-own-rule"]).label == "tool"
    assert judge(categories=["risk-management"]).label == "unrelated"
    assert judge(topics=["solidity"], categories=["smart-contracts"]).label == "tool"


def test_the_reader_tag_overrides_a_blocking_term() -> None:
    assert judge(topics=["cybersecurity"], tagged=True).label == "trading"


def test_evidence_is_named() -> None:
    assert judge(topics=["algorithmic-trading"]).evidence == ["topic algorithmic-trading"]


def test_a_user_file_replaces_only_what_it_names(tmp_path: Path) -> None:
    (tmp_path / "relevance.toml").write_text('schema_version = 1\nstrong_topics = ["solidity"]\n')
    rules, problem = relevance.load(tmp_path)
    assert not problem
    assert rules.strong_topics == {"solidity"} and rules.strong_phrases

    (tmp_path / "relevance.toml").write_text("not = [toml")
    rules, problem = relevance.load(tmp_path)
    assert problem and "trading" in rules.strong_topics


def test_invalid_rules_explain_the_problem() -> None:
    with pytest.raises(FinThesisError, match="schema_version"):
        relevance.parse("schema_version = 2")
