## WS-07 — Standardize component crate structure, variants and development facilities

**Depends on:** WS-01, WS-04, WS-06.  
**Related:** WS-02, WS-03, WS-08.  
**Consolidates:** WS-09.

Every independently selectable implementation should be distributed as a self-describing Rust crate containing its implementation, configuration, documentation and development facilities.

An implementation may expose zero or more independently selectable variants representing algorithmic, structural or execution specializations.

Implementations without explicit variants remain directly selectable.

### 1. Component model

| Entity | Responsibility | Example |
|---|---|---|
| Category | Functional classification | Market State |
| Family | Related component implementations | Order Book |
| Contract | Required interfaces and behavioral guarantees | Order book SDK contract |
| Implementation | Independently packaged Rust implementation | DenseBook |
| Variant | Optional implementation specialization | Bitmap |
| Profile | Named configuration | Low Memory |
| Binding | Fully resolved implementation, specialization and configuration | Configured bitmap-indexed DenseBook |

Contracts, capabilities and compatibility requirements apply across the relevant levels.

Maintain the following distinctions:

- Categories organize related component families.
- Families group implementations addressing the same functional responsibility.
- Contracts establish required interfaces, semantics and behavioral guarantees.
- Implementations provide concrete algorithms or execution mechanisms.
- Variants specialize an existing implementation.
- Profiles parameterize implementations and variants.
- Bindings identify resolved selections for construction and evaluation.

Preserve logical identity independently of physical filesystem location.

### 2. Repository structure

Follow the hierarchy established by WS-06:

    workshop/components/<category>/<family>/<implementation>/

Each independently selectable implementation owns a Rust crate.

Family-level infrastructure may be shared across implementations.

#### 2.1 Implementation without variants

    workshop/components/
    └── connectivity/
        └── websocket/
            ├── README.md
            ├── common/
            ├── conformance/
            ├── benchmarking/
            │   ├── workloads/
            │   ├── scenarios/
            │   └── README.md
            └── tokio-tungstenite/
                ├── Cargo.toml
                ├── component.toml
                ├── README.md
                ├── CHANGELOG.md
                ├── profiles/
                │   └── default.toml
                ├── src/
                │   ├── lib.rs
                │   ├── config.rs
                │   └── error.rs
                ├── tests/
                │   ├── conformance.rs
                │   ├── integration.rs
                │   └── implementation.rs
                ├── benches/
                │   ├── shared.rs
                │   └── internal.rs
                ├── examples/
                │   └── minimal.rs
                └── docs/
                    ├── architecture.md
                    └── performance.md

#### 2.2 Implementation with variants

    workshop/components/
    └── market-state/
        └── order-book/
            ├── README.md
            ├── common/
            ├── conformance/
            ├── benchmarking/
            ├── btree/
            ├── sorted-vec/
            └── dense/
                ├── Cargo.toml
                ├── component.toml
                ├── README.md
                ├── CHANGELOG.md
                ├── profiles/
                │   └── default.toml
                ├── variants/
                │   ├── linear/
                │   │   ├── variant.toml
                │   │   ├── README.md
                │   │   └── profiles/
                │   │       └── default.toml
                │   └── bitmap/
                │       ├── variant.toml
                │       ├── README.md
                │       └── profiles/
                │           └── default.toml
                ├── src/
                │   ├── lib.rs
                │   ├── config.rs
                │   ├── error.rs
                │   ├── linear.rs
                │   └── bitmap.rs
                ├── tests/
                │   ├── conformance.rs
                │   ├── integration.rs
                │   └── implementation.rs
                ├── benches/
                │   ├── shared.rs
                │   └── internal.rs
                ├── examples/
                │   └── minimal.rs
                └── docs/
                    ├── architecture.md
                    └── performance.md

The `variants/` directory is optional.

Each explicitly declared variant requires a `variant.toml`. Variant-specific documentation and configuration profiles are optional.

Variants share the parent implementation's Cargo package and may reuse its source, configuration, tests and benchmarking infrastructure.

Internal Rust source organization remains implementation-specific.

### 3. Component crate requirements

