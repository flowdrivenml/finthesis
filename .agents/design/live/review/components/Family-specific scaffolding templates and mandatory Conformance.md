## WS-09 — Family-specific scaffolding templates and mandatory Conformance

**Depends on:** WS-06, WS-07, WS-08.  
**Supersedes:** Conflicting template definitions in WS-08.

### 1. Objective

Provide reusable, family-specific development templates that allow users to create new component implementations and variants with minimal repetitive integration work.

Templates should generate complete, buildable development skeletons containing applicable SDK interfaces, configuration, documentation, mandatory verification adapters and optional development facilities.

The component author should primarily concentrate on implementing the actual algorithm or operational mechanism.

### 2. Template ownership

| Owner | Responsibility |
|---|---|
| Workshop | Common crate structure, metadata conventions and generic scaffolding infrastructure |
| Category | Optional shared development facilities applicable across families |
| Family | Contract-specific implementation skeletons, mandatory verification adapters, examples and benchmark integration |
| Runtime | Optional runtime-specific initialization and development adapters |
| User | Custom templates, additional facilities and implementation-specific conventions |

Family-specific templates are the primary source of implementation scaffolding.

Reuse common Workshop templates where practical to avoid duplicating generic infrastructure.

### 3. Repository structure

Illustrative organization:

    workshop/
    ├── templates/
    │   ├── component/
    │   │   ├── base/
    │   │   ├── standard/
    │   │   └── extended/
    │   └── variant/
    └── components/
        └── connectivity/
            └── websocket/
                ├── README.md
                ├── common/
                ├── conformance/
                ├── benchmarking/
                ├── templates/
                │   ├── base/
                │   ├── standard/
                │   ├── extended/
                │   ├── runtimes/
                │   │   ├── tokio/
                │   │   └── compio/
                │   └── variant/
                ├── tokio-tungstenite/
                └── compio-tungstenite/

Create only applicable template directories.

Families without asynchronous runtime requirements do not require runtime-specific templates.

### 4. Scaffold levels

Support three standard development templates.

| Facility | Minimal | Standard | Extended |
|---|:---:|:---:|:---:|
| Cargo manifest | ✓ | ✓ | ✓ |
| Component manifest | ✓ | ✓ | ✓ |
| SDK implementation skeleton | ✓ | ✓ | ✓ |
| Required associated types and signatures | ✓ | ✓ | ✓ |
| Typed configuration where applicable | ✓ | ✓ | ✓ |
| Default configuration profile where applicable | ✓ | ✓ | ✓ |
| Declaration exporter | ✓ | ✓ | ✓ |
| README | ✓ | ✓ | ✓ |
| Mandatory Conformance adapters | ✓ | ✓ | ✓ |
| Applicable capability verification adapters | ✓ | ✓ | ✓ |
| Shared benchmark adapters | | ✓ | ✓ |
| Minimal usage example | | ✓ | ✓ |
| Implementation-specific test skeletons | | | ✓ |
| Integration test skeletons | | | ✓ |
| Internal benchmark skeletons | | | ✓ |
| Extended documentation | | | ✓ |

Use `standard` by default.

Template level determines optional development facilities. Mandatory contract and family verification requirements apply equally to every level.

### 5. Template composition

Support incremental template composition:

    Minimal  = base
    Standard = base + standard
    Extended = base + standard + extended

Apply applicable common, family-specific, contract-specific and runtime-specific additions.

Keep template level, runtime selection and implementation specialization independently selectable where compatible.

Avoid maintaining complete duplicate templates for every combination.

Resolve template dependencies and file conflicts deterministically before writing.

### 6. Generated source requirements

Family templates should include applicable:

- Correct Cargo dependencies and feature declarations.
- SDK imports.
- Trait implementations and associated types.
- Required method signatures.
- Typed configuration and validation skeletons.
- Error handling infrastructure.
- Default TOML profiles.
- Component and variant metadata.
- Development declaration exporters.
- Mandatory Conformance adapters.
- Applicable capability verification adapters.
- Shared benchmark adapters.
- Minimal standalone examples.
- Documentation populated with known family and contract information.
- Explicit implementation TODOs.

Generated source must compile against the selected supported contract.

Unimplemented functionality must remain explicit and incapable of producing successful verification evidence.

