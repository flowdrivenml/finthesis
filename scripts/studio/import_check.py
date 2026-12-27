"""Time how long real repositories take until they can be read. Uses the network.

    forge/.venv/bin/python scripts/studio/import_check.py [link ...]

Imports into a temporary workspace that is removed afterwards. No test runs this.
"""

import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from forge.lab.projects import imported
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

REPOSITORIES = (
    "https://github.com/marimo-team/examples",
    "https://github.com/pmorissette/ffn",
    "https://github.com/dcajasn/Riskfolio-Lib",
    "https://github.com/stefan-jansen/machine-learning-for-trading",
)


def main() -> None:
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        paths = ProjectPaths(Path(folder), Path(folder) / "data")
        for link in sys.argv[1:] or REPOSITORIES:
            began = time.monotonic()
            try:
                project = imported.create(
                    paths,
                    imported.ImportSource(link=link),
                    lambda step, began=began: print(
                        f"  {time.monotonic() - began:6.1f}s {step}"
                    ),
                    threading.Event(),
                )
                seen = imported.overview(project)
            except FinThesisError as exc:
                failed = True
                print(f"{link}: failed after {time.monotonic() - began:.1f}s: {exc}")
                continue
            size = sum(f.size for f in seen.files) / 1024**2
            print(
                f"{link}: readable in {time.monotonic() - began:.1f}s, "
                f"{seen.total} files, {size:.0f} MiB, {len(seen.record.large)} large files left out"
            )
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