| Artifact | Requirement | Responsibility |
|---|---|---|
| `Cargo.toml` | Mandatory | Package identity, dependencies, compilation features |
| `component.toml` | Mandatory | Discovery, classification and development metadata |
| `README.md` | Mandatory | Human-readable implementation documentation |
| `CHANGELOG.md` | Optional | Implementation evolution |
| `profiles/default.toml` | Configurable implementations | Default configuration |
| `variants/` | Optional | Explicitly selectable implementation specializations |
| `variants/<id>/variant.toml` | Declared variants | Variant identity and specialization metadata |
| `variants/<id>/README.md` | Optional | Variant-specific documentation |
| `variants/<id>/profiles/default.toml` | Where applicable | Variant-specific configuration defaults |
| `src/lib.rs` | Mandatory | Public Rust interface |
| `src/config.rs` | Configurable implementations, or equivalent | Typed configuration and validation |
| `src/error.rs` | Optional | Implementation-specific errors |
| `tests/conformance.rs` | Applicable contracts | Shared contract verification |
| `tests/implementation.rs` | Recommended | Algorithm-specific correctness |
| `tests/integration.rs` | Where applicable | Integration verification |
| `benches/shared.rs` | Where applicable | Shared comparative workloads |
| `benches/internal.rs` | Optional | Implementation-specific measurements |
| `examples/minimal.rs` | Recommended | Minimal standalone usage |
| `docs/` | Optional | Extended technical documentation |

Avoid generating empty directories and unnecessary development artifacts for unsupported or inapplicable facilities.

### 4. Component manifest

Introduce `component.toml` as the standard development discovery entry point.

#### 4.1 Implementation without variants

Illustrative structure:

    schema_version = 1

    [component]
    id = "tokio-tungstenite"
    name = "Tokio + Tungstenite"
    category = "connectivity"
    family = "websocket"
    description = "Asynchronous WebSocket transport using Tokio and Rustls."
    tags = ["async", "websocket", "tls"]

    [contract]
    id = "websocket.transport"
    revision = "1"

    [documentation]
    readme = "README.md"

    [configuration]
    default = "profiles/default.toml"

    [compatibility]
    runtime = ["tokio"]

#### 4.2 Implementation with variants

Illustrative structure:

    schema_version = 1

    [component]
    id = "dense"
    name = "Dense Order Book"
    category = "market-state"
    family = "order-book"
    description = "Bounded, price-indexed order book."
    tags = ["depth", "order-book", "dense"]

    [contract]
    id = "depth.order-book"
    revision = "1"

    [documentation]
    readme = "README.md"

    [configuration]
    default = "profiles/default.toml"

    [variants]
    default = "linear"

    [variants.linear]
    manifest = "variants/linear/variant.toml"

    [variants.bitmap]
    manifest = "variants/bitmap/variant.toml"

Contract identifiers and manifest fields are illustrative. Reconcile them with authoritative SDK declarations and finalize the manifest schema during Registry review.

#### 4.3 Authoritative ownership

| Source | Responsibility |
|---|---|
| Cargo | Package identity, versions, dependencies and compilation features |
| Rust implementation | Executable semantics, typed configuration, validation and constructor capabilities |
| SDK | Contract definitions, interfaces and behavioral guarantees |
| Component manifest | Classification, presentation, variant discovery and development references |
| Variant manifest | Specialization identity, presentation and variant-specific references |
| Registry | Persistent registration, provenance and evidence associations |

Avoid duplicated definitions and validate consistency across sources.

Static metadata and documentation must be inspectable without executing implementation code, compiling the crate or requiring database connectivity.

Discovery must distinguish declared capabilities from independently verified guarantees.

### 5. Variant standard

#### 5.1 Definition

A variant represents a meaningful specialization within an implementation crate.

Create explicit variants when a specialization meaningfully affects:

- Algorithmic behavior.
- Data representation.
- Computational complexity.
- Memory layout.
- Execution compatibility.
- Required dependencies or compilation features.
- Applicable verification requirements.
- Independent performance evaluation.

Ordinary parameter values, configuration profiles and environmental requirements do not automatically constitute variants.

#### 5.2 Classification examples

| Difference | Recommended representation |
|---|---|
| Tokio versus Compio WebSocket transport | Separate implementations |
| BTree versus Dense order book | Separate implementations |
| Dense linear versus bitmap indexing | Variants |
| Sorted vector linear versus binary search | Variants |
| Specialized SIMD execution | Variant where independently selectable |
| Runtime worker count | Configuration |
| Buffer capacity | Configuration |
| Rolling window length | Configuration |
| Required CPU instructions | Compatibility constraint |
| Thread safety | Capability or compatibility constraint |
| Runtime flavor | Runtime configuration unless a distinct implementation is required |

Use independent implementation identities where algorithms, dependencies or lifecycle requirements justify separate Cargo packages.

#### 5.3 Variant manifest

Illustrative `variants/bitmap/variant.toml`:

    schema_version = 1

    [variant]
    id = "bitmap"
    name = "Bitmap-indexed Dense Book"
    description = "Uses a bitmap to locate occupied price levels."

    [documentation]
    readme = "README.md"

    [configuration]
    default = "profiles/default.toml"

