# FinThesis Studio client

The [Studio server](../forge/studio/server.py) serves the Vite bundle and the
local API on one loopback port. Run `ft studio` to open an installed workspace.
See the [Studio development guide](../docs/content/development/studio.md) for
the research workflows and application boundaries.

## Check a client change

Use Node.js 24 and a full FinThesis installation. From the repository root,
run the following commands.

```bash
cd studio
npm ci
npm run verify
```

Verification checks formatting, lint, unit tests and TypeScript, then builds
the client in `forge/studio/assets/`. The build replaces this generated
directory. Keep source files under `studio/src/`.

After a backend contract change, regenerate the OpenAPI types from the
repository root and review the diff before updating client adapters.

```bash
forge/.venv/bin/python scripts/studio/contracts.py
forge/.venv/bin/python scripts/studio/contracts.py --check
```

## Exercise the notebook handoff

After building the client, run the browser test from `studio/`.

```bash
npx playwright install chromium
npm run test:browser
```

The test defaults to `../forge/.venv/bin/python`. Set `PYTHON` to the absolute
path of another full FinThesis interpreter if necessary. Both managed editors
and the FinThesis Research kernel must be installed.

The test starts a private Studio server in a temporary home, initializes a
Testing registry and seeds a deterministic test publication. Chromium selects one nanosecond
of trades, creates a project and opens both notebook formats through their
authenticated loopback handoffs. It checks editor reuse, retained filters, selection,
project and preview scroll position. It stops both sessions and removes the
temporary workspace. It does not submit cells for execution. Never retain
sign-in URLs, cookies or authenticated redirect URLs as test artifacts.

Use `node tests/projects.mts` for the create-and-open flow. Repeat with
`FINTHESIS_TEST_EMPTY=1` for a fresh research library. The standalone
`tests/environments.mts`, `tests/notebook-actions.mts` and
`tests/editor-environments.mts` checks use temporary homes and require
their specified Python packages in the local uv cache.

## Verify editor lifecycle changes

Closing an editor tab leaves its server running. In **Notebooks**, use
**Return to marimo** in the matching session or **Return to JupyterLab** to
return to a running editor in the same authenticated browser. Save work
before stopping the session. A Studio shutdown cancels only its own active
workflows and stops its managed editors.

The JupyterLab profile keeps the formatter and language server settings
between launches. On a new server launch, the generated Ruff profile picks
up a project-level `.ruff.toml`, `ruff.toml` or `[tool.ruff]` section in
`pyproject.toml`. A hand-edited profile is preserved. The editor tests in
[Forge](../forge/tests/integration/test_studio_editors.py) check these
preferences, startup failures, session reuse and shutdown isolation.

To repeat the same handoff in Firefox on Linux, run `npx playwright install firefox`
and `BROWSER_FAMILY=firefox npm run test:browser`. The test delays the preview
response to verify that the project and notebook controls stay locked until the
review is ready.

The command menu adapts the [shadcn/ui Command](https://ui.shadcn.com/docs/components/command)
to the local Radix dialog and Studio theme. Its source license is in
[`src/ui/LICENSE.md`](src/ui/LICENSE.md).
