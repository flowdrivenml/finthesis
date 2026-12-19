## WS-08 — Workshop CLI, component scaffolding and public Python API

**Priority:** High  
**Status:** Proposed architecture  
**Depends on:** WS-01, WS-04, WS-06, WS-07.  
**Related:** WS-02, WS-03, WS-05.

### 1. Objective

Establish a unified development interface for discovering, inspecting, creating, configuring and eventually evaluating Workshop components.

Support three consumers:

- Forge CLI.
- Public Python API, including interactive Jupyter environments.
- Future Forge TUI.

All consumers must use the same underlying application services, domain models, validation rules and filesystem operations.

The initial implementation focuses on component discovery, inspection, scaffolding and configuration management. Verification, benchmarking, registration, optimization and composition interfaces must integrate incrementally as their respective subsystems are reviewed.

Preserve Rust as the implementation language for performance-sensitive components and Python as the development and orchestration interface.

### 2. Architectural principles

- One independently selectable implementation per Rust crate, following WS-06.
- Support first-party and externally developed implementations.
- Discover components through explicit development metadata.
- Preserve implementation identity independently of filesystem location.
- Maintain typed, programmatically accessible domain objects.
- Separate read-only inspection from explicit mutations.
- Separate component configuration from optimization search spaces.
- Support offline component development.
- Avoid mandatory compilation, database connectivity or network access during ordinary discovery and inspection.
- Keep CLI and TUI presentation logic outside domain services.
- Avoid duplicated implementations of existing Workshop functionality.
- Preserve independent Cargo-based component development.
- Avoid introducing development infrastructure into production Live dependencies.
- Support implementations with zero or more explicitly declared variants.
- Preserve one Cargo crate per implementation.
- Allow variants to share implementation infrastructure, configuration, documentation and development facilities.
- Keep variant selection optional for implementations without declared variants.

### 3. Component identification

Use the following logical hierarchy:

    <category>/<family>/<implementation>

Examples:

    connectivity/websocket/tokio-tungstenite
    connectivity/websocket/compio-tungstenite
    connectivity/http/tokio-hyper
    market-state/order-book/btree
    market-state/order-book/dense
    market-state/order-book/sorted-vec

The logical identifier provides a human-readable reference for discovery, CLI operations and Python APIs.

Distinguish:

- Category.
- Family.
- Contract and contract revision.
- Implementation identifier.
- Cargo package identity.
- Implementation version.
- Source revision.
- Configuration profile.
- Resolved binding identity.
- Verification and benchmark evidence identity.

A logical identifier alone is insufficient to establish reproducibility or evidence compatibility.

Resolve ambiguous identifiers explicitly. Never silently select one implementation when multiple sources expose conflicting identities.

Finalize persistent identity and Registry mapping during the Registry review.

#### 3.1 Variant identity

Distinguish implementation identity from variant identity.

An implementation may declare zero or more selectable variants:

    <category>/<family>/<implementation>

Optional variant selection:

    <category>/<family>/<implementation> --variant <variant>

Variant identifiers are unique within their parent implementation. Variant identity is independent of the implementation's Cargo package identity — variants do not introduce additional Cargo crates.

### 4. CLI architecture

Expose component development operations under the existing `mf workshop` namespace.

Preserve existing Workshop inspection commands and established Forge CLI conventions.

#### 4.1 Proposed command inventory

| Command | Responsibility | Stage |
|---|---|---|
| `mf workshop new` | Scaffold an implementation | Initial |
| `mf workshop list` | Discover local implementations | Initial |
| `mf workshop show` | Inspect an implementation | Initial |
| `mf workshop categories` | List available categories | Initial |
| `mf workshop families` | List available families | Initial |
| `mf workshop contracts` | Inspect supported contracts | Initial |
| `mf workshop templates` | Discover scaffold templates | Initial |
| `mf workshop validate` | Validate component structure and static metadata | Initial |
| `mf workshop profile list` | List configuration profiles | Initial |
| `mf workshop profile new` | Create a configuration profile | Initial |
| `mf workshop profile show` | Inspect configuration | Initial |
| `mf workshop profile validate` | Validate configuration | Initial |
| `mf workshop profile diff` | Compare configurations | Initial |
| `mf workshop variant new` | Scaffold a variant within an existing implementation | Initial |
| `mf workshop variant list` | Discover available variants | Initial |
| `mf workshop variant show` | Inspect variant metadata | Initial |
| `mf workshop variant validate` | Validate variant structure and declarations | Initial |
| `mf workshop test` | Execute component tests | Verification review |
| `mf workshop verify` | Execute applicable Conformance suites | Conformance review |
| `mf workshop bench` | Execute benchmark workloads | Benchmarking review |
| `mf workshop compare` | Compare compatible measurements | Benchmarking review |
| `mf workshop register` | Register implementation and provenance | Registry review |
| `mf workshop family new` | Introduce a new component family | Deferred |