Variants may declare or reference applicable:

- Additional configuration parameters.
- Specialized defaults.
- Additional compatibility constraints.
- Specialized constructor requirements.
- Required compilation features.
- Representation requirements.
- Additional capabilities.
- Verification requirements.
- Benchmark workloads.
- Documentation.

Validate variant declarations against the authoritative implementation and SDK contract.

#### 5.4 Variant invariants

- Variant identifiers must be unique within their parent implementation.
- Variants share their parent implementation identity and Cargo package.
- Every explicitly declared variant must have a discoverable manifest.
- Manifest references must resolve consistently.
- An explicitly declared default variant must exist.
- Implementations without variants require no synthetic default variant.
- Variants must preserve applicable mandatory contract guarantees.
- Variant-specific requirements must remain discoverable.
- Unsupported variant selections must fail explicitly.
- Switching variants requires configuration and compatibility revalidation.
- Variant selection must remain distinguishable in resolved bindings and evaluation evidence.

#### 5.5 Parametric specialization

Some implementations may expose multiple independent specialization dimensions, including:

- Numerical representation.
- Indexing algorithm.
- Output representation.
- Computational placement.
- Compile-time specialization.
- Hardware-specific execution.
- Memory layout.

Avoid requiring authors to enumerate the entire Cartesian product of specialization choices as named variants.

Allow named variants to coexist with independent specialization parameters.

The component author declares the available capabilities, specialization dimensions and applicable constraints.

Defer global compatibility resolution, admissible combination discovery and automatic selection to Builder.

### 6. Configuration and introspection

#### 6.1 Configuration ownership

Each configurable implementation owns its typed configuration schema, validation logic and shipped default profile.

Variants may introduce additional parameters, specialize defaults or impose additional constraints.

Preserve distinct ownership of:

- Component configuration.
- Runtime configuration.
- Instance configuration.
- Environmental and deployment configuration.
- Optimization search spaces.

Avoid duplicating shared runtime settings independently across components consuming the same runtime.

#### 6.2 Parameter metadata

Each configurable implementation and variant should expose structured parameter metadata covering:

- Name and description.
- Type and unit.
- Default value.
- Valid range or enumerated values.
- Dependencies and cross-parameter constraints.
- Platform and backend applicability.
- Variant applicability.
- Configuration ownership.
- Resolution stage.
- Recompilation requirements.
- Unsupported-setting reasons where applicable.

Prefer exporting metadata from authoritative Rust configuration definitions through SDK development facilities.

Provide an inspectable static representation for development tooling.

Validate consistency between exported metadata, shipped profiles and actual Rust constructors.

Keep optimization search spaces independent of configuration schemas.

#### 6.3 Configuration resolution

Resolve applicable configuration layers deterministically:

    Implementation defaults
        → Variant defaults
        → Workspace profile
        → Instance overrides
        → Optimization trial overrides
        → Validated resolved configuration

Requirements:

- Preserve parameter types throughout resolution.
- Reject unknown parameters.
- Validate cross-parameter dependencies.
- Reject unsupported combinations.
- Preserve explicit user selections.
- Preserve the origin of resolved values.
- Revalidate configuration when the selected variant changes.
- Avoid modifying shipped profiles during experimentation.
- Distinguish structural specialization from ordinary operational parameters.
- Avoid recompilation for ordinary operational changes wherever supported.

Preserve the distinction between:

- Requested configuration.
- Resolved configuration.
- Applied configuration.
- Observable effective configuration.

Configuration resolution must occur before the relevant component or runtime is constructed.

Avoid per-message configuration resolution in performance-sensitive execution paths.

### 7. Documentation standard

#### 7.1 Implementation documentation

Provide a scaffolded implementation README covering applicable sections:

- Overview.
- Intended use.
- Implementation and algorithm.
- Supported contracts and capabilities.
- Available variants.
- Variant selection criteria.
- Configuration.
- Runtime and platform requirements.
- Compatibility.
- State and resource ownership.
- Failure and recovery behavior.
- Performance characteristics.
- Known limitations.
- Minimal usage example.
- Verification.
- References.

Performance claims must reference reproducible measurement evidence.

Document implementation-specific engineering trade-offs, assumptions and operational requirements.

#### 7.2 Variant documentation

Where applicable, provide variant-specific documentation describing:

- Specialization strategy.
- Differences from the parent implementation's default behavior.
- Applicable workloads.
- Additional configuration.
- Compatibility restrictions.
- Resource requirements.
- Algorithmic complexity.
- Performance trade-offs.
- Verification requirements.
- Known limitations.

