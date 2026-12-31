/** finthesis-adapters for the browser tests: the real one when FINTHESIS_ADAPTERS_TEST
 * says where it is, and otherwise a small stand-in with the same answers. */
import { chmodSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export function adapters(): string {
  const real = process.env.FINTHESIS_ADAPTERS_TEST;
  if (real) return real;
  const folder = mkdtempSync(join(tmpdir(), "finthesis-adapters-"));
  const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");
  const script = resolve("../forge/tests/integration/standard_program.py");
  const path = join(folder, "finthesis-adapters");
  writeFileSync(
    path,
    `#!/bin/sh\nexec '${python}' '${script}' '${folder}' "$@"\n`,
  );
  chmodSync(path, 0o755);
  return path;
}
