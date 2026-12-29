"""Label each Discussion with its topic, and publish the list Studio searches.

Run by .github/workflows/community.yml, with only Python's standard library.
Posts are written by strangers. Their text is only ever data here: nothing from
it becomes a command, a path, or the name of a label.

The list is made new on every run, so that a deleted post disappears.
"""

import base64
import hashlib
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

SHARED = Path(__file__).resolve().parents[2] / "forge/studio/community.json"
API = "https://api.github.com"
TITLE = 200
MOST = 10_000

POSTS = """
query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    discussions(first: 25, after: $after, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id number title url body createdAt lastEditedAt
        author { login }
        category { slug }
        labels(first: 50) { nodes { id name } }
        comments(last: 50) {
          totalCount
          nodes { createdAt replies(last: 1) { totalCount nodes { createdAt } } }
        }
      }
    }
  }
}
"""
LABELS = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) { labels(first: 100) { nodes { id name } } }
}
"""
ADD = """
mutation($post: ID!, $labels: [ID!]!) {
  addLabelsToLabelable(input: {labelableId: $post, labelIds: $labels}) { clientMutationId }
}
"""
REMOVE = """
mutation($post: ID!, $labels: [ID!]!) {
  removeLabelsFromLabelable(input: {labelableId: $post, labelIds: $labels}) { clientMutationId }
}
"""


class Missing(Exception):
    pass


class GitHub:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, body=None):
        request = urllib.request.Request(
            API + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "User-Agent": "finthesis-community-list",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise Missing(path) from None
            raise

    def graphql(self, query, variables):
        reply = self.call("POST", "/graphql", {"query": query, "variables": variables})
        if reply.get("errors"):
            raise RuntimeError("GitHub refused: " + str(reply["errors"][0].get("type", "error")))
        return reply["data"]


def chosen(body, topics):
    """The topic picked in the form: the first answer under its first "Topic"."""
    lines = iter((body or "").splitlines())
    for line in lines:
        if line.strip() == "### Topic":
            for answer in lines:
                if answer.strip():
                    return answer.strip() if answer.strip() in topics else ""
            break
    return ""


def plain(text, limit):
    """One line, without control characters or ones that reorder the text."""
    kept = "".join(
        " " if c in "\r\n\t" else c
        for c in text or ""
        if c in "\r\n\t\u200c\u200d" or not unicodedata.category(c).startswith("C")
    )
    return " ".join(kept.split())[:limit]


def activity(post):
    moments = [post["createdAt"], post.get("lastEditedAt")]
    for comment in post["comments"]["nodes"]:
        moments.append(comment["createdAt"])
        moments.extend(reply["createdAt"] for reply in comment["replies"]["nodes"])
    return max(m for m in moments if m)


def entry(post, shared):
    """What the list says about one post, or None when it does not belong in it."""
    kinds = {kind["slug"]: kind["id"] for kind in shared["kinds"]}
    kind = kinds.get((post.get("category") or {}).get("slug"))
    labels = [label["name"] for label in post["labels"]["nodes"]]
    address = f"https://github.com/{shared['repository']}/discussions/{int(post['number'])}"
    title = plain(post["title"], TITLE)
    if not kind or shared["hidden_label"] in labels or post["url"] != address or not title:
        return None
    topic = chosen(post["body"], shared["topics"]) or next(
        (name for name in shared["topics"] if name in labels), ""
    )
    comments = post["comments"]
    return {
        "kind": kind,
        "topic": topic,
        "title": title,
        "url": address,
        "author": plain((post.get("author") or {}).get("login"), 39),
        "date": post["createdAt"],
        "replies": comments["totalCount"]
        + sum(comment["replies"]["totalCount"] for comment in comments["nodes"]),
        "active": activity(post),
    }


def document(posts, shared):
    entries = [found for post in posts if (found := entry(post, shared))]
    entries.sort(key=lambda found: (found["active"], found["url"]), reverse=True)
    listed = {"version": 1, "posts": entries[:MOST]}
    return (json.dumps(listed, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def relabel(github, post, known, shared):
    """Give the post the label of its chosen topic, and no other topic's."""
    topic = chosen(post["body"], shared["topics"])
    if not topic or topic not in known:
        return
    has = {label["name"]: label["id"] for label in post["labels"]["nodes"]}
    old = [has[name] for name in shared["topics"] if name in has and name != topic]
    if old:
        github.graphql(REMOVE, {"post": post["id"], "labels": old})
    if topic not in has:
        github.graphql(ADD, {"post": post["id"], "labels": [known[topic]]})


def everything(github, names):
    posts, after = [], None
    while True:
        page = github.graphql(POSTS, {**names, "after": after})["repository"]["discussions"]
        posts.extend(page["nodes"])
        if not page["pageInfo"]["hasNextPage"] or len(posts) >= MOST:
            return posts
        after = page["pageInfo"]["endCursor"]


def publish(github, content, shared):
    """Commit the list to its own branch, which holds nothing else."""
    base = f"/repos/{shared['repository']}/git"
    branch, name = shared["published"]["branch"], shared["published"]["file"]
    if branch in ("main", "master"):
        raise RuntimeError("The list is never written to the main branch.")
    try:
        head = github.call("GET", f"{base}/ref/heads/{branch}")["object"]["sha"]
    except Missing:
        head = None
    if head:
        tree = github.call("GET", f"{base}/commits/{head}")["tree"]["sha"]
        same = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
        files = github.call("GET", f"{base}/trees/{tree}")["tree"]
        if any(f["path"] == name and f["sha"] == same for f in files):
            return False
    encoded = {"content": base64.b64encode(content).decode(), "encoding": "base64"}
    blob = github.call("POST", f"{base}/blobs", encoded)["sha"]
    listing = [{"path": name, "mode": "100644", "type": "blob", "sha": blob}]
    tree = github.call("POST", f"{base}/trees", {"tree": listing})["sha"]
    commit = github.call(
        "POST",
        f"{base}/commits",
        {"message": "Update the list of posts", "tree": tree, "parents": [head] if head else []},
    )["sha"]
    if head:
        github.call("PATCH", f"{base}/refs/heads/{branch}", {"sha": commit, "force": False})
    else:
        github.call("POST", f"{base}/refs", {"ref": f"refs/heads/{branch}", "sha": commit})
    return True


def run(github, shared):
    owner, repository = shared["repository"].split("/")
    names = {"owner": owner, "name": repository}
    posts = everything(github, names)
    labels = github.graphql(LABELS, names)["repository"]["labels"]["nodes"]
    known = {label["name"]: label["id"] for label in labels if label["name"] in shared["topics"]}
    for name in shared["topics"]:
        if name not in known:
            print(f"The label {name!r} does not exist. Make it under Issues, Labels.")
    failed = 0
    for post in posts:
        try:
            relabel(github, post, known, shared)
        except (RuntimeError, OSError):
            failed += 1
    changed = publish(github, document(posts, shared), shared)
    print(f"{len(posts)} posts read; the list {'was updated' if changed else 'is unchanged'}.")
    if failed:
        print(f"{failed} posts could not be labelled.")
    return 1 if failed else 0


if __name__ == "__main__":
    if not re.fullmatch(r"\S+", os.environ.get("GITHUB_TOKEN", "")):
        sys.exit("GITHUB_TOKEN is missing.")
    sys.exit(run(GitHub(os.environ["GITHUB_TOKEN"]), json.loads(SHARED.read_text("utf-8"))))
