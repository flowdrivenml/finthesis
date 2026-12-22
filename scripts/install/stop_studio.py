#!/usr/bin/env python3
"""Gracefully stop verified Studio and managed notebook processes.

Used by install.sh before migrations. Works with the checkout's own
lifecycle module, so it also handles upgrades where the previously
installed ``ft`` executable predates ``ft studio stop``.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "forge"))

from forge.studio import lifecycle  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("action", choices=("check", "stop"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "check":
        report = {
            "blocking_locks": lifecycle.blocking_locks(root),
            "studios": [
                lifecycle.status(root, testing) for testing in (False, True)
            ],
        }
        print(json.dumps(report, indent=2))
        return 1 if report["blocking_locks"] else 0
    report = lifecycle.stop(root, False, all_environments=True, force=args.force)
    print(json.dumps(report, indent=2))
    return 0 if report["stopped"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
