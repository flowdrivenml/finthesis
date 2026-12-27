"""Bring a project's files to this computer. Nothing from the project is ever run.

Git runs with no user or system configuration, so no hooks, filters or helpers of
this computer apply, and only https to a few public sites is spoken. Submodules are
never fetched.
"""

import hashlib
import json
import os
import posixpath
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPMessage
from pathlib import Path, PurePosixPath
from typing import IO, Any, cast
from urllib.parse import quote, unquote, urlsplit

from forge.shared.errors import FinThesisError

LARGE_FILE = 25 * 1024**2
MAX_BYTES = 2 * 1024**3
MAX_FILES = 50_000
# Rebuilt by each computer, often huge, and never part of the research.
SKIPPED_FOLDERS = {".venv", "venv", "node_modules", "__pycache__", ".ipynb_checkpoints"}
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,100}")
_SHA = re.compile(r"[0-9a-f]{40}")
_LFS = b"version https://git-lfs.github.com/spec/v1\n"
_HOSTS = (
    "github.com",
    "githubusercontent.com",
    "github-cloud.s3.amazonaws.com",
    "gitlab.com",
    "huggingface.co",
    "hf.co",
)
_SITES = {
    "github.com": "github.com",
    "www.github.com": "github.com",
    "gist.github.com": "gist.github.com",
    "gitlab.com": "gitlab.com",
    "huggingface.co": "huggingface.co",
    "colab.research.google.com": "colab",
}
OTHER_SITE = "Links from GitHub, Gist, GitLab, Colab (GitHub notebooks) and Hugging Face work."

type Progress = Callable[[str], None]


@dataclass(frozen=True)
class Link:
    owner: str
    repo: str
    view: str = ""  # "", "tree", "blob" or "commit"
    rest: tuple[str, ...] = ()
    host: str = "github.com"

    @property
    def path(self) -> str:
        return f"{self.owner}/{self.repo}" if self.owner else self.repo

    @property
    def url(self) -> str:
        return f"https://{self.host}/{self.path}"

    @property
    def source(self) -> str:
        """The address as it is remembered, including what it points at."""
        if not self.view:
            return self.url
        mark = "/-/" if self.host == "gitlab.com" else "/"
        return self.url + mark + "/".join((self.view, *self.rest))

    @property
    def ssh(self) -> str:
        host = "hf.co" if self.host == "huggingface.co" else self.host
        return f"git@{host}:{self.path}.git"


@dataclass(frozen=True)
class Large:
    """A file left out until the reader asks for it."""

    path: str
    size: int | None
    oid: str
    lfs: bool


@dataclass(frozen=True)
class Checkout:
    ref: str
    commit: str
    focus: str
    large: tuple[Large, ...]
    notes: tuple[str, ...]
    wanted: str = ""  # what was fetched, to look for updates
    access: str = ""  # "", "helper" or "ssh" when this computer's Git access was needed


@dataclass(frozen=True)
class Change:
    status: str  # "added", "changed" or "removed"
    path: str


@dataclass(frozen=True)
class Updates:
    commit: str
    files: tuple[Change, ...] = ()
    local: tuple[str, ...] = ()  # the reader's own changes