Command names are proposed. Reconcile them with existing CLI conventions and avoid introducing redundant operations.

Support `--variant` on applicable inspection, configuration, verification and benchmarking commands.

#### 4.2 Interactive creation

Running the following command should initiate guided creation when connected to an interactive terminal:

    mf workshop new

The workflow should collect:

1. Category.
2. Family.
3. Supported SDK contract and revision.
4. Implementation identifier.
5. Human-readable display name.
6. Description.
7. Destination.
8. Scaffold template.
9. Optional development facilities.
10. Optional initial variants (including selection of a default variant).
11. Preview and creation confirmation.

Illustrative interaction:

    Create Workshop component

    Category            › Connectivity
    Family              › WebSocket
    Contract            › websocket.transport@1
    Implementation      › compio-tungstenite
    Display name        › Compio + Tungstenite
    Description         › WebSocket transport using Compio
    Destination         › Workshop
    Template            › Standard

    Development facilities

    [x] Default configuration
    [x] Shared Conformance tests
    [x] Implementation tests
    [x] Shared benchmarks
    [ ] Internal benchmarks
    [x] Minimal example
    [ ] Extended documentation

    Variants

    [ ] Declare initial variants

    Destination

    workshop/components/connectivity/websocket/compio-tungstenite/

    Create component? [Y/n]

Available choices must depend on discovered families, supported contracts and compatible templates.

Avoid hardcoding the complete component catalogue into the CLI.

Provide a separate guided workflow for adding variants to existing implementations.

#### 4.3 Explicit creation

Support deterministic, non-interactive creation for experienced users, scripts and coding agents.

    mf workshop new connectivity/websocket/compio-tungstenite

Extended example:

    mf workshop new connectivity/websocket/compio-tungstenite \
        --name "Compio + Tungstenite" \
        --description "WebSocket transport using Compio" \
        --template standard \
        --benchmarks \
        --examples \
        --preview

External component example:

    mf workshop new connectivity/websocket/compio-tungstenite \
        --path ~/projects/my-components/compio-tungstenite

Creating an implementation with initial variants:

    mf workshop new market-state/order-book/dense \
        --variant linear \
        --variant bitmap \
        --default-variant linear

Adding a variant to an existing implementation:

    mf workshop variant new market-state/order-book/dense bitmap

Inspecting a variant:

    mf workshop show market-state/order-book/dense --variant bitmap

#### 4.4 Creation options

| Option | Responsibility |
|---|---|
| `--name` | Human-readable implementation name |
| `--description` | Implementation description |
| `--path` | Explicit implementation destination |
| `--template` | Scaffold template selection |
| `--contract` | Explicit contract and revision selection |
| `--benchmarks` | Include benchmark facilities |
| `--examples` | Include usage examples |
| `--preview` | Resolve and display proposed changes without writing |
| `--variant` | Declare initial variants during creation or select a variant during inspection |
| `--default-variant` | Specify the default variant during implementation creation |

Allow repeated `--variant` arguments during implementation creation.

Respect existing global Forge options, including project-root selection and structured JSON output.

Explicit invocations with complete arguments must operate without interactive prompts.

Missing required arguments in non-interactive environments must produce actionable errors.

#### 4.5 Discovery and inspection

Illustrative commands:

    mf workshop categories
    mf workshop families --category connectivity
    mf workshop list --family connectivity/websocket
    mf workshop show connectivity/websocket/tokio-tungstenite
    mf workshop contracts --family connectivity/websocket
    mf workshop templates --family connectivity/websocket
    mf workshop validate connectivity/websocket/tokio-tungstenite

