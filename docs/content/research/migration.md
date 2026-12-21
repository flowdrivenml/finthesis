# Move existing research projects

The [installer](../getting-started/installation.md) moves local projects, personal templates and study history into `research/`. A fresh installation creates the shared template directories only. Keep the entire tree private. Git ignores both the new tree and its predecessor.

| Previous location | Current location |
| --- | --- |
| `workspace/research/liquidity/` | `research/liquidity/` |
| `workspace/templates/research/notebooks/` | `research/templates/notebooks/` |
| `workspace/templates/research/projects/` | `research/templates/projects/` |
| `workspace/experiments/<project UUID>/` | `research/.experiments/<project UUID>/` |

A project keeps its original `project.toml`, notebooks, private templates, hidden files and UUID. Shared template references such as `workspace:research/projects/starter@1.0.0` still use their original scope name. The directory `templates` is reserved. Study databases and local snapshots follow the project UUID, so moving a project does not create another registered result.

## Before updating

1. Save your notebooks and stop Studio, managed editors, study sessions and other writers. The installer checks managed locks. It cannot detect every external editor.
2. Back up both `workspace/` and `research/` if present, including hidden files, ignored files and links. Keep the backup outside the checkout. Record current project UUIDs with `ft research list`.
3. Inspect local edits with `git status --ignored --short -uall -- workspace/ research/`. Keep any personal changes to previously tracked inspection notebooks separately. The maintained examples now live under `scripts/inspection/`.

## Upgrade and verify

From the checkout, update the code and run the installer. The move is local and needs no exchange access.

```bash
git pull --ff-only
./install.sh --no-launch
ft research list
ft research show liquidity
```

Replace `liquidity` with your own project. Compare the project UUID, files, study history and snapshots with your inventory. Open the project in [Studio](../workflows/studio.md) and review any absolute paths written into notebook cells. Migration leaves notebook contents and retained evidence unchanged. Project-relative paths still work.

To inspect the move separately, use the updated Forge environment from the repository root. The following preview leaves files in place.

```bash
uv run --project forge --locked python -m forge.lab.projects.migration
```

## Handle a conflict or interruption

Migration checks for existing destinations, duplicate project names or UUIDs, and collisions between shared templates before the first move. It refuses linked migration roots and links that could change their meaning when moved. Resolve the specific conflict using your backup. Never change a UUID just to pass the check.

Each entry moves exclusively on the same filesystem. The installer never merges two project directories. After an interruption, inspect both locations and rerun `./install.sh --no-launch`. Completed moves stay in place. If the installer reports additional files under `workspace/`, inspect those separately. Only empty directories from the previous layout are removed.