Avoid duplicating common implementation documentation.

#### 7.3 Family documentation

Each family should provide a shared README covering:

- Functional purpose.
- Applicable SDK contracts.
- Mandatory behavioral guarantees.
- Optional capabilities.
- Common configuration concepts.
- Available implementations.
- Implementation selection criteria.
- Representation and compatibility considerations.
- Shared verification methodology.
- Comparative benchmarking methodology.
- Relevant limitations and trade-offs.

Documentation must be suitable for future programmatic discovery and rendering by Forge.

### 8. Family-level infrastructure

Each component family should provide shared documentation and reusable development facilities where applicable.

| Artifact | Responsibility |
|---|---|
| `README.md` | Family purpose, contractual guarantees, selection criteria and implementation trade-offs |
| `common/` | Optional shared implementation infrastructure |
| `conformance/` | Reusable family-specific contract and capability cases |
| `benchmarking/` | Shared comparative scenarios, workloads and measurement definitions |

#### 8.1 Shared implementation infrastructure

Family-level `common/` crates may contain reusable:

- Algorithms.
- Data structures.
- Validation routines.
- Mutation semantics.
- Error representations.
- Construction helpers.
- Domain-specific utilities.

Shared infrastructure must remain independently consumable where appropriate.

Support crates have no independently selectable component identity and require no component registration.

External implementations remain free to satisfy the applicable SDK contracts independently.

Avoid moving implementation-specific functionality into the SDK solely to facilitate reuse.

#### 8.2 Shared development infrastructure

Reuse central Workshop Conformance and Benchmarking infrastructure.

Family-local facilities provide domain-specific definitions, workloads, fixtures and adapters without duplicating frameworks.

Preserve independent ownership of contract definitions, implementation code and verification infrastructure.

### 9. Verification standard

Support verification at applicable levels:

| Scope | Responsibility |
|---|---|
| Family | Shared behavioral expectations and reusable scenarios |
| Contract | Mandatory interface and semantic guarantees |
| Capability | Additional guarantees claimed by an implementation |
| Implementation | Algorithm-specific correctness |
| Variant | Specialization-specific behavior |
| Binding | Configuration-dependent correctness |
| Composition | Integration with other selected components |

Scaffolding should generate applicable verification entry points automatically.

Component authors remain free to introduce additional tests, fixtures, reference implementations and verification cases.

Requirements:

- Reuse shared Conformance suites across compatible implementations and variants.
- Permit implementation-specific adapters where construction, runtime or observation mechanisms differ.
- Verify mandatory guarantees independently of implementation-specific tests.
- Verify optional capabilities when claimed.
- Preserve the identity of the evaluated implementation, variant and configuration.
- Scope verification evidence to the exact applicable requirements.
- Prevent automatic qualification of unverified variants or configurations.
- Permit evidence reuse only where equivalence and applicability are explicitly established.
- Distinguish incomplete implementations from failed verification.
- Prevent scaffolding or registration from generating successful Conformance claims.

Examples of reusable family-specific verification:

| Family | Applicable verification |
|---|---|
| WebSocket | Handshake, fragmentation, ordering, control frames, backpressure, cancellation, shutdown |
| HTTP | Request integrity, response limits, connection reuse, deadlines, transmission outcomes |
| Order Book | Snapshot application, mutations, sorting, capacity, recovery, differential equivalence |
| Numerical | Precision, rounding, overflow, representation compatibility |
| Stateful analytics | Causality, warmup, incremental equivalence, partition invariance, state restoration |

### 10. Benchmarking standard

#### 10.1 Benchmark ownership

| Scope | Responsibility |
|---|---|
| Family | Shared comparative workloads and measurement scenarios |
| Implementation | Internal algorithms and implementation-specific bottlenecks |
| Variant | Specialization-specific performance characteristics |
| Binding | Configuration-dependent performance |
| Composition | Interactions between selected components |
| End-to-end | Complete operational pipeline evaluation |

Scaffolding should generate applicable shared benchmark adapters automatically.

Component authors may provide additional internal benchmarks and specialized workloads.

#### 10.2 Comparative benchmarking

Support future comparisons between:

- Different implementations of the same family.
- Different variants of the same implementation.
- Different configurations of the same variant.
- Different implementation revisions.
- Different compiler profiles.
- Different execution environments where comparison methodology permits.

Shared comparative benchmarks must establish applicable equivalence across:

- Behavioral and financial semantics.
- Workload and input identity.
- Configuration and resource constraints.
- Hardware and operating system.
- Compiler version and compilation settings.
- Measurement boundaries.
- Measurement methodology.
- Warmup and sampling protocol.
- Correctness guarantees.

Distinguish matched-configuration comparisons, independently optimized configurations and resource-constrained comparisons.

Avoid assigning universal performance rankings across incompatible workloads or environments.

#### 10.3 Measurement evidence

Preserve applicable:

- Implementation identity and revision.
- Variant identity.
- Resolved specialization choices.
- Effective configuration.
- Workload identity and parameters.
- Input provenance.
- Environment and hardware fingerprint.
- Compiler and dependency identity.
- Measurement methodology.
- Raw measurements or retained artifact references.
- Statistical summaries and distributions.
- Correctness verification status.

Benchmark evidence must remain suitable for subsequent programmatic inspection, statistical analysis, visualization and evidence-backed selection.

Registration, correctness verification and performance measurement remain independent evidence dimensions.

### 11. Scaffolding and discovery

Integrate this standard with WS-08.

Component scaffolding must support:

- Implementations without variants.
- Implementations containing explicitly declared variants.
- Adding variants to existing implementation crates.
- Shared and variant-specific configuration profiles.
- Implementation and variant documentation.
- Applicable Conformance and benchmark adapters.
- Independently developed external component crates.

Illustrative implementation creation:

    mf workshop new market-state/order-book/dense

Illustrative variant creation:

    mf workshop variant new market-state/order-book/dense bitmap

Provide equivalent operations through the public Python API.

Adding a variant extends the existing implementation crate without creating another Cargo package.

Variant discovery must remain optional and transparent for implementations without variants.

Scaffolding must preserve existing source files, configuration, documentation and development artifacts.

Preview required modifications to existing manifests, module declarations and shared development entry points before applying them.

Do not infer successful implementation, registration, compatibility or verification from generated scaffold contents.

### 12. Dependency isolation

- Components must remain independently consumable through Cargo.
- Production execution must exclude development-only Registry, Conformance, Benchmarking and Builder dependencies.
- Use development dependencies or explicitly isolated development features where appropriate.
- Preserve static composition and direct invocation.
- Support independently developed external component crates.
- Isolate optional variant-specific dependencies where practical.
- Account for Cargo feature unification when evaluating dependency isolation.
- Preserve the ability to exclude unused implementations and specializations from generated executables.
- Avoid mandatory dynamic dispatch, runtime discovery, heap allocation or synchronization solely to support component extensibility.
- Keep development metadata processing outside performance-sensitive execution paths.

### 13. Acceptance criteria

- [ ] Define a consistent component crate structure following WS-06.
- [ ] Support a complete implementation without explicitly declared variants.
- [ ] Support multiple variants within one implementation crate.
- [ ] Discover implementation and variant metadata without compilation, code execution or database connectivity.
- [ ] Validate implementation and variant identifiers, manifest references and default selections.
- [ ] Support implementation-level and variant-specific documentation.
- [ ] Support typed configuration, shared defaults and variant-specific overrides.
- [ ] Preserve deterministic configuration resolution and parameter provenance.
- [ ] Expose applicable configuration constraints and resolution stages.
- [ ] Generate applicable shared Conformance and benchmark entry points.
- [ ] Preserve implementation-specific and variant-specific verification extensions.
- [ ] Distinguish implementation, variant, configuration and evidence identities.
- [ ] Preserve independent Cargo consumption and development dependency isolation.
- [ ] Support external component development without requiring relocation into MarketForge.
- [ ] Preserve simple implementation authoring without requiring explicit variant or specialization declarations.
- [ ] Avoid mandatory enumeration of combinatorial specialization spaces.

### 14. Scope and incremental adoption

Establish the component crate standard and incorporate it into scaffolding.

Apply the convention incrementally as individual component families are reviewed.

Preserve the one-implementation-per-crate convention established by WS-06.

Defer the following to their respective review stages:

- New family and contract creation.
- Final Registry schema and persistent identity design.
- Registry migrations and evidence persistence changes.
- Advanced specialization and compatibility resolution.
- Builder generation and automatic implementation selection.
- Downstream Live and Lab integration.
- Optimization search space construction.
- Executing comparative measurement campaigns.
- Final Spectra packaging decisions.
- TUI implementation and visualization.

Do not perform repository-wide migrations, refactor downstream consumers or modify unrelated components as part of this task.

Where existing subsystem contracts prevent adoption of the standard, record the exact limitation, affected interfaces and required follow-up.

Implement downstream changes incrementally through separately scoped tasks.
