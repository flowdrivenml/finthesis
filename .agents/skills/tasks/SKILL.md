---
name: tasks
description: >
  Plan, execute, review, and revise MarketForge development tasks
  with selective architectural context resolution, local Git integration,
  optional parallel agents, automated verification, and implementation
  attachments.
---

# Tasks

## Scope

Execute the requested task lifecycle operation while following mandatory
repository standards.

Task specifications define authorized work. This skill manages its
preparation, execution, verification, review, and revision.

## Operating Modes

| Mode | Responsibility |
|---|---|
| `plan` | Convert requirements into organized, executable task specifications |
| `execute` | Implement, verify, and integrate authorized tasks locally |
| `review` | Independently evaluate implementations against their requirements |
| `revise` | Apply authorized corrections and repeat affected verification |
| `audit` | Independently audit implementations, correct demonstrated in-scope defects and repeat verification |

Infer the mode from the request unless explicitly specified.

Planning and review do not independently authorize implementation changes.

## Reference Selection

| Reference | Load when |
|---|---|
| `references/architecture.md` | Resolving applicable architectural context in any task mode |
| `references/planning.md` | Preparing or restructuring task specifications |
| `references/execution.md` | Executing or coordinating implementation tasks |
| `references/review.md` | Reviewing completed implementations |
| `references/revision.md` | Applying approved corrections |
| `references/artifacts.md` | Generating or updating implementation attachments |

Load only applicable references.

Select applicable skills under `AGENTS.md` §4 before dispatching work.
Resolve applicable architectural context according to
`references/architecture.md` in every task mode unless the user
explicitly restricts architectural discovery. Selection of task
methodology references alone does not restrict architectural discovery.

Execution and revision automatically include artifact generation unless
the user explicitly disables it.

When references are explicitly selected, respect that selection and
report any resulting limitations.

## Task Organization

Store assignments under:

~~~text
.agents/tasks/<batch>/
~~~

A task directory may contain:

~~~text
README.md
01-<task>.md
02-<task>.md
RESULT.md
CHANGES.diff
REVIEW.md
REVISION.diff
~~~

`README.md` defines the assignment or authorized task inventory.

Individual task files are required only when decomposition improves
implementation or parallel execution.

Results and implementation attachments are generated automatically.

## Invocation Parameters

All parameters are optional.

~~~yaml
mode: execute
references: auto
scope: auto
parallelism: auto
review: auto
artifacts: standard
~~~

| Parameter | Values |
|---|---|
| `mode` | `plan`, `execute`, `review`, `revise`, `audit` |
| `references` | `auto` or explicit reference selection |
| `parallelism` | `auto`, `sequential`, positive worker limit |
| `review` | `auto`, `required`, `none` |
| `artifacts` | `standard`, `extended`, `none` |
| `scope` | `auto`, `single`, `parallel` |

Default behavior:

- Delegate independent work when beneficial.
- Perform independent review for substantial or high-risk changes.
- Generate concise results and cumulative Git diffs.
- Keep implementation and integration local.
- `scope=auto` selects an appropriate batch scope from authorized
  objectives, dependencies and available execution capacity.
- `scope=single` restricts planning to one capability.
- `scope=parallel` maximizes independently executable capabilities
  within one proposed batch.
- Respect explicit scope restrictions regardless of concurrency.
- Treat available concurrency as an upper bound, not a utilization quota.

Parameters are instruction conventions, not executable configuration.

## Execution Principles

- Execute only explicitly authorized work.
- Discover and preserve applicable architectural requirements without
  expanding authorized scope.
- Preserve original task requirements.
- Determine dependencies, ownership, and parallelism automatically.
- Use isolated branches and worktrees for concurrent modifications.
- Coordinate shared interfaces and integration points.
- Verify individual tasks and the combined implementation.
- Record significant decisions, failures, and limitations.
- Create coherent local commits.
- Generate implementation attachments mechanically from Git.

Do not require the user to manually manage routine orchestration.

## Revisions

Apply only explicitly approved review findings, task amendments
or demonstrated in-scope defects authorized through `mode=audit`.

Retain the original task baseline and implementation history.

After revisions, regenerate the current result report and cumulative
implementation diff. Generate an incremental revision diff where applicable.

## Agent Selection

Prefer repository-defined agents according to assignment.

| Assignment | Agent |
|---|---|
| Architecture and planning | `architect` |
| Implementation | `implementer` |
| Independent read-only review | `reviewer` |
| Audit and corrective revision | `auditor` |
| Performance analysis | `performance` |
| Conformance verification | `conformance` |
| Technical research | `researcher` |

Use agent-defined model and reasoning-effort settings.
Preserve coordinator responsibility for scope, delegation,
integration and final verification.

## Audit

Explicit invocation of `mode=audit` authorizes independent
inspection and correction of demonstrated defects within the
specified implementation scope.

Delegate audit work to `auditor`.

Resolve applicable architecture, implementation, review,
revision and verification references.

Establish the original requirements and implementation baseline.
Inspect relevant design notes, actual implementation, dependencies,
tests and verification evidence.

1. Identify demonstrated defects and specification violations.
2. Classify findings by severity and affected requirements.
3. Correct actionable in-scope findings.
4. Add or update regression coverage.
5. Execute affected verification.
6. Re-audit corrections and affected integration boundaries.
7. Repeat until no actionable findings remain or blocked.

Parallelize independent audit scopes where beneficial.
Prevent overlapping modification ownership.
Verify the combined implementation after integration.

Report unresolved architectural conflicts, ambiguous requirements
and out-of-scope findings without independently resolving them.

Preserve original task history and regenerate applicable result
reports and cumulative implementation diffs.

Audit is explicitly invoked. Do not automatically initiate an
audit during ordinary planning, execution, review or revision.

Standalone review remains read-only.
External-access and publication restrictions remain unchanged.

## Authorization

Do not independently:

- Read architectural materials unrelated to the authorized assignment.
- Activate skills outside the selection defined by `AGENTS.md` §4.
- Expand the approved scope.
- Modify task requirements to accommodate implementation.
- Push, publish, or trigger remote workflows.

Keep changes local unless remote publication is explicitly authorized.

## Completion

Report task status, local integration status, verification results,
significant decisions, and available implementation attachments.

Do not claim successful verification or integration without evidence.