def helpers() -> list[str]:
    """The names of this computer's Git credential helpers. Git runs them itself;
    FinThesis never sees a password."""
    env = {
        k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k == "GIT_CONFIG_GLOBAL"
    }
    try:
        done = subprocess.run(
            [
                "git",
                "config",
                "--global",
                "--get-regexp",
                r"^credential\..*helper$|^credential\.helper$",
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.replace(" ", "=", 1) for line in done.stdout.splitlines() if " " in line]


def parse_link(value: str) -> Link:
    text = value.strip()
    if text.startswith(tuple(host + "/" for host in _SITES)):
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as exc:
        raise FinThesisError("That link cannot be read.") from exc
    if parts.scheme != "https":
        raise FinThesisError("Only https links are accepted.")
    host = _SITES.get(parts.hostname or "")
    if not host or parts.username or port:
        raise FinThesisError(OTHER_SITE)
    path = [unquote(p) for p in parts.path.split("/") if p]
    if any(p in {".", ".."} or "/" in p or "\\" in p or "\0" in p for p in path):
        raise FinThesisError("That link leaves the repository.")
    if host == "colab":
        if path[:1] == ["github"]:
            return parse_link("https://github.com/" + quote("/".join(path[1:])))
        if path[:1] == ["gist"]:
            return parse_link("https://gist.github.com/" + quote("/".join(path[1:3])))
        raise FinThesisError(
            "Only Colab links to GitHub or Gist notebooks work. Download a Drive notebook "
            "and drop the file."
        )
    if host == "gist.github.com":
        if not 1 <= len(path) <= 2 or not re.fullmatch(r"[0-9a-f]{5,40}", path[-1]):
            raise FinThesisError("That is not a Gist link.")
        return Link("", path[-1].removesuffix(".git"), host=host)
    extra: list[str] = []
    if host == "gitlab.com":
        mark = path.index("-") if "-" in path else len(path)
        names, extra = path[:mark], path[mark + 1 :]
    else:
        # Hugging Face puts datasets and spaces under their own first part.
        count = 3 if host == "huggingface.co" and path[:1] in (["datasets"], ["spaces"]) else 2
        names, extra = path[:count], path[count:]
        if len(names) < count:
            names = []
    if len(names) < 2:
        raise FinThesisError("That is not a repository link.")
    names[-1] = names[-1].removesuffix(".git")
    if not all(_NAME.fullmatch(p) and p.strip(".") for p in names):
        raise FinThesisError("That is not a repository link.")
    view, rest = "", tuple[str, ...]()
    if extra:
        view, rest = extra[0], tuple(extra[1:])
        if host == "huggingface.co" and view == "resolve":
            view = "blob"
        if view not in {"tree", "blob", "commit"} or not rest:
            raise FinThesisError("Link to a repository, branch, tag, commit, folder or notebook.")
    return Link("/".join(names[:-1]), names[-1], view, rest, host)


def check(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise FinThesisError("The import was cancelled.")


def _size(folder: Path) -> int:
    total = 0
    for base, _, names in os.walk(folder):
        for name in names:
            with suppress(OSError):
                total += os.lstat(os.path.join(base, name)).st_size
    return total


class Git:
    """One working tree. `protocol` is "file" only in tests."""

    def __init__(
        self, tree: Path, cancel: threading.Event, protocol: str = "https", access: str = ""
    ) -> None:
        self.tree = tree
        self.cancel = cancel
        self.protocol = protocol
        self.access = access

    def run(self, *args: str, limit: bool = False) -> bytes:
        check(self.cancel)
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_") or key == "GIT_SSL_CAINFO"
        }
        env |= {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "false",
            "GIT_CEILING_DIRECTORIES": str(self.tree.parent),
            "LC_ALL": "C",
            "GCM_INTERACTIVE": "never",
            "GIT_SSH_COMMAND": "ssh -oBatchMode=yes",
        }
        env.pop("SSH_ASKPASS", None)
        options = (
            "core.hooksPath=/dev/null",
            "core.fsmonitor=false",
            "protocol.allow=never",
            f"protocol.{self.protocol}.allow=always",
            "credential.helper=",
            "http.followRedirects=initial",
            *(helpers() if self.access == "helper" else ()),
            *(("protocol.ssh.allow=always",) if self.access == "ssh" else ()),
        )
        command = ["git", *(a for o in options for a in ("-c", o)), *args]
        try:
            child = subprocess.Popen(
                command,
                cwd=self.tree,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            raise FinThesisError("Install Git to import from a link.") from exc
        with child:
            deadline = time.monotonic() + 1800
            measured = time.monotonic()
            while True:
                try:
                    out, err = child.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    over = False
                    if limit and time.monotonic() - measured > 2:
                        measured = time.monotonic()
                        over = _size(self.tree) > MAX_BYTES
                    if self.cancel.is_set() or over or time.monotonic() > deadline:
                        with suppress(ProcessLookupError):
                            os.killpg(child.pid, signal.SIGKILL)
                        child.communicate()
                        check(self.cancel)
                        raise FinThesisError(
                            "The repository is larger than 2 GiB."
                            if over
                            else "Git took too long. Try again."
                        ) from None
        if child.returncode:
            reason = err.decode("utf-8", "replace").strip().splitlines()
            raise FinThesisError(_explain(reason[-1] if reason else ""))
        return out

    def text(self, *args: str) -> str:
        return self.run(*args).decode("utf-8", "replace").strip()


PRIVATE = (
    "Repository not found, or this computer has no access to it. For a private repository, "
    "sign Git in first (for example with `gh auth login`, or add an SSH key to the site), "
    "then try again. FinThesis never asks for the password or key."
)


def _explain(reason: str) -> str:
    low = reason.lower()
    if "not found" in low or "authentication" in low or "terminal prompts disabled" in low:
        return PRIVATE
    if "could not resolve" in low or "unable to access" in low:
        return "Cannot reach the site. Check the network and try again."
    if "couldn't find remote ref" in low:
        return "That branch, tag or commit does not exist."
    return "Git could not get the project: " + reason[-200:]


def _remote_refs(git: Git, url: str) -> tuple[str, dict[str, str]]:
    """The default branch, and every branch and tag by short name."""
    head, refs = "", dict[str, str]()
    for line in git.text("ls-remote", "--symref", url).splitlines():
        value, _, name = line.partition("\t")
        if value.startswith("ref: refs/heads/") and name == "HEAD":
            head = value.removeprefix("ref: refs/heads/")
        elif not name.endswith("^{}"):
            for prefix in ("refs/heads/", "refs/tags/"):
                if name.startswith(prefix):
                    refs.setdefault(name.removeprefix(prefix), name)
    return head, refs


def _target(git: Git, url: str, link: Link) -> tuple[str, str, str]:
    """(what to fetch, the name to show, the folder or file the link points at)."""
    head, refs = _remote_refs(git, url)
    if not link.view:
        if not head:
            raise FinThesisError("The repository is empty.")
        return refs[head], head, ""
    # Branch names may contain slashes, so the longest match wins.
    for count in range(len(link.rest), 0, -1):
        name = "/".join(link.rest[:count])
        if name in refs:
            return refs[name], name, "/".join(link.rest[count:])
    if _SHA.fullmatch(link.rest[0]):
        return link.rest[0], link.rest[0][:12], "/".join(link.rest[1:])
    if re.fullmatch(r"[0-9a-f]{7,39}", link.rest[0]):
        raise FinThesisError("Use the full 40-character commit ID.")
    raise FinThesisError("That branch or tag does not exist.")


def _inside(path: str, target: str) -> bool:
    """Whether a symbolic link at `path` stays in the project."""
    if target.startswith("/") or "\0" in target:
        return False
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    return joined != ".." and not joined.startswith("../") and joined.split("/")[0] != ".git"


def _pattern(path: str) -> str:
    return "!/" + re.sub(r"([*?\[\]\\!#])", r"\\\1", path)


def _inspect(git: Git, commit: str) -> tuple[list[Large], list[str]]:
    """Look at a fetched commit before any of its files are written."""
    missing = {
        line[1:]
        for line in git.text("rev-list", "--objects", "--missing=print", commit).splitlines()
        if line.startswith("?")
    }
    large: list[Large] = []
    notes: list[str] = []
    links: list[tuple[str, str]] = []
    entries = [e for e in git.run("ls-tree", "-r", "-z", commit).split(b"\0") if e]
    if len(entries) > MAX_FILES:
        raise FinThesisError(f"The repository has more than {MAX_FILES:,} files.")
    for entry in entries:
        meta, _, raw = entry.partition(b"\t")
        mode, kind, oid = meta.decode().split()
        path = raw.decode("utf-8", "surrogateescape")
        if kind == "commit":
            notes.append(f"Submodule {path} was not downloaded.")
        elif oid in missing:
            large.append(Large(path, None, oid, False))
        elif mode == "120000":
            links.append((path, oid))
    if any(
        not _inside(path, git.run("cat-file", "blob", oid).decode("utf-8", "replace"))
        for path, oid in links
    ):
        git.run("config", "core.symlinks", "false")
        notes.append(
            "A symbolic link points outside the project. Links are kept as small text files."
        )
    return large, notes


def clone(
    link: Link,
    tree: Path,
    progress: Progress,
    cancel: threading.Event,
    *,
    remote: str = "",
    limit: int = LARGE_FILE,
) -> Checkout:
    """Fetch only the newest version of one branch, tag or commit."""
    url = remote or link.url + ".git"
    tree.mkdir()
    git = Git(tree, cancel, "file" if url.startswith("file:") else "https")
    progress("Finding the repository")
    git.run("init", "--quiet")
    git.run("remote", "add", "origin", url)
    try:
        wanted, ref, focus = _target(git, url, link)
    except FinThesisError as exc:
        if remote or str(exc) != PRIVATE:
            raise
        progress("Trying this computer's Git access")
        for access, address in (
            ("helper", url),
            ("ssh", link.ssh),
        ):
            git = Git(tree, cancel, "https", access)
            git.run("remote", "set-url", "origin", address)
            try:
                wanted, ref, focus = _target(git, address, link)
                url = address
                break
            except FinThesisError:
                check(cancel)
        else:
            raise
    progress("Downloading the newest version")
    local = wanted.replace("refs/heads/", "refs/remotes/origin/")
    git.run(
        "fetch",
        "--quiet",
        "--depth=1",
        "--no-tags",
        f"--filter=blob:limit={limit}",
        "origin",
        wanted if _SHA.fullmatch(wanted) else f"+{wanted}:{local}",
        limit=True,
    )
    commit = git.text("rev-parse", "--verify", "FETCH_HEAD^{commit}")
    large, notes = _inspect(git, commit)
    progress("Writing the files")
    if large:
        git.run("sparse-checkout", "set", "--no-cone", "/*", *(_pattern(f.path) for f in large))
    if wanted.startswith("refs/heads/"):
        git.run("checkout", "--quiet", "-B", ref, local, limit=True)
    else:
        git.run("checkout", "--quiet", "--detach", commit, limit=True)
    for path, oid, size in _pointers(tree):
        large.append(Large(path, size, oid, True))
    if _size(tree) > MAX_BYTES:
        raise FinThesisError("The repository is larger than 2 GiB.")
    if large and not remote and not git.access and link.host == "github.com":
        progress("Measuring the large files")
        large = [f if f.lfs or i >= 40 else _measured(link, commit, f) for i, f in enumerate(large)]
    if focus and not (tree / focus).exists() and focus not in {f.path for f in large}:
        raise FinThesisError(f"{focus} is not in the repository.")
    return Checkout(ref, commit, focus, tuple(large), tuple(notes), wanted, git.access)


def _pointers(tree: Path) -> list[tuple[str, str, int]]:
    """Git LFS keeps a large file as a short text that names its size."""
    found: list[tuple[str, str, int]] = []
    for base, folders, names in os.walk(tree):
        folders[:] = [f for f in folders if f != ".git"]
        for name in names:
            path = Path(base, name)
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1024:
                continue
            text = path.read_bytes()
            oid = re.search(rb"^oid sha256:([0-9a-f]{64})$", text, re.M)
            size = re.search(rb"^size (\d{1,15})$", text, re.M)
            if text.startswith(_LFS) and oid and size:
                found.append(
                    (path.relative_to(tree).as_posix(), oid[1].decode(), int(size[1].decode()))
                )
    return found


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        _allowed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _allowed(url: str) -> str:
    """Only the known sites, so a link or redirect never reaches this computer."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in _HOSTS):
        raise FinThesisError("The download left the site and was stopped.")
    return url


def _open(url: str, **options: Any) -> Any:
    request = urllib.request.Request(_allowed(url), **options)
    return urllib.request.build_opener(_Redirects).open(request, timeout=30)


def _measured(link: Link, commit: str, item: Large) -> Large:
    url = f"https://raw.githubusercontent.com/{link.owner}/{link.repo}/{commit}/{quote(item.path)}"
    try:
        with _open(url, method="HEAD", headers={"Accept-Encoding": "identity"}) as response:
            length = response.headers.get("Content-Length", "")
    except (OSError, ValueError, FinThesisError):
        return item
    return Large(item.path, int(length), item.oid, False) if length.isdecimal() else item


def _existing(tree: Path, cancel: threading.Event, access: str) -> Git:
    git = Git(tree, cancel, "https", access)
    if git.text("remote", "get-url", "origin").startswith("file:"):
        git.protocol = "file"
    return git


def check_updates(
    tree: Path, wanted: str, commit: str, cancel: threading.Event, access: str = ""
) -> Updates:
    """What is newer on the site, and what the reader changed. Nothing is written to the files."""
    git = _existing(tree, cancel, access)
    if _SHA.fullmatch(wanted):
        return Updates(commit)
    found = git.text("ls-remote", "origin", wanted, wanted + "^{}").splitlines()
    if not found:
        raise FinThesisError("The branch or tag no longer exists there.")
    latest = found[-1].split("\t")[0]
    local = [
        line[3:]
        for line in git.run("status", "--porcelain", "-z", "--no-renames")
        .decode("utf-8", "replace")
        .split("\0")
        if line
    ]
    if git.text("rev-parse", "HEAD") != commit:
        local.append("commits you made")
    if latest != git.text("rev-parse", "--verify", commit + "^{commit}"):
        git.run(
            "fetch",
            "--quiet",
            "--depth=1",
            "--no-tags",
            f"--filter=blob:limit={LARGE_FILE}",
            "origin",
            wanted,
            limit=True,
        )
        latest = git.text("rev-parse", "--verify", "FETCH_HEAD^{commit}")
    if latest == commit:
        return Updates(commit, local=tuple(local[:200]))
    words = {"A": "added", "D": "removed"}
    parts = git.run("diff-tree", "-r", "-z", "--no-renames", "--name-status", commit, latest).split(
        b"\0"
    )
    files = tuple(
        Change(words.get(status.decode(), "changed"), path.decode("utf-8", "replace"))
        for status, path in zip(parts[::2], parts[1::2], strict=False)
        if status
    )
    return Updates(latest, files[:500], tuple(local[:200]))


def update(
    tree: Path,
    wanted: str,
    commit: str,
    latest: str,
    cancel: threading.Event,
    progress: Progress,
    access: str = "",
) -> tuple[tuple[Large, ...], tuple[str, ...]]:
    """Move to the newer version, only when the reader changed nothing."""
    progress("Checking for your changes")
    found = check_updates(tree, wanted, commit, cancel, access)
    if found.commit != latest:
        raise FinThesisError("The project changed again. Check for updates once more.")
    if found.local:
        raise FinThesisError("You changed files here. Import a new copy instead; yours stays.")
    git = _existing(tree, cancel, access)
    large, notes = _inspect(git, latest)
    progress("Writing the new files")
    if large:
        git.run("sparse-checkout", "set", "--no-cone", "/*", *(_pattern(f.path) for f in large))
    # Refuses rather than overwrite a file the reader added.
    git.run("reset", "--quiet", "--keep", latest, limit=True)
    for path, oid, size in _pointers(tree):
        large.append(Large(path, size, oid, True))
    return tuple(large), tuple(notes)


def download_large(
    url: str,
    tree: Path,
    item: Large,
    cancel: threading.Event,
    progress: Progress,
    access: str = "",
) -> None:
    """Fetch one left-out file into its place."""
    git = _existing(tree, cancel, access)
    destination = tree / item.path
    if not destination.parent.resolve().is_relative_to(tree.resolve()):
        raise FinThesisError("That file is outside the project.")
    if (item.size or 0) > MAX_BYTES:
        raise FinThesisError("Files over 2 GiB are not downloaded by FinThesis.")
    progress("Downloading " + item.path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".finthesis-part")
    try:
        if item.lfs:
            _lfs(url, item, partial, cancel)
            os.replace(partial, destination)
            # The real file replaces its pointer; Git must not call that an edit.
            git.run("update-index", "--skip-worktree", "--", item.path)
        else:
            partial.write_bytes(git.run("cat-file", "blob", item.oid, limit=True))
            os.replace(partial, destination)
    except OSError as exc:
        raise FinThesisError("The file could not be downloaded. Try again.") from exc
    finally:
        partial.unlink(missing_ok=True)


def _lfs(url: str, item: Large, partial: Path, cancel: threading.Event) -> None:
    body = json.dumps(
        {
            "operation": "download",
            "transfers": ["basic"],
            "objects": [{"oid": item.oid, "size": item.size}],
        }
    ).encode()
    kind = "application/vnd.git-lfs+json"
    with _open(
        url.removesuffix(".git") + ".git/info/lfs/objects/batch",
        data=body,
        headers={"Accept": kind, "Content-Type": kind},
    ) as response:
        answer = cast(dict[str, Any], json.loads(response.read(1024**2)))
    try:
        action = answer["objects"][0]["actions"]["download"]
        href, headers = str(action["href"]), dict(action.get("header", {}))
    except (KeyError, IndexError, TypeError) as exc:
        raise FinThesisError("The site does not offer this file for download.") from exc
    digest, total = hashlib.sha256(), 0
    with _open(href, headers=headers) as response, partial.open("wb") as out:
        while chunk := response.read(1024**2):
            check(cancel)
            total += len(chunk)
            if total > MAX_BYTES:
                raise FinThesisError("Files over 2 GiB are not downloaded by FinThesis.")
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != item.oid:
        raise FinThesisError("The downloaded file does not match. Try again.")


def get_history(tree: Path, cancel: threading.Event, progress: Progress, access: str = "") -> None:
    git = _existing(tree, cancel, access)
    if git.text("rev-parse", "--is-shallow-repository") != "true":
        return
    progress("Downloading the older history")
    git.run("fetch", "--quiet", "--unshallow", "origin", limit=True)


def unzip(archive: Path, tree: Path, progress: Progress, cancel: threading.Event) -> None:
    progress("Unpacking the ZIP")
    tree.mkdir()
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            if len(members) > MAX_FILES:
                raise FinThesisError(f"The ZIP has more than {MAX_FILES:,} files.")
            if sum(m.file_size for m in members) > MAX_BYTES:
                raise FinThesisError("The ZIP would be larger than 2 GiB when opened.")
            total = 0
            for member in members:
                check(cancel)
                path = PurePosixPath(member.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in member.filename
                    or "\0" in member.filename
                ):
                    raise FinThesisError("The ZIP has a path that leaves its folder.")
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise FinThesisError("The ZIP contains a symbolic link.")
                destination = tree.joinpath(*path.parts)
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, destination.open("xb") as out:
                    while chunk := source.read(1024**2):
                        check(cancel)
                        total += len(chunk)
                        if total > MAX_BYTES:
                            raise FinThesisError("The ZIP would be larger than 2 GiB when opened.")
                        out.write(chunk)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError) as exc:
        raise FinThesisError("The ZIP is broken, encrypted or has clashing names.") from exc


def copy_folder(
    source: Path, tree: Path, progress: Progress, cancel: threading.Event
) -> tuple[str, ...]:
    """Copy a folder's files. The original is only read."""
    progress("Copying the folder")
    count, total = 0, 0
    notes: set[str] = set()

    def walk(folder: Path, target: Path) -> None:
        nonlocal count, total
        target.mkdir()
        with os.scandir(folder) as entries:
            for entry in entries:
                check(cancel)
                destination = target / entry.name
                if entry.is_symlink():
                    value = os.readlink(entry.path)
                    if _inside(Path(entry.path).relative_to(source).as_posix(), value):
                        os.symlink(value, destination)
                    else:
                        notes.add("Symbolic links that leave the folder were not copied.")
                elif entry.is_dir():
                    if entry.name in SKIPPED_FOLDERS:
                        notes.add("Environment and cache folders were not copied.")
                    else:
                        walk(Path(entry.path), destination)
                elif entry.is_file():
                    count += 1
                    total += entry.stat().st_size
                    if count > MAX_FILES or total > MAX_BYTES:
                        raise FinThesisError(
                            "The folder is too large to copy. Use it where it is instead."
                        )
                    shutil.copy2(entry.path, destination)

    try:
        walk(source, tree)
    except OSError as exc:
        raise FinThesisError("The folder could not be read completely.") from exc
    return tuple(sorted(notes))