Inspection should expose applicable:

- Logical identity.
- Display name.
- Description.
- Implementation location.
- Cargo package and version.
- Supported contracts and revisions.
- Configuration schema.
- Default configuration.
- Available profiles.
- Declared variants and their metadata.
- Declared capabilities.
- Compatibility requirements.
- Available development facilities.
- Documentation and example locations.
- Discovery and validation issues.

Explicitly distinguish declared capability claims from independently verified guarantees.

### 5. Scaffold templates

Provide reusable scaffold templates with family-specific and contract-specific support.

| Template | Generated facilities |
|---|---|
| `minimal` | Cargo manifest, component manifest, README, SDK skeleton and required configuration |
| `standard` | Minimal plus applicable Conformance adapters, shared benchmark adapters and minimal example |
| `extended` | Standard plus implementation tests, integration tests, internal benchmarks and extended documentation |
| User-defined | Compatible user-supplied templates |

Use `standard` by default.

Template selection controls development facilities. It must preserve mandatory contract requirements regardless of the selected template.

Support variant-compatible templates and incremental variant creation.

For implementations declaring variants, generate applicable:

- `variants/<id>/variant.toml`.
- Variant-specific documentation.
- Variant-specific configuration profiles.
- Rust specialization skeleton.
- Conformance and benchmark adapters.
- Parent component manifest references.

Reuse existing implementation infrastructure wherever applicable. Preview modifications to existing files and reject conflicting identities.

#### 5.1 Template composition

Prefer reusable template layers where practical:

- Common Rust crate infrastructure.
- Workshop component metadata.
- Category-specific development facilities.
- Family-specific facilities.
- SDK contract implementation skeleton.
- Implementation-specific optional facilities.
- Variant-specific specialization skeletons where applicable.

Avoid maintaining complete independent copies of nearly identical templates.

Allow family-specific customization without modifying the generic scaffolding service.

#### 5.2 Template discovery

Support:

- Built-in templates distributed with MarketForge.
- Family-specific templates.
- User-supplied templates.

Each template should declare compatible contracts and revisions, required inputs and generated facilities.

Resolve template conflicts explicitly.

User-defined templates must remain distinguishable from built-in templates.

Ordinary discovery and preview must avoid executing arbitrary template-provided code.

#### 5.3 Generated implementation

Generate applicable:

- Cargo package manifest.
- SDK dependency declarations.
- Development-only dependencies.
- Public Rust interface.
- Required trait implementations.
- Associated types and method signatures.
- Typed configuration and validation skeleton.
- Default TOML profile.
- Component manifest.
- Development declaration exporter.
- Shared Conformance adapters.
- Shared benchmark adapters.
- Implementation-specific test skeletons.
- Minimal standalone example.
- Documentation populated with known contract information.
- Explicit implementation TODOs.

Use the component structure established by WS-07.

Generated code must:

- Follow repository formatting and coding conventions.
- Compile immediately against the selected supported contract.
- Clearly identify unfinished implementation work.
- Fail explicitly when unfinished functionality is invoked.
- Avoid fabricated behavior or placeholder successful results.
- Avoid automatic registration or verification claims.

Where a shared suite requires a completed implementation, generate an entry point that clearly reports the incomplete state.

A newly scaffolded implementation must never produce successful Conformance evidence solely because the scaffold exists.

#### 5.4 First implementation target

Use the WebSocket family as the initial reference for scaffolding.

The user intends to implement the Compio + Tungstenite transport independently after scaffolding is available.

Generate the development infrastructure necessary to implement the selected WebSocket contract.

Reserve implementation of the actual Compio transport for WS-03 and the user's subsequent development work.

### 6. Public Python API

Provide a stable, typed public interface under the proposed namespace:

    forge.workshop

The Python API should support both ordinary Python applications and interactive Jupyter notebooks.

The API should be usable independently of the CLI and future TUI.

The following examples define intended usage. Final signatures should follow existing Forge Python API conventions.

#### 6.1 Workshop entry point

    from forge.workshop import Workshop

    ws = Workshop()

