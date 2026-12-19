# Task Planning

## 1. Purpose

Transform user requirements into concise, independently understandable,
and executable development assignments.

Minimize manual task administration. The agent determines appropriate
decomposition, dependencies, verification requirements, and implementation
boundaries.

Planning does not authorize implementation.

## 2. Planning Inputs

Use the available:

- User requirements and approved architectural decisions.
- Explicitly assigned and automatically discovered relevant architectural references.
- Skills selected under `AGENTS.md` §4 and explicit reference limits.
- Existing source code, interfaces, configurations, and tests.
- Relevant implementation constraints and known limitations.

Resolve applicable architectural context according to `architecture.md`.

Keep architectural discovery and skill selection within the assignment.

Do not invent missing architectural decisions.

Ordinary implementation details may be delegated to the implementing agent.

## 3. Task Organization

Store assignments under:

~~~text
.agents/tasks/<number>-<description>/
~~~

Inspect existing task directory names to select an appropriate identifier.
Do not read unrelated task specifications.

For a small or cohesive assignment:

~~~text
00-repository-structure/
└── README.md
~~~

For an assignment benefiting from decomposition:

~~~text
01-workshop-foundation/
├── README.md
├── 01-sdk.md
├── 02-metadata.md
├── 03-scaffolding.md
└── 04-registry.md
~~~

Use separate task files only when they improve clarity, ownership,
dependency management, or parallel execution.

Task numbering identifies assignments; dependencies determine execution
order.

Do not create empty result reports, review files, or implementation
attachments during planning.

## 4. Decomposition

Prefer coherent implementation units that include their relevant tests.

Separate tasks when:

- Responsibilities are sufficiently independent.
- Implementation boundaries are clear.
- Independent verification is practical.
- Parallel execution provides meaningful benefits.
- Dependencies require distinct implementation stages.

Keep tightly coupled changes together.

Do not decompose work mechanically by file, programming language,
or implementation layer.

Identify shared interfaces, manifests, schemas, and other integration
points before proposing concurrent modifications.

The execution agent determines the actual delegation and scheduling
arrangement.

## 5. Dependencies

Distinguish:

- Existing functionality required before execution.
- Dependencies between tasks within the assignment.
- External resources or environments.
- Unresolved architectural decisions.

Declare only actual dependencies.

Do not introduce artificial sequencing between independent tasks.

Missing dependencies must be identified rather than silently added
to the implementation scope.

## 5.1 Parallel Capability Selection

For ROADMAP-driven planning, inspect the current implementation state,
completed assignments, outstanding prerequisites and eligible capabilities
across applicable stages.

When `scope=parallel`, construct a dependency graph of candidate
capabilities before selecting the proposed batch.

Prefer multiple independently executable capabilities when:

- Mandatory prerequisites are satisfied or included in the batch.
- Architectural contracts are sufficiently established.
- Modification ownership can be isolated.
- Acceptance criteria can be verified independently.
- Combined integration remains practical.
- No additional external authorization is required.

Consider independent capabilities across ROADMAP stages.
Stage ordering alone does not establish a dependency.

Prioritize:

1. Capabilities that unblock significant downstream work.
2. Independent capabilities that can execute concurrently.
3. Completion of existing partially implemented capabilities.
4. Related work sharing expensive verification or integration costs.

Avoid repeatedly subdividing one capability when independent,
higher-value ROADMAP work is available.

Do not manufacture tasks to occupy available workers.
Avoid speculative implementation, premature abstraction and
unnecessary expansion of architectural scope.

Delegate independent architectural investigation when beneficial.
Assign each investigator a bounded subsystem and return concise
findings to the planning coordinator.

The coordinator owns final task selection, dependency resolution,
shared architectural decisions and batch documentation.

Planning remains lightweight by default. Inspect source, contracts,
existing tests and verification evidence without compiling, executing
tests, benchmarking or provisioning environments unless explicitly
requested.

Persist durable implementation constraints, established architectural
decisions and relevant edge cases in applicable design documents.
Distinguish requirements from recommendations and unresolved proposals.

## 5.2 Execution Graph

For multi-capability batches, record in the batch README:

- Selected ROADMAP capabilities.
- Task dependencies.
- Modification ownership.
- Shared contracts and integration boundaries.
- Initially executable tasks.
- Tasks unlocked by completed dependencies.
- Verification responsibilities.
- Combined acceptance criteria.
- Deferred capabilities and material blockers.

Represent dependencies using a directed acyclic graph or an
equivalent dependency table.

Avoid global synchronization barriers between independent tasks.
A task becomes eligible when its actual prerequisites are satisfied.

Keep the proposed batch independently integrable and verifiable.
Do not automatically prepare subsequent batches.

## 6. Task Specification

Use the following structure for individual assignments or a standalone
task README.

~~~markdown
# <Task Title>

## Objective

<Describe the required outcome.>

## Context

<Relevant existing functionality and approved decisions.>

## References

- <Relevant architectural document path and applicable sections>

## Skills

- <Applicable skill or individual reference>

## Dependencies

- <Required task, interface, artifact, or environment>

## Requirements

- <Required functionality>
- <Required architectural or behavioral constraint>

## Out of Scope

- <Excluded or deferred functionality>

## Acceptance Criteria

- [ ] <Objectively verifiable outcome>
- [ ] <Required compatibility or correctness condition>
- [ ] <Relevant verification succeeds>
~~~

Omit optional sections when they provide no useful information.

Record applicable architectural references and selected skills
independently. Use `None` where no references or skills apply.

Include exact modification boundaries when ownership coordination
requires them.

Include specific verification commands, fixtures, or benchmarks only
when the assignment requires them.

Do not duplicate mandatory repository standards.

## 7. Multi-Task Assignment

For decomposed work, use the batch README to establish the common
objective and authorized task inventory.

~~~markdown
# <Batch Title>

## Objective

<Overall implementation outcome.>

## Context

<Shared architectural decisions and implementation constraints.>

## References

- <Relevant shared architectural reference and applicable sections>

## Skills

- <Applicable skill or reference>

## Tasks

| Task | Specification | Dependencies |
|---|---|---|
| 01 | `01-<name>.md` | None |
| 02 | `02-<name>.md` | None |
| 03 | `03-<name>.md` | 01, 02 |

## Shared Constraints

- <Applicable cross-task requirement>

## Out of Scope

- <Excluded functionality>

## Combined Acceptance Criteria

- [ ] <Required integrated outcome>
- [ ] <Required compatibility guarantee>
- [ ] <Combined verification succeeds>
~~~

Only explicitly listed tasks belong to the authorized batch.

Shared references apply to workers only where relevant to their
assigned responsibilities.

Do not require every worker to read every task specification.

## 8. Acceptance Criteria

Define observable completion conditions rather than vague objectives.

Acceptance criteria should establish applicable:

- Required behavior.
- Interface and financial correctness.
- Compatibility.
- Error and recovery behavior.
- Integration correctness.
- Performance requirements.
- Relevant verification.

Numerical performance targets require a defined measurement scope,
workload, and acceptance threshold.

Do not invent performance targets, required test counts, or
architectural guarantees.

The implementing agent selects appropriate verification methods
unless the task prescribes particular checks.

## 9. Planning Review

Before finalizing the assignment, verify that:

- The objective and implementation scope are clear.
- Requirements reflect approved decisions.
- Applicable architectural references and selected skills are identified.
- Dependencies are sufficient and consistent.
- Parallel tasks have compatible modification boundaries.
- Acceptance criteria are independently verifiable.
- Deferred functionality remains outside the scope.
- Unresolved decisions are visible.

Distinguish blocking uncertainties from ordinary implementation
decisions that agents may resolve independently.

## 10. Approval & Handoff

A generated plan is a proposed assignment until the user authorizes
its execution.

Report concisely:

- Created or updated task specifications.
- Proposed task decomposition.
- Dependencies and parallel execution opportunities.
- Significant unresolved decisions.
- Required user authorization.

Do not begin implementation merely because planning is complete.

Do not automatically prepare subsequent batches.

## Core Principle

Specify what must be achieved, which constraints must be preserved,
and how completion can be established.

Delegate routine implementation planning and orchestration to the
agents. Keep architectural decisions and scope authorization under
user control.
