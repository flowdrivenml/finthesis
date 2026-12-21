# Repository architecture

## 1. Architectural boundaries

| Area | Responsibility |
| --- | --- |
| `engine` | Rust computation, Parquet output, offline replay and structured progress |
| `forge/application` | Operation dispatch, progress, cancellation and ownership |
| `forge/historical` | Recipe resolution, acquisition, preparation, managed execution and registration |
| `forge/markets`, `forge/catalog` | Provider observations and local catalogue declarations |
| `forge/datasets`, `forge/lab` | Lazy research access, project templates, notebook handoff and study evidence |
| `forge/cli`, `forge/studio`, `studio` | Command adapter, local HTTP adapter and browser client |
| `workspace/research` | User projects and notebooks |

A workflow can stop at an archive, a normalized publication, a merged publication or an indexed conversion. Retain the distinct identities across these boundaries. Resolve every numeric registry reference in its original SQLite database. Keep physical evidence independent of the current UI session.

## 2. Design notes

[Workspace](../workspace/README.md), [research](../lab/README.md) and [optimization](../optimization/README.md) include long-term proposals. Use current code, migrations and integration tests to establish supported behavior. The [research drafts](../../draft/research/) and [feature proposals](../../draft/spectra/) describe hypotheses for future experiments. No external deployment or live execution belongs in FinThesis.