Support explicit project-root selection:

    from pathlib import Path

    ws = Workshop(
        root=Path("~/projects/marketforge").expanduser(),
    )

Use existing Forge project-root resolution and path management.

Avoid requiring global initialization or module-level mutable state.

Support multiple independently selected workspaces within the same Python process.

#### 6.2 Category and family discovery

    categories = ws.categories()

    families = ws.families(
        category="connectivity",
    )

    implementations = ws.implementations(
        family="connectivity/websocket",
    )

Support discovery filters where applicable:

- Category.
- Family.
- Contract.
- Contract revision.
- Implementation identifier.
- Variant identifier.
- Source location.
- Declared capability.
- Compatibility requirements.

Return typed, iterable results.

Provide lightweight summaries suitable for interactive inspection.

Example:

    display(ws.categories())
    display(ws.families(category="connectivity"))
    display(ws.implementations(family="connectivity/websocket"))

Discovery must remain usable when the persistent Registry is unavailable.

#### 6.3 Family inspection

    family = ws.family("connectivity/websocket")

    display(family)
    display(family.contracts())
    display(family.templates())
    display(family.conformance())
    display(family.benchmarks())

The family object should expose:

- Identity and classification.
- Human-readable name.
- Description.
- Documentation.
- Supported contracts and revisions.
- Available implementations.
- Applicable scaffold templates.
- Shared Conformance definitions.
- Shared benchmark workload definitions.
- Relevant compatibility requirements.

Inspection methods expose definitions and available facilities.

Executing tests or benchmarks requires a separate explicit operation.

#### 6.4 Implementation scaffolding

Support family-oriented creation:

    family = ws.family("connectivity/websocket")

    plan = family.scaffold(
        implementation="compio-tungstenite",
        name="Compio + Tungstenite",
        description="WebSocket transport using Compio",
        template="standard",
    )

Support direct creation planning where useful:

    plan = ws.scaffold(
        category="connectivity",
        family="websocket",
        implementation="compio-tungstenite",
        template="standard",
    )

Support initial variant declarations:

    plan = family.scaffold(
        implementation="dense",
        variants=["linear", "bitmap"],
        default_variant="linear",
    )

Both entry points must resolve through the same underlying scaffolding service.

Scaffolding returns a read-only creation plan by default.

    display(plan)
    display(plan.files)
    display(plan.dependencies)
    display(plan.conflicts)

The plan should expose:

- Requested implementation identity.
- Resolved destination.
- Selected contract and revision.
- Selected template and template identity.
- Resolved scaffold options.
- Proposed variant declarations and default variant.
- Proposed file creations.
- Proposed manifest or module changes.
- Required dependencies.
- Detected conflicts.
- Validation issues.
- Creation eligibility.

Permit inspection of proposed file contents before creation.

    print(plan.preview("Cargo.toml"))
    print(plan.preview("src/lib.rs"))

Explicit creation:

    component = plan.create()

Return a typed component object referencing the created implementation.

#### 6.5 External component development

Support explicit implementation destinations outside the MarketForge checkout.

    from pathlib import Path

    plan = family.scaffold(
        implementation="compio-tungstenite",
        destination=Path.home() / "projects" / "compio-tungstenite",
        template="standard",
    )

    component = plan.create()

External implementations should:

- Remain independently owned by the user.
- Be usable through explicit local references.
- Resolve compatible SDK and development dependencies.
- Avoid requiring source relocation into MarketForge.
- Avoid modifications to MarketForge core solely for scaffolding.
- Remain distinguishable from first-party implementations.

Define persistent external discovery and Registry integration during their respective reviews.

#### 6.6 Component inspection

    component = ws.component(
        "connectivity/websocket/tokio-tungstenite"
    )

    display(component)
    display(component.metadata)
    display(component.parameters())
    display(component.profiles())
    display(component.capabilities())

Provide access to applicable:

- Component metadata.
- Logical identity.
- Package manifest.
- Source location.
- Documentation.
- Contract declarations.
- Configuration schema.
- Configuration profiles.
- Declared variants and their metadata.
- Declared capabilities.
- Development facilities.
- Available examples.
- Validation issues.
- Explicit references to existing evidence where available.

Allow direct inspection of documentation:

    display(component.readme())