Avoid generated placeholder assertions, fabricated outputs or unconditional successful test results.

### 7. Mandatory family verification

Each supported family must establish its admission requirements through applicable:

- Mandatory behavioral contracts.
- Required Conformance suites.
- Shared verification fixtures.
- Conditional capability tests.
- Acceptance criteria.
- Applicable configuration and variant verification requirements.

Mandatory verification must be available in every scaffold level.

The component author must not be able to remove, weaken or redefine authoritative family acceptance requirements through implementation metadata, template selection or custom test configuration.

Apply identical applicable requirements to first-party and externally developed implementations.

#### 7.1 Verification ownership

| Facility | Owner |
|---|---|
| Behavioral contract | SDK or authoritative contract provider |
| Mandatory verification cases | Family / Conformance |
| Shared fixtures and reference behavior | Family / Conformance |
| Implementation construction adapter | Implementation |
| Runtime-specific test initialization | Implementation or runtime adapter |
| Additional implementation tests | Component author |
| Verification execution and evidence | Conformance infrastructure |

Keep mandatory verification logic centralized and reusable.

Generated component crates should invoke shared verification suites through appropriate adapters.

Avoid copying authoritative test implementations into individual component crates.

Changes to shared verification requirements must remain identifiable through suite versions and evidence provenance.

#### 7.2 Example — WebSocket family

Every WebSocket implementation must satisfy applicable shared verification requirements covering:

- Connection establishment.
- TLS certificate and endpoint validation.
- WebSocket handshake.
- Text and binary message delivery.
- Message ordering.
- Fragmentation.
- Partial reads and writes.
- Protocol control frames.
- Backpressure.
- Resource limits.
- Cancellation semantics.
- Failure propagation.
- Bounded shutdown.
- Resource cleanup.

Tokio and Compio implementations may use different runtime adapters while exercising equivalent behavioral requirements.

#### 7.3 Example — Order Book family

Applicable shared verification requirements should cover:

- Snapshot initialization.
- Incremental mutations.
- Insertions, updates and deletions.
- Bid and ask ordering.
- Numerical and financial correctness.
- Capacity behavior.
- Invalidation and reconstruction.
- Differential equivalence against an independent reference.
- Applicable query and traversal guarantees.

Implementation-specific algorithms remain independently testable.

### 8. Family admission and evidence

Distinguish development availability from verified family membership.

| State | Meaning |
|---|---|
| Scaffolded | Development structure exists |
| Discovered | Implementation metadata is locally available |
| Declared | Implementation claims support for a family and contract |
| Structurally valid | Required development artifacts are present and consistent |
| Registered | Implementation and provenance are persisted |
| Conformant | All applicable mandatory verification requirements have passed for the recorded scope |

An incomplete implementation may be scaffolded, discovered, inspected and developed.

It must not qualify as a verified implementation of the family until all applicable mandatory Conformance requirements pass.

Requirements:

- Missing mandatory verification prevents qualification.
- Failed mandatory verification prevents qualification.
- Skipped or incomplete mandatory verification prevents qualification.
- Claimed optional capabilities require their applicable verification.
- Additional author-provided tests cannot replace mandatory verification.
- Registration alone cannot establish Conformance.
- Benchmark results cannot substitute for correctness evidence.
- Verification evidence must identify the applicable contract revision, implementation revision, variant, configuration and verification suite.
- Evidence reuse requires explicitly established compatibility.

Finalize persistent admission states and downstream eligibility policies during Registry and Builder review.

### 9. Runtime-specific templates

Support runtime-specific development facilities where required.

For example, the WebSocket family may provide:

    templates/runtimes/tokio/
    templates/runtimes/compio/

Runtime-specific templates may supply:

- Cargo dependencies and feature requirements.
- Test runtime initialization.
- Asynchronous execution adapters.
- Shared fixture integration.
- Benchmark runtime initialization.
- Runtime-specific configuration skeletons.
- Minimal execution examples.

Runtime selection remains independent of scaffold level.

Do not introduce a mandatory networking runtime dependency into unrelated component families.

### 10. Variant scaffolding

Support adding variants to existing implementation crates according to WS-07.

Variant templates should generate applicable:

- Variant manifest.
- Variant-specific configuration.
- Documentation.
- Specialization skeleton.
- Mandatory verification integration.
- Variant-specific verification cases.
- Shared benchmark integration.
- Parent component manifest references.

Reuse existing implementation infrastructure.

Every variant must satisfy the mandatory requirements applicable to its declared behavior and capabilities.

A new variant must not automatically inherit successful verification evidence from another variant.

### 11. CLI integration

Illustrative commands:

    ft workshop new connectivity/websocket/my-transport \
        --template minimal

    ft workshop new connectivity/websocket/my-transport \
        --template standard \
        --runtime compio

    ft workshop new connectivity/websocket/my-transport \
        --template extended \
        --runtime tokio \
        --preview

    ft workshop variant new market-state/order-book/dense bitmap \
        --template standard

Interactive creation must distinguish mandatory facilities from optional facilities.

Display mandatory Conformance integration as required and non-removable.

Expose available template levels, runtime choices, compatible contract revisions and optional development facilities through discovery commands.

### 12. Python API integration

Provide equivalent template discovery and composition through the public Python API.

Illustrative usage:

    from forge.workshop import Workshop

    ws = Workshop()

    family = ws.family("connectivity/websocket")

    display(family.templates())
    display(family.conformance())
    display(family.benchmarks())

    plan = family.scaffold(
        implementation="compio-tungstenite",
        template="standard",
        runtime="compio",
    )

    display(plan.files)
    display(plan.dependencies)
    display(plan.conflicts)

    component = plan.create()

CLI and Python consumers must share template resolution, validation and generation services.

### 13. User-defined templates

Allow users to provide custom templates compatible with supported families and contracts.

Custom templates may:

- Change internal source organization.
- Provide alternative implementation skeletons.
- Add dependencies.
- Introduce additional development facilities.
- Add custom tests and benchmarks.
- Extend documentation.

Custom templates must preserve mandatory component structure, applicable contract requirements and authoritative verification integration.

Validate compatibility before generation.

### 14. Template maintenance

Maintain templates alongside their applicable contracts.

Verify that supported templates:

- Generate structurally valid components.
- Compile against supported SDK revisions.
- Resolve declared dependencies.
- Include all mandatory verification adapters.
- Preserve applicable configuration requirements.
- Produce explicit incomplete implementation status.
- Support independent external destinations where applicable.

Detect template drift when SDK signatures or mandatory Conformance requirements change.

Record template identity and relevant generation inputs for reproducibility.

Generated source becomes developer-owned after creation. Subsequent template revisions must not silently overwrite existing implementations.

### 15. Architectural boundaries

Keep component scaffolding templates separate from Builder instance-generation templates.

| Template type | Responsibility |
|---|---|
| Component scaffolding | Generate developer-owned source crates |
| Variant scaffolding | Extend developer-owned implementations |
| Builder generation | Generate reproducible static instance compositions |

Reuse existing Workshop SDK, Conformance and Benchmarking infrastructure.

Keep development-only dependencies outside production execution.

### 16. Acceptance criteria

- [ ] Support minimal, standard and extended templates.
- [ ] Include mandatory Conformance adapters in every template level.
- [ ] Support family-specific implementation skeletons.
- [ ] Support applicable runtime-specific additions.
- [ ] Support independent template and runtime selection.
- [ ] Generate buildable component crates.
- [ ] Prevent incomplete implementations from receiving successful Conformance evidence.
- [ ] Reuse authoritative verification suites without duplicating test logic.
- [ ] Support implementation-specific tests and benchmarks.
- [ ] Support optional variant scaffolding.
- [ ] Preserve mandatory verification requirements in user-defined templates.
- [ ] Provide equivalent CLI and Python scaffolding operations.
- [ ] Detect template incompatibility with supported SDK revisions.
- [ ] Preserve existing developer-owned source during subsequent template evolution.

### 17. Incremental adoption

Establish the template architecture using the WebSocket family as the initial reference.

Provide the scaffolding infrastructure necessary for subsequent independent Compio transport development.

Do not implement the Compio transport itself, migrate unrelated component families, redesign Registry persistence, modify Builder or Live consumers, or extend the TUI as part of this task.

Record downstream integration requirements for subsequent review stages.
