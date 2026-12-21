"""Generate Studio's client types from the real API without opening a socket."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from forge.startup.context import build_context
from forge.studio.app import create_app
from forge.studio.session import Session

STUDIO = Path(__file__).resolve().parents[2] / "studio"
BIN = STUDIO / "node_modules/.bin"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "forge").mkdir()
        (root / "forge/pyproject.toml").touch()
        (root / "engine").mkdir()
        app = create_app(
            build_context(project_root=root), Session(root, 0), browser=False
        )
        schema = root / "api.json"
        schema.write_text(json.dumps(app.openapi()))
        output = root / "schema.d.ts"
        subprocess.run([BIN / "openapi-typescript", schema, "-o", output], check=True)
        formatted = subprocess.check_output(
            [BIN / "prettier", "--stdin-filepath", "src/schema.d.ts"],
            input=output.read_bytes(),
            cwd=STUDIO,
        )
        target = STUDIO / "src/schema.d.ts"
        if args.check:
            if target.read_bytes() != formatted:
                raise SystemExit(
                    "Studio contract changed. Run scripts/studio/contracts.py."
                )
        else:
            target.write_bytes(formatted)


if __name__ == "__main__":
    main()