Support access to implementation-specific documentation and examples through discoverable references.

Static inspection must avoid importing, compiling or executing component implementations.

#### 6.6.1 Variant discovery and inspection

Support variant discovery and inspection:

    component = ws.component("market-state/order-book/dense")

    display(component.variants())

    variant = component.variant("bitmap")

    display(variant.metadata)
    display(variant.parameters())
    display(variant.profiles())
    display(variant.capabilities())

Support incremental variant creation:

    plan = component.scaffold_variant(
        variant="bitmap",
        name="Bitmap-indexed Dense Book",
        template="standard",
    )

    display(plan)
    variant = plan.create()

Variant scaffolding resolves through the same underlying scaffolding service as implementation creation and must preview modifications to existing files before mutation.

#### 6.7 Parameter inspection

Expose structured configuration metadata established by WS-04 and WS-07.

    parameters = component.parameters()

    display(parameters)
    display(parameters["max_read_ahead"])

Illustrative representation:

| Parameter | Type | Default | Unit | Resolution |
|---|---|---|---|---|
| `nodelay` | Boolean | true | — | Initialization |
| `connect_timeout` | Duration | 10 | seconds | Initialization |
| `max_frame_bytes` | Integer | 4194304 | bytes | Initialization |
| `max_read_ahead` | Integer | 4 | messages | Initialization |

Support programmatic access to:

- Type.
- Description.
- Default value.
- Unit.
- Valid range.
- Enumerated alternatives.
- Dependencies.
- Cross-parameter constraints.
- Platform applicability.
- Runtime applicability.
- Resolution stage.
- Recompilation requirements.
- Availability and unsupported-setting reasons.

Preserve distinctions between declared metadata, validated configuration and observed effective runtime values.

Do not infer optimization eligibility from numerical type or configuration availability.

### 7. Configuration profile management

#### 7.1 Profile ownership

Distinguish:

- Implementation-provided default profiles.
- Variant-provided default profiles.
- User-defined workspace profiles.
- Instance-specific configuration.
- Temporary experimental configurations.
- Optimization trial configurations.

Implementation defaults belong to the component crate.

Variant defaults belong to the variant definition within the component crate.

User profiles belong to the workspace configuration area.

Avoid modifying distributed component defaults when creating user configurations.

#### 7.2 Profile inspection

    profiles = component.profiles()

    display(profiles)

    default = component.profile("default")

    display(default)
    display(default.parameters())

Support inspection without materializing a new profile.

#### 7.3 Immutable configuration transformations

Allow interactive experimentation without modifying the original configuration.

    candidate = default.with_overrides(
        nodelay=True,
        max_read_ahead=16,
    )

    display(candidate)
    display(candidate.diff(default))

The original profile remains available and unchanged.

Transformations should:

- Preserve parameter types.
- Reject unknown parameters.
- Preserve source profile identity.
- Retain explicit overrides.
- Validate cross-parameter relationships.
- Distinguish unresolved environmental requirements.
- Avoid implicit persistence.

Support programmatic transformations suitable for later optimization integration.

#### 7.4 Configuration validation

    result = candidate.validate()

    display(result)

Validation should report:

- Invalid parameter names.
- Type mismatches.
- Range violations.
- Unsupported parameters.
- Incompatible combinations.
- Missing required configuration.
- Platform or runtime incompatibility.
- Structural changes requiring recompilation.
- Requirements that remain unverifiable in the current environment.

Distinguish static schema validation from authoritative Rust constructor validation.

Where executable validation requires compiling or running component code, require an explicit operation and communicate its effects.

Avoid claiming full implementation compatibility based exclusively on static metadata.

#### 7.5 Explicit profile persistence

    candidate.save("high-throughput")

Persist user-defined profiles within the selected workspace.

Reject naming collisions by default.

Preserve sufficient information to reproduce the resolved configuration, including implementation and schema identity.

Allow profile inspection and comparison through the CLI:

    mf workshop profile list connectivity/websocket/tokio-tungstenite

    mf workshop profile show \
        connectivity/websocket/tokio-tungstenite default

    mf workshop profile new \
        connectivity/websocket/tokio-tungstenite high-throughput \
        --from default

    mf workshop profile diff \
        connectivity/websocket/tokio-tungstenite \
        default high-throughput

