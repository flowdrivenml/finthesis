"""Stream one archive to disk and check it."""

import hashlib
import re
from collections.abc import Callable
from pathlib import Path

from forge.archives.files import CHUNK_SIZE, ArchiveFileError, disk, sync_file, validate_file
from forge.shared.http.client import HttpClient


def root_key(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()


def download_filename(filename: str) -> str:
    """Canonical downloader destination name (also used to prove partial ownership)."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", filename)[-160:]
    return "archive" if name in {"", ".", ".."} else name


async def transfer(
    http: HttpClient, url: str, partial: Path, *, on_bytes: Callable[[int], None] | None = None
) -> tuple[int, str]:
    """Stream one archive into ``partial``, which must not exist, and check it.

    Returns its size and SHA-256. The caller publishes or removes the file.
    ``on_bytes`` hears each piece's size and may raise to stop.
    """
    digest = hashlib.sha256()
    size = 0
    async with http.stream(url) as response:
        if response.status_code != 200:
            raise ArchiveFileError("Archive transfer requires a full HTTP 200 response.")
        content_type = response.headers.get("content-type", "").lower()
        if "html" in content_type or "application/json" in content_type:
            raise ArchiveFileError("Upstream returned an error document instead of an archive.")
        output = await disk(partial.open, "xb")
        try:
            async for chunk in response.aiter_raw(chunk_size=CHUNK_SIZE):
                await disk(output.write, chunk)
                digest.update(chunk)
                size += len(chunk)
                if on_bytes is not None:
                    on_bytes(len(chunk))
        finally:
            await disk(output.close)
    length = response.headers.get("content-length")
    if length is not None and (not length.isascii() or not length.isdigit() or int(length) != size):
        raise ArchiveFileError("Archive transfer length does not match its response header.")
    await disk(validate_file, partial)
    await disk(sync_file, partial)
    return size, digest.hexdigest()
