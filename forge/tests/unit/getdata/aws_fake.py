"""A pretend ``aws`` command. It writes down every paid request and sends nothing."""

import hashlib
import json
import os
import sys
from pathlib import Path

root = Path(os.environ["PRETEND_AWS"])
words = sys.argv[1:]


def value(name: str) -> str:
    return words[words.index(name) + 1]


if words[:2] == ["configure", "list-profiles"]:
    print("research")
    sys.exit(0)
assert value("--request-payer") == "requester" and value("--profile") == "research"
assert os.environ["AWS_MAX_ATTEMPTS"] == "1"
with (root / "paid.log").open("a") as log:
    what = value("--prefix") if "list-objects-v2" in words else value("--key")
    log.write(f"{words[words.index('s3api') + 1]} {value('--bucket')} {what}\n")
mode = (root / "mode").read_text() if (root / "mode").exists() else ""
if mode == "denied":
    sys.exit("An error occurred (AccessDenied) when calling the operation")
if mode == "slow-down":
    sys.exit("An error occurred (SlowDown): Please reduce your request rate")
objects = root / "objects" / value("--bucket")
files = {p.relative_to(objects).as_posix(): p for p in sorted(objects.rglob("*")) if p.is_file()}
if "list-objects-v2" in words:
    prefix = value("--prefix")
    found = {k: p for k, p in files.items() if k.startswith(prefix)}
    if "--delimiter" in words:
        folders = sorted({prefix + k[len(prefix) :].split("/")[0] + "/" for k in found})
        print(json.dumps({"CommonPrefixes": [{"Prefix": f} for f in folders]}))
    elif found:
        print(
            json.dumps(
                {
                    "Contents": [
                        {
                            "Key": k,
                            "Size": p.stat().st_size,
                            "ETag": f'"{hashlib.md5(p.read_bytes()).hexdigest()}"',
                        }
                        for k, p in found.items()
                    ]
                }
            )
        )
else:
    body = files[value("--key")].read_bytes()
    out = Path(words[words.index("--key") + 2])
    if mode == "short":
        body = body[:-3]
    if mode == "changed":
        body = body[:-1] + bytes([body[-1] ^ 1])
    out.write_bytes(body)
    print("{}")