Future optimization studies should consume pinned configuration inputs and produce independently identifiable trial configurations.

#### 7.6 Resolution semantics

Establish deterministic configuration resolution:

    Implementation defaults
        → Variant defaults
        → Workspace profile
        → Instance overrides
        → Optimization trial overrides
        → Validated resolved configuration

Preserve the origin of each resolved value.

Distinguish:

- Requested configuration.
- Resolved configuration.
- Applied configuration.
- Observable effective configuration.

Changing a variant requires configuration and compatibility revalidation.

Support variant-specific parameters, defaults, constraints and applicability.

Ordinary operational parameter changes should avoid recompilation wherever supported.

Structural specialization remains under Builder ownership.

### 8. Python domain models

Provide typed public representations corresponding to the following responsibilities.

Names are illustrative.

| Model | Responsibility |
|---|---|
| `Workshop` | Workspace-scoped entry point |
| `Category` | Functional classification |
| `Family` | Component family and development facilities |
| `Contract` | Contract identity, revision and guarantees |
| `Component` | Discovered implementation |
| `ComponentMetadata` | Development metadata |
| `Variant` | Selectable specialization within an implementation |
| `VariantMetadata` | Variant-specific declarations and discovery information |
| `Parameter` | Configuration parameter definition |
| `Profile` | Immutable configuration profile |
| `ProfileDiff` | Structured configuration differences |
| `ScaffoldTemplate` | Template metadata and compatibility |
| `ScaffoldPlan` | Proposed creation operation |
| `ValidationResult` | Structured validation outcome |
| `DiscoveryIssue` | Invalid, ambiguous or unavailable component information |

Introduce models only where concrete behavior requires them.

Reuse existing domain types where compatible.

Avoid exposing internal database rows, CLI argument namespaces or TUI presentation objects as public API contracts.

### 9. Jupyter integration

Provide notebook-friendly representations using standard Python display protocols where appropriate.

Support:

- Readable scalar representations.
- Tabular collection summaries.
- Markdown documentation display.
- Structured configuration inspection.
- Configuration differences.
- Scaffold previews.
- Validation diagnostics.
- Variant inspection summaries.
- Programmatic iteration and filtering.
- Explicit structured export.

Example:

    from forge.workshop import Workshop

    ws = Workshop()

    family = ws.family("connectivity/websocket")

    display(family)
    display(family.implementations())

    component = ws.component(
        "connectivity/websocket/tokio-tungstenite"
    )

    display(component.readme())
    display(component.parameters())

    baseline = component.profile("default")

    candidate = baseline.with_overrides(
        max_read_ahead=8,
    )

    display(candidate.diff(baseline))
    display(candidate.validate())

Avoid mandatory Jupyter, Pandas, Polars or visualization dependencies for ordinary Workshop operations.

Integrate optional notebook representations through existing research dependency groups where applicable.

Long-running operations introduced later must support notebook environments with existing event loops.

Avoid nested `asyncio.run()` calls inside public notebook-facing operations.

### 10. Future verification and benchmarking interface

Reserve the following conceptual API for subsequent subsystem reviews.

    component.validate()

    await component.test()

    await component.verify()

    result = await component.benchmark(
        workload="burst",
        profile=candidate,
    )

    display(result.summary())

Support explicit variant selection throughout applicable future evaluation operations:

    result = await component.benchmark(
        workload="burst",
        profile=candidate,
        variant="bitmap",
    )

Family-level comparison:

    comparison = family.compare(
        implementations=[
            "tokio-tungstenite",
            "compio-tungstenite",
        ],
        workload="burst",
    )

    display(comparison.summary())

Support comparisons between variants belonging to the same implementation.

Preserve resolved variant identity in verification and measurement evidence.

Future verification and benchmarking APIs should support:

- Explicit workload selection.
- Explicit implementation, variant and configuration selection.
- Shared Conformance suites.
- Implementation-specific tests.
- Shared comparative benchmark workloads.
- Structured progress reporting.
- Cancellation and resource cleanup.
- Persistent result references.
- Historical evidence inspection.
- Programmatic access to measurements.
- Compatibility-aware comparisons.
- Optional notebook visualization.

