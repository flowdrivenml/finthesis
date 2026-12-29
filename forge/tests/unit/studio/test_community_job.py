"""GitHub's side of the community: the forms, and the job that makes the list.

The job runs only from main, so it is tried here against invented examples.
"""

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
SHARED: dict[str, Any] = json.loads((ROOT / "forge/studio/community.json").read_text())
REPOSITORY = f"https://github.com/{SHARED['repository']}/discussions/"


def _job() -> Any:
    path = ROOT / ".github/scripts/community_list.py"
    spec = importlib.util.spec_from_file_location("community_list", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


job = _job()


def post(number: int = 1, *, topic: str = "Crypto", **changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "id": f"D_{number}",
        "number": number,
        "title": f"Test post {number}",
        "url": REPOSITORY + str(number),
        "body": f"### Topic\n\n{topic}\n\n### What you did\n\nA secret method.",
        "createdAt": "2026-01-01T00:00:00Z",
        "lastEditedAt": None,
        "author": {"login": "test-author"},
        "category": {"slug": "research"},
        "labels": {"nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
    }
    return found | changes


def labelled(*names: str) -> dict[str, Any]:
    return {"nodes": [{"id": "L_" + name, "name": name} for name in names]}


def listed(*posts: dict[str, Any]) -> list[dict[str, Any]]:
    return json.loads(job.document(list(posts), SHARED))["posts"]


@pytest.mark.parametrize("topic", SHARED["topics"])
def test_every_topic_is_read(topic: str) -> None:
    assert listed(post(topic=topic))[0]["topic"] == topic


@pytest.mark.parametrize(
    "body",
    [
        "No form was used",
        "### Topic\n\n_No response_",
        "### Topic\n\nCrypto, Stocks",
        "### Topic\n\nMemes\n\n### Topic\n\nCrypto",
        "### Topic\n\n$(rm -rf /)",
        "### Topic",
        "",
        None,
    ],
)
def test_no_or_unknown_topic_makes_no_label(body: str | None) -> None:
    assert job.chosen(body, SHARED["topics"]) == ""


def test_of_two_headings_the_form_s_own_is_first() -> None:
    assert job.chosen("### Topic\n\nRisk\n\ntext\n### Topic\n\nCrypto", SHARED["topics"]) == "Risk"


def test_the_list_has_no_post_text_and_counts_replies() -> None:
    comments: dict[str, Any] = {
        "totalCount": 2,
        "nodes": [
            {"createdAt": "2026-02-01T00:00:00Z", "replies": {"totalCount": 0, "nodes": []}},
            {
                "createdAt": "2026-01-05T00:00:00Z",
                "replies": {"totalCount": 3, "nodes": [{"createdAt": "2026-03-01T00:00:00Z"}]},
            },
        ],
    }
    found = listed(post(comments=comments))[0]
    assert set(found) == {"kind", "topic", "title", "url", "author", "date", "replies", "active"}
    assert found["replies"] == 5
    assert found["active"] == "2026-03-01T00:00:00Z"
    assert "secret method" not in json.dumps(found)


def test_changed_deleted_moved_and_hidden_posts() -> None:
    assert listed(post(title="Before"))[0]["title"] == "Before"
    assert listed(post(title="After", topic="Risk"))[0]["topic"] == "Risk"
    # Deleted or transferred: GitHub no longer returns it, and the list is new each time.
    assert [p["url"] for p in listed(post(2))] == [REPOSITORY + "2"]
    assert listed(post(category={"slug": "announcements"})) == []
    assert listed(post(category=None)) == []
    assert listed(post(labels=labelled("not-in-studio"))) == []
    assert listed(post(url="https://github.com/someone/else/discussions/1")) == []
    assert listed(post(category={"slug": "questions"}))[0]["kind"] == "question"


@pytest.mark.parametrize(
    "title",
    [
        "`rm -rf ~`",
        "$(curl example.com) && echo",
        "'; DROP TABLE posts; --",
        'He said "quoted"',
        "<script>alert(1)</script>",
        "Ключ 研究 🧪",
        "${{ github.token }}",
    ],
)
def test_strange_titles_stay_text(title: str) -> None:
    assert listed(post(title=title))[0]["title"] == title


def test_long_and_hidden_characters_are_cut() -> None:
    assert len(listed(post(title="a" * 10_000))[0]["title"]) == 200
    assert listed(post(title="safe\u202egnp.exe\x00\nline"))[0]["title"] == "safegnp.exe line"
    assert listed(post(title="\u202e")) == []
    assert listed(post(author=None))[0]["author"] == ""


class Fake:
    """GitHub as far as the job uses it."""

    def __init__(self, posts: list[dict[str, Any]], labels: list[str] | None = None) -> None:
        self.posts = posts
        self.labels = SHARED["topics"] if labels is None else labels
        self.changes: list[tuple[str, str, list[str]]] = []
        self.calls: list[tuple[str, str]] = []
        self.blobs: dict[str, bytes] = {}
        self.head: str | None = None
        self.file = ""

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if query == job.POSTS:
            start = int(variables["after"] or 0)
            page = {"hasNextPage": start + 25 < len(self.posts), "endCursor": str(start + 25)}
            nodes = self.posts[start : start + 25]
            return {"repository": {"discussions": {"pageInfo": page, "nodes": nodes}}}
        if query == job.LABELS:
            return {"repository": {"labels": labelled(*self.labels)}}
        kind = "add" if query == job.ADD else "remove"
        self.changes.append((kind, variables["post"], variables["labels"]))
        return {}

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((method, path))
        if method == "GET" and "/ref/heads/" in path:
            if not self.head:
                raise job.Missing(path)
            return {"object": {"sha": self.head}}
        if method == "GET" and "/commits/" in path:
            return {"tree": {"sha": "tree"}}
        if method == "GET" and "/trees/" in path:
            return {"tree": [{"path": "posts.json", "sha": self.file}]}
        assert body is not None
        if path.endswith("/blobs"):
            import base64
            import hashlib

            content = base64.b64decode(body["content"])
            sha = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
            self.blobs[sha] = content
            self.file = sha
            return {"sha": sha}
        if "/refs" in path:
            assert body.get("force") is not True
            self.head = body["sha"]
        return {"sha": f"sha{len(self.calls)}"}


def test_only_known_labels_are_added_and_an_old_topic_removed() -> None:
    fake = Fake(
        [
            post(1, topic="Risk"),
            post(2, topic="Memes"),
            post(3, topic="Stocks", labels=labelled("Crypto", "bug")),
            post(4, topic="Crypto", labels=labelled("Crypto")),
        ]
    )
    assert job.run(fake, SHARED) == 0
    assert fake.changes == [
        ("add", "D_1", ["L_Risk"]),
        ("remove", "D_3", ["L_Crypto"]),
        ("add", "D_3", ["L_Stocks"]),
    ]


def test_a_missing_label_does_not_stop_the_list() -> None:
    fake = Fake([post(1)], labels=[])
    assert job.run(fake, SHARED) == 0
    assert fake.changes == [] and fake.head


def test_the_list_goes_only_to_its_branch_and_only_when_it_changes() -> None:
    fake = Fake([post(n) for n in range(1, 61)])
    job.run(fake, SHARED)
    assert len(json.loads(fake.blobs[fake.file])["posts"]) == 60
    assert not [path for _, path in fake.calls if "heads/main" in path]
    fake.calls.clear()
    job.run(fake, SHARED)
    assert not [method for method, _ in fake.calls if method != "GET"]
    fake.posts = fake.posts[1:]
    job.run(fake, SHARED)
    assert ("PATCH", f"/repos/{SHARED['repository']}/git/refs/heads/community-list") in fake.calls
    with pytest.raises(RuntimeError):
        job.publish(fake, b"", SHARED | {"published": {"branch": "main", "file": "posts.json"}})


def test_the_forms_agree_with_studio() -> None:
    folder = ROOT / ".github/DISCUSSION_TEMPLATE"
    assert {p.stem for p in folder.glob("*.yml")} == {k["slug"] for k in SHARED["kinds"]}
    for kind in SHARED["kinds"]:
        slug = re.sub(r"[^a-z0-9]+", "-", kind["category"].lower()).strip("-")
        assert slug == kind["slug"]
        body = yaml.safe_load((folder / f"{kind['slug']}.yml").read_text())["body"]
        fields = {f["id"]: f for f in body if f["type"] != "markdown"}
        assert body[0]["attributes"]["value"].splitlines() == ["- " + r for r in SHARED["rules"]]
        assert fields["topic"]["attributes"]["label"] == "Topic"
        assert fields["topic"]["attributes"]["options"] == SHARED["topics"]
        for ask in kind["asks"]:
            assert fields[ask["id"]]["attributes"]["label"] == ask["label"]
        if kind["share"]:
            assert "data" in fields


def test_the_workflow_runs_no_post_text_and_pins_its_actions() -> None:
    text = (ROOT / ".github/workflows/community.yml").read_text()
    assert "github.event.discussion" not in text
    for used in re.findall(r"uses: (\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used)
    flow = yaml.safe_load(text)
    assert flow["permissions"] == {}
    assert flow["jobs"]["list"]["permissions"] == {"contents": "write", "discussions": "write"}
    assert [s["run"] for s in flow["jobs"]["list"]["steps"] if "run" in s] == [
        "python3 -I .github/scripts/community_list.py"
    ]