Keep execution separate from historical result retrieval.

A comparison of existing evidence must avoid implicitly launching new benchmarks.

Define measurement protocols, evidence requirements and statistical comparison semantics during the Benchmarking review.

### 11. Proposed Python organization

    forge/
    ├── workshop/
    │   ├── __init__.py
    │   ├── catalogue.py
    │   ├── components.py
    │   ├── families.py
    │   ├── scaffolding.py
    │   ├── profiles.py
    │   └── models.py
    └── cli/
        └── commands/
            └── workshop.py

Treat this structure as indicative.

Inspect existing `forge/orchestration/`, `workshop/registry/`, `workshop/builder/` and related services before introducing additional modules.

The public API may act as a facade over existing services.

Keep responsibility boundaries explicit:

| Layer | Responsibility |
|---|---|
| Rust SDK | Authoritative behavioral contracts |
| Component crate | Implementation, typed configuration and constructor validation |
| Workshop development infrastructure | Declarations, reusable verification and benchmarking |
| Forge application services | Discovery, planning, validation coordination and filesystem operations |
| Public Python API | Typed programmatic access |
| CLI | Argument handling, interactive workflows and terminal presentation |
| Future TUI | Interactive navigation and visualization |

Prevent circular dependencies between component execution and development tooling.

### 12. Discovery and lifecycle semantics

Support local development before persistent registration.

Distinguish independently:

| State | Meaning |
|---|---|
| Discovered | Component metadata is locally available |
| Scaffolded | Initial development structure exists |
| Structurally valid | Required development artifacts are present and consistent |
| Registered | Implementation and provenance are persisted in the Registry |
| Conformant | Applicable behavioral requirements have verified evidence |
| Benchmarked | Measurement evidence exists |
| Composition-verified | A specific composition satisfies applicable verification requirements |

These dimensions are independently tracked.

Avoid reducing them to a single sequential lifecycle or universal readiness flag.

Discovery must continue when individual components are malformed or unavailable.

Return valid components alongside actionable discovery issues.

### 13. Filesystem integrity and reproducibility

Scaffolding must:

- Resolve and validate destinations before mutation.
- Reject invalid identifiers and conflicting identities.
- Preserve existing files.
- Detect manifest and workspace conflicts.
- Validate dependency and template compatibility.
- Preview all proposed changes.
- Detect relevant filesystem changes between preview and creation.
- Avoid leaving partially generated implementations after failure.
- Preserve unrelated workspace modifications.
- Record the template identity and relevant creation inputs.
- Avoid implicit Git commits, publication or registration.

Repeated creation attempts for an existing implementation must fail predictably without overwriting user work.

Prefer deterministic generation for equivalent inputs.

Incremental variant creation must preserve existing implementation files and reject conflicting variant identities.

### 14. Error handling

Expose structured errors suitable for CLI, Python and future TUI consumers.

Cover at minimum:

- Unknown category.
- Unknown family.
- Unknown contract or revision.
- Incompatible template.
- Invalid implementation identifier.
- Invalid variant identifier.
- Conflicting variant identity.
- Invalid default variant selection.
- Ambiguous implementation identity.
- Invalid destination.
- Existing implementation.
- Filesystem conflict.
- Missing development dependencies.
- Invalid component manifest.
- Invalid configuration.
- Unsupported configuration.
- Stale creation plan.

Include sufficient context for users to identify and correct the problem.

Keep terminal-specific formatting outside public exception and domain models.

### 15. New family creation — deferred architectural decision

The proposed command:

    mf workshop family new analytics/rolling-volatility

requires a separate architectural decision.

Introducing an implementation of an existing contract and introducing a fundamentally new component family have different requirements.

Resolve the following before implementing family creation.

#### 15.1 Contract ownership

- Who defines the behavioral contract?
- Can users introduce contracts without modifying the central SDK?
- Can contracts reside in external Rust crates?
- How are contract identities and revisions established?
- Can one implementation satisfy several contracts?
- Can a family expose multiple compatible contracts?

#### 15.2 Contract definition

Determine the minimum required declarations for:

- Inputs and outputs.
- Associated types.
- Numerical and financial semantics.
- State ownership.
- Initialization.
- Warmup.
- Reset and invalidation.
- Failure propagation.
- Resource constraints.
- Concurrency and execution requirements.
- Optional capabilities.
- Compatibility with upstream and downstream consumers.

Requirements must be applicable to the selected family.

Avoid imposing transport-specific lifecycle abstractions on stateless mathematical components or unrelated computational families.

#### 15.3 Verification ownership

Determine:

- Mandatory family-level Conformance requirements.
- Contract-specific verification adapters.
- Optional capability verification.
- User-defined correctness cases.
- Reference implementations and mathematical oracles.
- Shared test fixture ownership.
- Evidence identity and compatibility across contract revisions.

#### 15.4 Benchmarking ownership

Determine:

- Shared workload definitions.
- Required and optional metrics.
- Measurement boundaries.
- Comparable implementation requirements.
- Reference configurations.
- Resource budgets.
- Evidence compatibility.

#### 15.5 Builder integration

Determine how externally defined families declare:

- Constructor and dependency requirements.
- Input and output compatibility.
- Static Rust generation requirements.
- Permitted composition relationships.
- Configuration specialization.
- Lifecycle ownership.
- Verification prerequisites.

Avoid assuming that every independently declared family is automatically compatible with existing Builder compositions.

#### 15.6 Decision

Defer creation of new families and contracts until these boundaries are established.

Initial scaffolding targets existing supported contracts.

Do not introduce a mandatory central SDK modification workflow for every user-defined family before the architectural review is complete.

### 16. Acceptance criteria

- [ ] Discover existing supported categories, families and implementations through CLI and Python.
- [ ] Inspect component metadata and documentation without compilation, network access or Registry connectivity.
- [ ] Discover compatible scaffold templates.
- [ ] Generate identical scaffold plans through CLI and Python for equivalent inputs.
- [ ] Preview generated files and dependencies without filesystem mutation.
- [ ] Scaffold a new implementation under the standard Workshop hierarchy.
- [ ] Scaffold an independently owned external implementation.
- [ ] Generate a buildable crate for a supported SDK contract.
- [ ] Preserve explicit incomplete implementation status.
- [ ] Generate applicable Conformance and benchmark adapters.
- [ ] Inspect typed configuration parameters and defaults.
- [ ] Create immutable candidate configurations.
- [ ] Validate configuration and expose actionable diagnostics.
- [ ] Compare and persist user configuration profiles.
- [ ] Preserve distributed defaults and unrelated user files.
- [ ] Reject naming conflicts, incompatible templates and stale creation plans.
- [ ] Support interactive Jupyter discovery and scaffolding.
- [ ] Preserve existing Workshop inspection commands.
- [ ] Preserve production dependency isolation.
- [ ] Demonstrate the initial workflow using the WebSocket family.
- [ ] Scaffold implementations with and without variants.
- [ ] Add variants to existing crates without creating additional Cargo packages.
- [ ] Discover and inspect variants through CLI and Python.
- [ ] Resolve implementation and variant configuration inheritance.
- [ ] Reject conflicting variant identities and invalid default selections.
- [ ] Preserve existing implementation files during incremental variant creation.
- [ ] Support variant-specific development facilities.
- [ ] Preserve the simple authoring workflow for implementations without variants.

### 17. Incremental implementation boundaries

Implement the agreed development interfaces incrementally.

Do not independently:

- Implement the Compio transport.
- Introduce new component families or SDK contracts.
- Perform repository-wide component migrations.
- Redesign Registry persistence.
- Modify downstream Live compositions.
- Generalize Builder generation.
- Implement optimization campaigns.
- Extend the TUI.
- Introduce speculative infrastructure for deferred functionality.
- Implement combinatorial specialization resolution, automatic variant selection or downstream Builder integration for variants.

When existing contracts or downstream architecture prevent completion of a specific acceptance criterion, document the exact limitation and required follow-up.

Preserve the distinction between implemented functionality, proposed interfaces and deferred architectural decisions.

Defer combinatorial specialization resolution, automatic variant selection and downstream Builder integration to the Builder review.

Scaffolding and discovery must support explicit variant declarations independently of automatic selection machinery.
