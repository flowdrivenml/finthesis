```mermaid
flowchart TD

    R(["Runtime"])

    R ---> T1["Transport ₁"]
    R ---> T2["Transport ₙ"]

    T1 --> E1["Exchange ₁"]
    T2 --> E2["Exchange ₙ"]

    E1 --> S1["Stream ₁"]
    E1 --> S2["Stream ₘ"]
    E2 --> S3["Stream ₁"]
    E2 --> S4["Stream ₖ"]

    S1 --> P1["Ingestion ₁"]
    S2 --> P2["Ingestion ₘ"]
    S3 --> P3["Ingestion ₁"]
    S4 --> P4["Ingestion ₖ"]

    P1 --> M(["Ordering & Merge"])
    P2 --> M
    P3 --> M
    P4 --> M

    M --> C["Conversion"]
    C --> F["Spectra"]
    F --> PP["Preprocessing"]
    PP --> ML["Inference"]
    ML --> ST["Strategy"]
    ST --> PM["Portfolio"]
    PM --> RK["Risk"]
    RK --> OM["Order Management"]
    OM --> EX(["Execution"])

    %% Transport responsibilities
    subgraph TR["Transport"]
        direction TB

        TCP["TCP"]
        TLS["TLS"]
        PRO["Protocol"]
        BUF["Buffering"]

        TCP --> TLS --> PRO --> BUF
    end

    %% Exchange responsibilities
    subgraph EC["Exchange"]
        direction TB

        EP["Endpoints"]
        AUTH["Authentication"]
        SUB["Subscriptions"]
        HB["Heartbeat"]
        CL["Classification"]
    end

    %% Stream families
    subgraph SC["Stream Types"]
        direction TB

        TRA["Trades"]
        DEP["Depth"]
        BBO["BBO"]
        TICK["Tickers"]
        LIQ["Liquidations"]
        PRICE["Reference Prices"]
        FUND["Funding"]
        OI["Open Interest"]
    end

    %% Ingestion responsibilities
    subgraph IG["Ingestion"]
        direction TB

        PA["Parsing"]
        NO["Normalization"]
        IN["Integrity"]
        RE["Recovery"]
        SS["Stream State"]

        PA --> NO --> IN --> SS
        IN -.-> RE
        RE -.-> PA
    end

    %% Stream-specific state
    subgraph BS["Depth State"]
        direction TB

        OB["Order Book"]
        SNAP["Snapshot"]
        DELTA["Delta Updates"]

        SNAP --> OB
        DELTA --> OB
    end

    %% Visual legend
    subgraph LG["Requirements"]
        direction TB

        REQ["Mandatory"]
        OPT["Optional"]
        CON["Conditional"]
    end

    %% Satellite connections
    T1 -.- TR
    E2 -.- EC
    S1 -.- SC
    P4 -.- IG
    SS -.- BS

    %% Runtime
    classDef runtime fill:#443368,stroke:#c4a7ff,stroke-width:5px,color:#f4efff,font-size:40px,font-weight:bold

    %% Connectivity
    classDef transport fill:#193454,stroke:#7aa2f7,stroke-width:3px,color:#c8dcff
    classDef exchange fill:#153949,stroke:#7dcfff,stroke-width:3px,color:#c7f1ff
    classDef stream fill:#163b3e,stroke:#2ac3de,stroke-width:3px,color:#b9f5ff
    classDef ingestion fill:#193d36,stroke:#73daca,stroke-width:3px,color:#c5fff3

    %% Convergence
    classDef convergence fill:#422e65,stroke:#bb9af7,stroke-width:4px,color:#eee4ff,font-size:30px,font-weight:bold

    %% Market data
    classDef market fill:#293e29,stroke:#9ece6a,stroke-width:3px,color:#d9f7bc

    %% Intelligence
    classDef intelligence fill:#443354,stroke:#c099ff,stroke-width:3px,color:#ebdaff

    %% Trading
    classDef strategy fill:#493b24,stroke:#e0af68,stroke-width:3px,color:#ffe3ad
    classDef risk fill:#492b35,stroke:#f7768e,stroke-width:3px,color:#ffd0da
    classDef execution fill:#204b38,stroke:#9ece6a,stroke-width:4px,color:#e2ffc5,font-size:32px,font-weight:bold

    %% Satellite components
    classDef transportDetail fill:#162438,stroke:#547ebf,stroke-width:2px,color:#a9c8ff
    classDef exchangeDetail fill:#142d38,stroke:#539abf,stroke-width:2px,color:#a9e3ff
    classDef streamDetail fill:#123237,stroke:#2ac3de,stroke-width:2px,color:#b9f5ff
    classDef ingestionDetail fill:#162f2b,stroke:#4fa997,stroke-width:2px,color:#a5ecde
    classDef stateDetail fill:#23351f,stroke:#9ece6a,stroke-width:2px,color:#d9f7bc
    classDef recoveryDetail fill:#39232e,stroke:#f7768e,stroke-width:2px,color:#ffd0da

    %% Requirement semantics
    classDef mandatory stroke-width:3px
    classDef optional stroke-dasharray:10 6,stroke-width:3px
    classDef conditional stroke-dasharray:3 5,stroke-width:3px

    %% Legend
    classDef legend fill:#24283b,stroke:#c0caf5,stroke-width:3px,color:#c0caf5

    %% Main pipeline
    class R runtime
    class T1,T2 transport
    class E1,E2 exchange
    class S1,S2,S3,S4 stream
    class P1,P2,P3,P4 ingestion
    class M convergence
    class C market
    class F,PP,ML intelligence
    class ST,PM strategy
    class RK,OM risk
    class EX execution

    %% Satellite assignments
    class TCP,TLS,PRO,BUF transportDetail
    class EP,AUTH,SUB,HB,CL exchangeDetail
    class TRA,DEP,BBO,TICK,LIQ,PRICE,FUND,OI streamDetail
    class PA,NO,IN ingestionDetail
    class RE recoveryDetail
    class SS,OB,SNAP,DELTA stateDetail

    %% Requirement assignments
    class C,F,PP,ML,PM,NO optional
    class TLS,AUTH,SUB,HB,IN,RE,SS,OB,SNAP,DELTA conditional

    %% Legend assignments
    class REQ,OPT,CON legend
    class REQ mandatory
    class OPT optional
    class CON conditional

    %% Satellite backgrounds
    style TR fill:#111c2c,stroke:#547ebf,stroke-width:2px,color:#7aa2f7
    style EC fill:#10232d,stroke:#539abf,stroke-width:2px,color:#7dcfff
    style SC fill:#10282e,stroke:#2ac3de,stroke-width:2px,color:#7dcfff
    style IG fill:#112622,stroke:#4fa997,stroke-width:2px,color:#73daca
    style BS fill:#1b2919,stroke:#9ece6a,stroke-width:2px,color:#9ece6a
    style LG fill:#191d2d,stroke:#565f89,stroke-width:2px,color:#c0caf5

    %% Connections
    linkStyle default stroke:#8996b8,stroke-width:2.5px
```















## WS — Workshop architectural consolidation

**Status:** Consolidated design direction following architectural research.

Establish Workshop as a performance-oriented component development and static composition framework with independently configurable computational, storage, communication and execution mechanisms.

### 1. Fundamental architectural separation

Distinguish five independently meaningful concerns:

| Concern | Responsibility |
|---|---|
| Computational algorithm | What the component computes |
| Storage and memory management | Where and how data is stored |
| Communication | How data crosses execution boundaries |
| Execution placement and scheduling | Where and when computation occurs |
| Configuration and optimization | How compatible implementations and parameters are selected |

Component authors should be able to specialize these concerns where necessary without independently implementing the entire supporting infrastructure.

Preserve compatibility constraints between concerns.

### 2. Execution architecture

Retain two execution profiles:

- `single-thread` — one application worker with direct ownership and sequential computational execution.
- `partitioned` — multiple explicitly assigned workers with exclusive local ownership and controlled communication boundaries.

Support independently selectable runtime implementations and execution mechanisms:

- Tokio.
- Compio.
- Blocking, executor-free processing where compatible.

Treat blocking execution as a runtime choice rather than an additional execution profile.

Preserve:

- Direct component invocation wherever applicable.
- Exclusive state ownership.
- Multiple streams and connections per worker.
- Configurable CPU affinity.
- Static worker placement.
- Optional CPU computational pool dedicated initially to Spectra.
- Explicit communication boundaries.

Exclude speculative execution profiles and arbitrary execution graphs.

### 3. Component development infrastructure

Use FutureSDR as a primary architectural reference.

Investigate and adapt:

- SDK procedural macros for component declarations.
- Automatically generated technical metadata.
- Typed input and output contracts.
- Standardized component lifecycle.
- Independent data-plane and control-plane interfaces.
- Reusable component testing harness.
- Interchangeable storage implementations.
- Worker-local components without universal `Send` and `Sync` requirements.
- Family-specific conformance and benchmarking integration.

Integrate these facilities into CLI and Python scaffolding.

Minimize manually duplicated declarations and development boilerplate.

### 4. Scheduling and execution optimization

Investigate:

- Deterministic worker placement.
- Worker-local scheduling queues.
- Wake-up coalescing.
- Cooperative scheduling.
- Starvation prevention.
- Configurable processing budgets.
- Batch processing.
- Adaptive waiting strategies.
- Explicit scheduling feedback.

Potential configuration parameters:

- `max_events_per_poll`
- `max_processing_ns`
- `max_batches_per_poll`
- `yield_policy`
- `wake_coalescing`
- `idle_strategy`
- `polling_order`
- `worker_affinity`
- `local_queue_capacity`

Distinguish application-level scheduling from runtime-internal scheduling.

Avoid unnecessary scheduling of individual computational components that can execute through direct invocation.

### 5. Memory and computational optimization

| Technique | Objective |
|---|---|
| Double-mapped circular buffers | Contiguous access to wrapped observations |
| Mirrored circular buffers | Alternative contiguous-window implementation |
| In-place computation | Reduce intermediate materialization |
| Caller-provided output storage | Reduce allocations and copying |
| Reusable buffer pools | Recycle expensive allocations |
| Reserve → write → commit/abort | Direct construction into publication storage |
| Static numerical indexing | Eliminate repeated identifier resolution |
| Borrowed slices | Direct access to existing storage |
| Shared intermediate calculations | Eliminate redundant computation |
| SIMD specialization | Accelerate compatible numerical workloads |
| Static memory planning | Reuse storage with compatible lifetimes |

Evaluate applicable techniques independently for live and historical computation.

Preserve ordinary Rust ownership and straightforward implementations as performance baselines.

### 6. Communication infrastructure

Evaluate independently selectable communication implementations.

| Implementation | Intended specialization |
|---|---|
| `rtrb` | Bounded SPSC communication |
| `ringbuf` | Circular storage and bulk transfer |
| `disruptor-rs` | Sequence-controlled event distribution |
| Custom SPSC | Specialized inter-worker communication |
| `iceoryx2` | Shared-memory IPC |
| Aeron | High-performance multi-instance messaging |
| Zenoh | Flexible local and distributed communication |

Prioritize in-process communication.

Defer shared-memory IPC and distributed infrastructure until justified by concrete multi-instance workloads.

Evaluate payload ownership, storage and communication strategies independently, including payload-dependent selection thresholds.

### 7. Component customization

Preserve:

- Independently selectable implementations.
- Optional implementation variants.
- Implementation-specific configuration schemas.
- Explicit capabilities and prerequisites.
- Family-specific conformance requirements.
- Controlled pipeline termination.
- Contiguous pipeline segment replacement.
- Contract-compatible downstream re-entry.
- Optional publication and multiple-consumer capabilities.
- User-defined components within established domains.

Prevent arbitrary pipeline rewiring and unsupported state sharing.

### 8. Builder responsibilities

Builder should consume authoritative component contracts and resolve:

- Implementation and variant compatibility.
- Execution-profile compatibility.
- Runtime selection.
- Worker placement.
- Communication boundaries.
- Storage requirements.
- Computational resource allocation.
- Static identifier resolution.
- Applicable memory specialization.
- Required dependencies and compilation features.

Avoid embedding component-specific computational semantics into Builder.

Adding a compatible implementation to an established family should require no Builder modification.

### 9. Performance methodology

Preserve independent evaluation of:

- Component correctness.
- Contract conformance.
- Isolated component performance.
- Communication performance.
- Worker and scheduler performance.
- Complete instance performance.

Measure throughput, latency distributions, jitter, allocation behaviour, memory consumption, CPU utilization and workload-dependent scalability.

Treat optimization techniques as empirical candidates rather than universal improvements.

Keep configuration availability independent of optimization search-space selection.

### 10. General-purpose framework potential

Preserve architectural separation between reusable infrastructure and financial semantics.

| General-purpose infrastructure | MarketForge-specific responsibilities |
|---|---|
| Component SDK | Financial domain contracts |
| Scaffolding | Financial implementations |
| Component manifests | Exchange definitions |
| Compatibility resolution | Market observations |
| Conformance framework | Financial correctness guarantees |
| Benchmarking infrastructure | Representative financial workloads |
| Execution profiles | Trading-specific execution requirements |
| Communication infrastructure | Financial payload semantics |
| Buffer management | Order books and market state |
| Static composition | Trading application topology |
| Optimization infrastructure | Trading-specific optimization objectives |

Avoid introducing unnecessary financial dependencies into reusable infrastructure.

Preserve the possibility of extracting an independent computational component framework, with MarketForge Live serving as its first domain-specific application.

Do not extract a separate project prematurely.

### 11. Architectural references

| Project | Primary research interest |
|---|---|
| [FutureSDR](https://github.com/FutureSDR/FutureSDR) | Component SDK, buffers, scheduling and testing |
| [Wingfoil](https://github.com/wingfoil-io/wingfoil) | Static computational graph compilation |
| [Disruptor-rs](https://github.com/nicholassm/disruptor-rs) | Sequence-based communication |
| [Aeron](https://github.com/aeron-io/aeron) | Publication contracts and IPC |
| [iceoryx2](https://github.com/eclipse-iceoryx/iceoryx2) | Shared-memory ownership and distribution |
| [Zenoh](https://github.com/eclipse-zenoh/zenoh) | Configurable communication infrastructure |
| [Barter](https://github.com/barter-rs/barter-rs) | Indexed state and observation replication |
| [Copper](https://github.com/copper-project/copper-rs) | Static memory planning |
| [vmcircbuffer](https://crates.io/crates/vmcircbuffer) | Double-mapped circular storage |

References do not constitute dependency adoption decisions.

### 12. Scope and incremental adoption

Use this note as a consolidated architectural reference alongside the detailed Workshop design notes.

Prioritize architectural contracts and reusable development infrastructure before introducing specialized optimization mechanisms.

Apply changes incrementally during the corresponding component and subsystem review stages.

Do not perform repository-wide migrations, downstream consumer refactoring, speculative framework extraction or unrelated implementation changes.

Preserve simplicity wherever additional abstraction provides no demonstrated architectural or performance benefit.






















### Diagram conventions

| Convention | Meaning |
|---|---|
| Solid border | Mandatory component |
| Long dashed border | Optional component |
| Short dotted border | Conditionally mandatory component |
| Solid arrow | Logical processing order |
| Dotted arrow | Recovery or control flow |
| Dotted connection | Architectural decomposition |
| Indexed component | Repeatable instance |
| Stadium shape | Execution boundary or convergence |

### Architectural constraints

- Exactly one runtime per static instance.
- One or more exchange connections.
- One or more streams per exchange connection.
- Independent ingestion responsibilities per stream.
- Stream-specific state maintained before convergence.
- Order book reconstruction applicable to compatible depth streams.
- Ordering and merge required for multi-stream convergence.
- Single-stream instances may bypass merge.
- Optional components may be omitted when downstream contracts permit.
- Conditional components become mandatory when required by selected contracts.
- Stream types represent supported architectural categories and catalogue definitions. Implementation availability must be verified independently.


### Stream cardinality and convergence

- Each static instance owns exactly one runtime and one downstream processing pipeline.
- A single-stream instance bypasses cross-stream ordering and merge.
- A multi-stream instance requires mandatory convergence into one logical event stream.
- Ordering policies remain configurable, including immediate arrival-order processing without additional reordering buffers.
- Independent downstream pipelines require separate static instances.
- Arbitrary branching after convergence is unsupported.

Maintain separate architectural diagrams for single-stream and multi-stream instances.







## WS — Execution profiles and primitive policy

**Status:** Proposed architectural standard.

Define execution profiles as instance-level constraints governing component ownership, execution topology, synchronization and communication.

Execution profiles remain independent of runtime implementation, component implementation, variants and optimization configuration.

### 1. Execution profiles

| Property | `single-thread` | `partitioned` |
|---|---|---|
| Application workers | One | Multiple |
| State ownership | Direct, exclusive | Direct, exclusive per worker |
| Component invocation | Direct | Direct within worker |
| Dispatch | Prefer static | Prefer static |
| Inter-worker communication | None | Explicit boundaries |
| Synchronization | Avoid within pipeline | Boundary-specific |
| Concurrent business state | Avoid | Avoid |
| CPU affinity | Optional | Configurable per worker |
| Memory allocation | Prefer preallocation | Prefer worker-local preallocation |

Defer general shared-state execution profiles until justified by concrete workloads.

### 2. Primitive classification

- **Preferred** — default implementation choice.
- **Permitted** — acceptable when implementation requirements justify usage.
- **Discouraged** — avoid in latency-sensitive computational paths without justification.
- **Boundary** — intended for explicit communication or synchronization boundaries.
- **Excluded** — incompatible with the execution topology at the specified scope.

### 3. Ownership and memory primitives

| Primitive | Single-thread | Partitioned |
|---|---|---|
| `T` | Preferred | Preferred |
| `&T` | Preferred | Preferred |
| `&mut T` | Preferred | Preferred |
| `Box<T>` | Preferred | Preferred |
| `Box<[T]>` | Preferred | Preferred |
| `Rc<T>` | Permitted | Permitted locally |
| `Arc<T>` | Discouraged | Boundary |
| `Cell<T>` | Permitted | Permitted locally |
| `RefCell<T>` | Permitted | Permitted locally |
| `UnsafeCell<T>` | Permitted with safety justification | Permitted with safety justification |
| `MaybeUninit<T>` | Permitted with safety justification | Permitted with safety justification |
| Raw pointers | Permitted with safety justification | Permitted with safety justification |

Prefer direct ownership and compile-time borrowing over reference counting and interior mutability.

### 4. Storage and collections

| Primitive | Single-thread | Partitioned |
|---|---|---|
| `[T; N]` | Preferred | Preferred |
| `&[T]`, `&mut [T]` | Preferred | Preferred |
| Preallocated `Vec<T>` | Preferred | Preferred |
| `ArrayVec<T, N>` | Preferred where bounded | Preferred where bounded |
| `SmallVec` | Permitted | Permitted |
| `VecDeque<T>` | Permitted | Permitted |
| Circular buffers | Preferred for rolling storage | Preferred for rolling storage |
| `BTreeMap` | Permitted | Permitted |
| `HashMap` | Permitted | Permitted |
| `BinaryHeap` | Permitted | Permitted |
| Slab and arena storage | Permitted | Permitted |
| Structure of Arrays | Permitted | Permitted |
| Concurrent collections | Discouraged | Discouraged |

Collection selection remains implementation-specific and workload-dependent.

### 5. Synchronization and communication

| Primitive | Single-thread | Partitioned |
|---|---|---|
| Direct function calls | Preferred | Preferred locally |
| Local queues | Permitted | Permitted |
| Bounded SPSC ring buffers | Unnecessary for worker communication | Preferred boundary |
| MPSC queues | Discouraged | Permitted boundary |
| SPMC queues | Discouraged | Permitted boundary |
| MPMC queues | Discouraged | Discouraged |
| Double buffering | Permitted | Permitted |
| Triple buffering | Permitted | Permitted boundary |
| `AtomicBool` | Discouraged | Boundary |
| `AtomicUsize` | Discouraged | Boundary |
| `AtomicU64` | Discouraged | Boundary |
| `AtomicPtr<T>` | Discouraged | Boundary with safety justification |
| `CachePadded<T>` | Generally unnecessary | Permitted boundary |
| `Mutex<T>` | Discouraged | Discouraged |
| `RwLock<T>` | Discouraged | Discouraged |
| Inter-worker communication | Excluded | Explicitly configured |

Synchronization required by runtime internals, external libraries, networking, lifecycle management, observability and shutdown mechanisms remains permitted.

### 6. Dispatch and specialization

Prefer across both execution profiles:

- Direct function invocation.
- Static dispatch.
- Generics and const generics.
- Compile-time specialization.
- Typed configuration.
- Explicit state ownership.
- Zero-copy access where lifetimes permit.
- Reusable and preallocated memory.

Dynamic dispatch, trait objects and runtime polymorphism remain permitted where justified by implementation requirements.

Avoid unnecessary allocation, cloning, serialization and synchronization within steady-state computational paths.

### 7. Partitioned execution

Each worker should behave internally as a single-threaded execution region with exclusively owned component state.

Cross-worker communication must occur through explicitly defined boundaries.

Initial communication candidates:

- Bounded SPSC ring buffers.
- Cached-index SPSC queues.
- Batched SPSC queues.
- Zero-copy reservation-based queues.
- Double and triple buffering where event-loss semantics permit.

Potential configurable parameters:

- Queue capacity.
- Batch size.
- Payload representation.
- Cursor cache-line isolation.
- Polling strategy.
- Spin duration.
- Backpressure policy.
- Overflow policy.
- CPU affinity.

Waiting strategies may include:

- Busy spinning.
- CPU-assisted spinning.
- Adaptive spinning.
- Yielding.
- Parking.

Communication implementations and waiting strategies should be independently selectable where compatible.

Treat inter-worker communication as a candidate Workshop component family.

### 8. Atomic memory ordering

Atomic ordering belongs to the correctness contract of the synchronization implementation.

- `Relaxed` — independent atomic operations without publication guarantees.
- `Acquire` — observation of published data.
- `Release` — publication of initialized data.
- `AcqRel` — combined synchronization operations.
- `SeqCst` — sequential consistency where required.

Do not expose atomic ordering as an unrestricted optimization parameter.

Require correctness justification for synchronization algorithms, memory ordering, unsafe operations and publication semantics.

### 9. Component compatibility

Computational components should remain independent of execution topology wherever possible.

The same implementation should support both profiles when its ownership and interface requirements permit.

Avoid requiring universal `Send` and `Sync` bounds.

- Worker-local components may remain `!Send` and `!Sync` when constructed and retained on their owning worker.
- Values transferred between threads must satisfy applicable `Send` requirements.
- Values shared across threads must satisfy applicable `Sync` requirements.
- Mutable application state should remain exclusively owned unless explicitly required otherwise.

Illustrative component metadata:

```toml
[compatibility]
execution_profiles = ["single-thread", "partitioned"]
```

Variants may declare narrower compatibility where necessary.

Finalize metadata representation during component manifest and Registry review.

### 10. Builder responsibilities

Builder should eventually:

- Validate execution-profile compatibility.
- Select compatible implementations and variants.
- Determine component placement.
- Establish worker ownership.
- Generate direct invocation within workers.
- Establish explicit communication boundaries.
- Validate cross-worker payload compatibility.
- Exclude unnecessary synchronization infrastructure from generated single-threaded compositions.
- Preserve static specialization.

Builder must not require component-specific knowledge of internal collections, memory layouts or synchronization implementation details.

### 11. Enforcement and verification

Distinguish architectural guarantees from performance recommendations.

Enforce through composition and Rust type constraints:

- Worker ownership.
- Execution topology.
- Cross-thread transfer compatibility.
- Communication contracts.
- Applicable component compatibility.

Evaluate through conformance, review and benchmarking:

- Allocation behaviour.
- Dispatch overhead.
- Cache locality.
- Synchronization overhead.
- Communication latency.
- Throughput.
- Tail latency.
- Memory consumption.

Do not impose repository-wide primitive bans or assume a particular data structure is universally optimal.

### 12. Scope

Establish the execution-profile and primitive policy during Workshop design.

Record downstream requirements for subsequent Runtime, SDK, Builder, Registry, Conformance and Benchmarking reviews.

Do not refactor downstream consumers, migrate existing components or introduce new execution infrastructure as part of this design task.


## cardinality


Stream cardinality and execution profile should be completely independent architectural dimensions.
| | Single stream | Multiple streams |
|---|---|---|
| Single-thread | Supported | Supported |
| Partitioned | Supported | Supported |




## WS — Component compatibility and conformance contracts

Establish explicit, machine-readable compatibility declarations for every component implementation and variant.

### Responsibilities

| Subsystem | Responsibility |
|---|---|
| SDK | Define standardized contracts, capabilities and requirements |
| Component | Declare provided capabilities, prerequisites and constraints |
| Conformance | Verify declared capabilities and contractual compliance |
| Registry | Associate declarations with verification evidence |
| Builder | Resolve compatibility and compose validated components |

### Compatibility declarations

Cover applicable properties:

- Supported execution profiles.
- Provided and required capabilities.
- State ownership and thread affinity.
- Runtime and scheduling requirements.
- Configuration constraints.
- Platform, dependency and compilation requirements.
- Input and output representation compatibility.

Implementations may support multiple execution profiles without separate variants. Introduce variants only where structural specialization is necessary.

### Architectural principles

- Conformance verifies declarations against applicable contracts.
- Builder validates compatibility across the complete selected composition.
- Individual component conformance does not guarantee instance-level compatibility.
- Avoid hardcoded implementation-specific compatibility rules in Builder.
- Adding an implementation satisfying an existing composition contract should require no Builder modifications.

Finalize compatibility schemas during SDK, Conformance and Registry reviews. Defer downstream modifications until their respective review stages.


## WS — Inter-worker communication and partition boundaries

**Status:** Preliminary architectural direction. Finalize during execution topology and Builder review.

### 1. Communication ownership

Treat inter-worker communication as independently configurable infrastructure managed by Builder.

- Components on the same worker use direct invocation where applicable.
- Components on different workers require compatible communication boundaries.
- Computational components should remain independent of communication implementations.
- Ordinary users should not need to configure channels manually.
- Advanced users and optimizers may override compatible defaults.

### 2. Boundary classification

| Classification | Behaviour |
|---|---|
| `direct-only` | Producer and consumer must remain on the same worker |
| `transferable` | Builder may insert a compatible communication channel |
| `adapter-required` | Cross-worker transfer requires an explicitly supported adapter |

Declare applicable input/output contracts, representations, ownership requirements and transfer capabilities.

Conformance verifies declared capabilities. Builder validates compatibility within the selected composition.

### 3. Initial implementation direction

Prefer minimal communication infrastructure:

- Direct invocation for worker-local composition.
- Bounded, preallocated SPSC queues for compatible inter-worker communication.
- Explicitly supported partition boundaries.
- Co-location of components sharing exclusively owned mutable state.
- Rejection of unsupported cross-worker compositions.

Defer additional queue implementations, automatic partition optimization and complex transfer adapters until justified.

### 4. Correctness requirements

- Preserve required ordering, delivery and ownership semantics.
- Define queue capacity, overflow, backpressure and shutdown behaviour.
- Never silently introduce event loss, reordering or lossy state publication.
- Never implicitly introduce expensive copying, serialization or state reconstruction.
- Preserve resolved communication topology and effective configuration for inspection and reproducibility.

### 5. Future review

Evaluate Communication as a dedicated Workshop domain covering:

- Channel implementations.
- Waiting strategies.
- Batching.
- Payload transfer mechanisms.
- Backpressure and overflow policies.
- State publication.
- Communication benchmarking and optimization.

Keep communication outside the ordinary logical pipeline configuration and overview diagram.

Defer final contracts, metadata schemas, implementations and downstream modifications to their respective review stages.



## WS — Inter-worker communication and partition boundaries

**Status:** Preliminary architectural direction. Finalize during execution topology and Builder review.

### 1. Communication ownership

Treat inter-worker communication as independently configurable infrastructure managed by Builder.

- Components on the same worker use direct invocation where applicable.
- Components on different workers require compatible communication boundaries.
- Computational components should remain independent of communication implementations.
- Ordinary users should not need to configure channels manually.
- Advanced users and optimizers may override compatible defaults.

### 2. Boundary classification

| Classification | Behaviour |
|---|---|
| `direct-only` | Producer and consumer must remain on the same worker |
| `transferable` | Builder may insert a compatible communication channel |
| `adapter-required` | Cross-worker transfer requires an explicitly supported adapter |

Declare applicable input/output contracts, representations, ownership requirements and transfer capabilities.

Conformance verifies declared capabilities. Builder validates compatibility within the selected composition.

### 3. Initial implementation direction

Prefer minimal communication infrastructure:

- Direct invocation for worker-local composition.
- Bounded, preallocated SPSC queues for compatible inter-worker communication.
- Explicitly supported partition boundaries.
- Co-location of components sharing exclusively owned mutable state.
- Rejection of unsupported cross-worker compositions.

Defer additional queue implementations, automatic partition optimization and complex transfer adapters until justified.

### 4. Correctness requirements

- Preserve required ordering, delivery and ownership semantics.
- Define queue capacity, overflow, backpressure and shutdown behaviour.
- Never silently introduce event loss, reordering or lossy state publication.
- Never implicitly introduce expensive copying, serialization or state reconstruction.
- Preserve resolved communication topology and effective configuration for inspection and reproducibility.

### 5. Future review

Evaluate Communication as a dedicated Workshop domain covering:

- Channel implementations.
- Waiting strategies.
- Batching.
- Payload transfer mechanisms.
- Backpressure and overflow policies.
- State publication.
- Communication benchmarking and optimization.

Keep communication outside the ordinary logical pipeline configuration and overview diagram.

Defer final contracts, metadata schemas, implementations and downstream modifications to their respective review stages.



### Candidate communication implementations

| Primitive | Intended application |
|---|---|
| SPSC | Dedicated producer–consumer communication |
| Cached-index SPSC | Reduced cross-core cursor reads |
| Batched SPSC | Amortized synchronization overhead |
| Zero-copy SPSC | Direct reservation and consumption of queue slots |
| MPSC | Multiple producers feeding one consumer |
| SPMC | Distribution of work among multiple consumers |
| MPMC | General concurrent work distribution |
| Disruptor-style ring buffer | Sequence-based event distribution |
| Double buffering | Snapshot or batch exchange |
| Triple buffering | Latest-state publication |
| Seqlock | Consistent snapshot reads under compatible memory-safety constraints |

### Candidate waiting strategies

- Busy spinning.
- CPU-assisted spinning.
- Adaptive spinning.
- Bounded spinning followed by parking.
- Thread yielding.
- Thread parking.

### Candidate Rust libraries

- `rtrb`
- `ringbuf`
- `thingbuf`
- `crossbeam-channel`
- `crossbeam-queue`
- `flume`
- `disruptor`
- `triple_buffer`

Evaluate implementations against equivalent delivery semantics, payload sizes, throughput, latency distributions, CPU utilization and memory consumption.

These are evaluation candidates, not mandatory implementations or approved dependencies.



## WS — Partition types and computational worker pools

**Status:** Proposed architectural direction.

Retain two instance-level execution profiles:

- `single-thread`
- `partitioned`

Support specialized partition types within the `partitioned` profile without introducing additional execution profiles.

### 1. Partition types

| Property | `dedicated` | `compute-pool` |
|---|---|---|
| Workers | One | One or more |
| Scheduling | Static placement | Implementation-specific |
| State ownership | Persistent local state | Task-dependent |
| Component assignment | Fixed | Potentially shared |
| Communication | Events | Tasks and results |
| CPU affinity | Configurable | Configurable |

### 2. Dedicated partitions

- Own one or multiple components.
- Support multiple connections and streams per worker.
- Prefer direct ownership and sequential component invocation.
- Communicate across partitions through explicit boundaries.
- Preserve worker-local state without unnecessary synchronization.

### 3. Computational pool partitions

Provide independently configurable computational resources for compatible components.

Potential applications include:

- Spectra feature computation.
- ML inference.
- Numerical preprocessing.
- Independent strategy evaluations.
- Other computationally intensive workloads.

Multiple components may reuse a common computational pool. Dedicated pools remain possible where isolation, contention or latency requirements justify them.

Pool implementations encapsulate scheduling, task distribution, work stealing, synchronization and worker management.

Consider computational pools as a selectable Workshop component family.

### 4. Communication contracts

Computational pools must establish explicit contracts covering:

- Task submission.
- Input and result ownership.
- Completion notification.
- Task and event correlation.
- Ordering and synchronization requirements.
- Bounded capacity and backpressure.
- Failure propagation.
- Cancellation and shutdown.
- Resource allocation.

Reuse established inter-worker communication infrastructure where applicable.

### 5. Component responsibilities

Distinguish between:

- Whole-component execution assigned to a computational pool.
- Component-internal parallelization of independent computations.

Whole-component assignment may be managed by Builder when compatible with declared execution, ownership and ordering contracts.

Internal computational decomposition remains the responsibility of the component implementation.

Unrelated components must not require modification when computational pools are introduced.

### 6. Builder responsibilities

Builder should eventually:

- Resolve partition placement and resource allocation.
- Validate computational pool compatibility.
- Establish submission and completion boundaries.
- Prevent incompatible state sharing.
- Account for worker counts, CPU affinity and resource oversubscription.
- Preserve effective scheduling and communication configuration.

Builder must not infer computational independence or implement pool-specific scheduling algorithms.

### 7. Scope

Computational pools are optional execution resources within the partitioned profile.

Keep the logical processing pipeline independent of physical partition topology.

Defer implementation selection, scheduling policies, detailed contracts and optimization parameters until computational workloads justify their introduction.



## WS — Computational pool components

**Status:** Proposed architectural direction. Restricted initial scope.

Establish computational pools as independently selectable Workshop infrastructure components within the `partitioned` execution profile.

Preserve a general architectural direction while restricting initial functionality to explicitly justified computational workloads.

### 1. Component model

| Property | Definition |
|---|---|
| Domain | Execution infrastructure |
| Family | Computational pool |
| Implementations | Rayon, custom CPU worker pools |
| Variants | Implementation-specific scheduling and execution specializations |
| Ownership | Instance-level execution resource |
| Execution profile | `partitioned` |
| Initial consumer | Spectra |
| Initial backend | CPU |
| Cardinality | Zero or one pool per static instance |
| Allocation | Dedicated to Spectra |
| Worker count | Configurable |

Follow the standard component crate structure, configuration, variants, documentation, conformance and benchmarking conventions.

### 2. Execution architecture

Computational pools provide supplementary computational capacity alongside dedicated execution workers.

- Spectra remains assigned to its owning execution worker.
- Spectra retains authoritative ownership of persistent computational state.
- Pool workers execute explicitly submitted computational tasks.
- Pool implementations encapsulate scheduling, task distribution, synchronization and worker management.
- Preserve direct invocation between ordinary pipeline components.
- Keep computational pools outside the logical processing pipeline.
- Preserve sequential Spectra execution without requiring a computational pool.

Computational pools must not introduce additional instance-level execution profiles.

### 3. Initial restrictions

- Support at most one computational pool per static instance.
- Restrict computational pool usage to the `partitioned` execution profile.
- Restrict initial consumer eligibility to Spectra.
- Support CPU-based computation only.
- Prohibit nested computational pools.
- Prohibit arbitrary migration of complete components into computational pools.
- Prohibit automatic decomposition of computational workloads by Builder.
- Exclude transport, exchange, ingestion, ordering, merging and other downstream components from initial pool eligibility.

These restrictions represent deliberate scope limitations and may be reconsidered following empirical evaluation.

### 4. SDK integration

Expose typed computational capabilities independently of concrete pool implementations.

- Prefer static composition and typed interfaces.
- Support explicit task submission and result collection.
- Preserve implementation-specific scheduling internally.
- Allow Spectra implementations and variants to declare computational requirements.
- Support sequential execution or fallback where explicitly compatible.
- Avoid requiring Spectra to construct or manage worker pools directly.

Computational capability contracts should describe supported workloads and execution requirements without embedding implementation-specific knowledge into Builder.

Illustrative capability declaration:

    [capabilities]
    supported_workloads = ["spectra.feature_batch"]

Finalize workload contracts during SDK and Spectra review.

Avoid introducing generalized task abstractions beyond demonstrated requirements.

### 5. Correctness constraints

- Spectra determines computational independence and dependency ordering.
- Preserve authoritative state ownership.
- Preserve event ordering and result correlation.
- Ensure consistent input observations across parallel feature calculations.
- Prevent uncontrolled concurrent mutation.
- Preserve required computational dependencies and completion semantics.
- Do not automatically parallelize stateful operations.
- Define failure propagation, cancellation and shutdown behaviour.
- Establish numerical equivalence requirements between sequential and parallel implementations.
- Prevent resource oversubscription.

Parallel execution must not silently alter financial or temporal semantics.

### 6. Builder responsibilities

Builder should resolve:

- Pool implementation and variant.
- Pool instantiation and lifecycle.
- Spectra workload compatibility.
- Worker counts and CPU affinity.
- Communication and completion mechanisms.
- Resource budgets and compatibility constraints.
- Exclusion of unused computational infrastructure.

Builder must remain independent of pool-specific scheduling algorithms and feature-specific computational semantics.

### 7. Performance evaluation

Evaluate independently:

- Pool implementations and variants.
- Worker counts.
- Scheduling algorithms.
- Static workload distribution.
- Dynamic workload distribution.
- Work stealing.
- Task granularity.
- Queue capacities.
- Batching.
- CPU affinity.
- Sequential versus parallel computation.

Before introducing parallel execution complexity, evaluate:

- Incremental feature computation.
- Shared intermediate calculations.
- Cache-efficient data layouts.
- Elimination of redundant calculations.
- SIMD vectorization.

Benchmark complete instance behaviour alongside isolated computational pool performance.

Measure throughput, latency distributions, synchronization overhead, CPU utilization, memory consumption and the impact of computational waiting on upstream and downstream processing.

Do not assume parallel computation is inherently faster.

### 8. Deferred extensions

Preserve the possibility of future extensions without implementing speculative infrastructure.

Potential extensions include:

- Multiple computational pools per instance.
- Shared computational pools.
- Dedicated pools for additional consumers.
- User-defined computational workloads.
- Specialized numerical computation pools.
- ML inference acceleration.
- GPU-backed execution, including CUDA and ROCm.
- Heterogeneous CPU and GPU execution.
- Workload prioritization and resource isolation.

GPU execution may require separate contracts covering device memory, data transfers, kernel execution, synchronization and asynchronous completion.

Do not prematurely impose identical execution abstractions on CPU and GPU backends.

### 9. Execution profile policy

Retain exactly two instance-level execution profiles:

- `single-thread` — one application worker with direct component ownership and execution.
- `partitioned` — multiple explicitly assigned execution workers with optional computational resources.

Treat computational pools as an execution resource within the partitioned profile.

Do not introduce generalized `free`, `shared-state`, `work-stealing` or `hybrid` execution profiles.

Additional execution models should require concrete architectural justification and reproducible evidence demonstrating limitations of the existing profiles.

Prefer extending compatible execution capabilities over multiplying instance-level execution profiles.

### 10. Scope

Establish the computational pool component model and architectural constraints.

Defer implementation selection, detailed contracts, scheduling mechanisms and downstream integration until the corresponding Workshop, SDK, Spectra and Builder review stages.

Do not refactor existing downstream components or introduce speculative execution infrastructure as part of this design task.




## WS — Pipeline termination and segment replacement

**Status:** Proposed architectural direction.

Introduce two component-level extension properties enabling users to customize the standard pipeline while preserving constrained sequential composition.

| Property | Responsibility |
|---|---|
| `termination_point` | Permits custom terminal processing after the component |
| `reentry_point` | Permits compatible custom processing to rejoin the pipeline before the component |

Extension eligibility should be established by family contracts and refined by implementations or variants where necessary.

### 1. Pipeline termination

Allow users to terminate the standard MarketForge pipeline at explicitly supported boundaries and assume responsibility for all subsequent processing.

Example:

    Runtime → Transport → Exchange → Ingestion → Custom Application

Terminal components must:

- Consume the upstream output contract.
- Respect execution-profile and ownership constraints.
- Respect instance lifecycle and shutdown requirements.
- Satisfy applicable conformance requirements.

Terminal components do not require a downstream output contract.

Pipeline termination does not imply termination of the event loop. The instance continues delivering observations to the custom terminal component.

Exclude unused downstream components and dependencies from static composition.

### 2. Pipeline segment replacement

Allow users to replace a contiguous section of the standard pipeline with custom processing and subsequently rejoin MarketForge at a compatible downstream boundary.

Example:

    Standard:
    Conversion → Spectra → Inference → Strategy → Risk → Order Management → Execution

    Customized:
    Conversion → Custom Application → Risk → Order Management → Execution

The custom implementation assumes responsibility for all replaced computational stages.

| Entry after | Rejoin before | Custom responsibility |
|---|---|---|
| Ingestion | Strategy | Proprietary feature computation |
| Conversion | Inference | Custom feature engineering |
| Conversion | Risk | Proprietary decision system |
| Spectra | Risk | Custom inference and strategy |
| Inference | Portfolio | Custom decision logic |

All combinations remain subject to contract compatibility and mandatory architectural guarantees.

### 3. Proposed extension eligibility

| Component | Termination after | Re-entry before |
|---|---|---|
| Runtime | No | No |
| Transport | No | No |
| Exchange | No | No |
| Stream | No | No |
| Ingestion | Single-stream only | No |
| Ordering & Merge | Yes | No |
| Conversion | Yes | Yes |
| Spectra | Yes | Yes |
| Preprocessing | Yes | Yes |
| Inference | Yes | Yes |
| Strategy | Yes | Yes |
| Portfolio | Yes | Yes |
| Risk | Conditional | Yes |
| Order Management | Conditional | Restricted |
| Execution | N/A | Restricted |

Finalize eligibility during individual domain and family reviews.

### 4. Component metadata

Expose extension properties through standardized component declarations.

Illustrative declaration:

    [extensions]
    termination_point = true
    reentry_point = true

    [input]
    contract = "market_event.v1"

    [output]
    contract = "converted_market_event.v1"

Support conditional eligibility based on:

- Stream cardinality.
- Selected execution profile.
- Input and output contracts.
- State ownership.
- Representation compatibility.
- Mandatory upstream and downstream guarantees.

Extension properties establish eligibility. They do not independently guarantee compatibility.

### 5. Custom component declaration

Illustrative segment replacement:

    [replacement]
    after = "conversion"
    before = "risk"

    [input]
    contract = "converted_market_event.v1"

    [output]
    contract = "order_intent.v1"

Illustrative terminal component:

    [termination]
    after = "conversion"

    [input]
    contract = "converted_market_event.v1"

Custom components follow established Workshop crate, configuration, documentation, scaffolding and conformance conventions.

### 6. Architectural constraints

- Preserve a single logical downstream processing pipeline.
- Permit only contiguous segment replacement.
- Permit only forward re-entry.
- Prohibit arbitrary branching, cycles and backward jumps.
- Preserve mandatory convergence for multi-stream instances.
- Preserve mandatory risk, order-management and execution guarantees when reusing managed execution.
- Preserve required state initialization, lifecycle and recovery semantics.
- Do not automatically infer missing financial or computational transformations.
- Resolve extensions statically during composition.
- Exclude replaced components and unused dependencies from production builds.
- Avoid introducing runtime dispatch solely to support extensions.

### 7. Conformance responsibilities

Verify applicable:

- Upstream input compatibility.
- Downstream output compatibility.
- Execution-profile compatibility.
- State ownership and lifetime requirements.
- Event ordering and delivery semantics.
- Initialization, failure and shutdown behaviour.
- Mandatory guarantees associated with re-entry boundaries.

Custom terminal implementations require input-side and lifecycle conformance.

Segment replacements require both input-side and output-side conformance.

### 8. Builder responsibilities

Builder should:

- Resolve declared termination and re-entry eligibility.
- Validate selected extension boundaries.
- Validate contracts and mandatory architectural constraints.
- Resolve replacement of intermediate stages.
- Preserve compatible worker placement and communication boundaries.
- Generate direct, statically composed invocation.
- Record replaced stages and effective extension boundaries in build manifests.

Builder must remain independent of proprietary computational semantics and custom implementation internals.

### 9. Scope

Preserve three distinct customization mechanisms:

1. Individual component implementation replacement.
2. Pipeline termination.
3. Contiguous pipeline segment replacement.

Keep extension mechanisms independent of execution profiles and computational pool selection.

Do not introduce a general-purpose execution graph, unrestricted pipeline rewiring or additional execution profiles.

Defer final metadata schemas, extension contracts, CLI integration and downstream modifications to their respective review stages.



## WS — Disruptor-based communication implementation

**Status:** Candidate Workshop implementation. Evaluate during Communication domain review.

**Reference:** [disruptor-rs](https://github.com/nicholassm/disruptor-rs)

Evaluate `disruptor-rs` as an independently selectable communication implementation for partitioned execution.

### 1. Component model

| Property | Definition |
|---|---|
| Domain | Communication |
| Family | Inter-worker event transfer |
| Implementation | `disruptor-rs` |
| Execution profile | `partitioned` |
| Integration | Prefer externally managed workers through `EventPoller` |
| Storage | Preallocated bounded ring buffer |
| Synchronization | Sequence-based atomic cursors |

Preserve Builder ownership of execution topology, worker placement and resource allocation.

### 2. Candidate variants

- Single Producer Single Consumer (SPSC).
- Multiple Producer Single Consumer (MPSC).
- Single Producer Multiple Consumer (SPMC).
- Multiple Producer Multiple Consumer (MPMC).
- Sequence-dependent consumer groups.

Prioritize SPSC initially. Introduce additional variants only where supported by established execution topology and delivery contracts.

Distinguish multicast consumption from work distribution.

### 3. Implementation characteristics

Evaluate the following techniques:

- Preallocated, contiguous event storage.
- Power-of-two ring buffer capacities.
- Bitmask-based indexing.
- Cache-line-separated atomic cursors.
- Sequence-based publication and consumption.
- Acquire/release synchronization.
- In-place event construction.
- Borrowed event consumption.
- Batch publication and consumption.
- Static dispatch.
- Optimized single-consumer barriers.

### 4. Communication capabilities

Consider extending communication contracts with the following capabilities:

| Capability | Responsibility |
|---|---|
| In-place publication | Construct events directly in reserved communication storage |
| Borrowed consumption | Process events directly from communication storage |
| Batch publication | Publish multiple prepared events together |
| Batch consumption | Consume multiple available events together |
| External polling | Integrate communication with application-managed workers |
| Multicast | Deliver the same event to multiple consumers |
| Consumer dependencies | Coordinate processing through completion sequences |

These capabilities remain implementation-dependent.

### 5. Configuration candidates

- Ring buffer capacity.
- Producer and consumer topology.
- Publication batch size.
- Consumption batch size.
- Waiting strategy.
- Polling strategy.
- Backpressure policy.
- Consumer dependency configuration.

Distinguish structural configuration from runtime-adjustable parameters.

Avoid exposing synchronization internals as unrestricted optimization parameters.

### 6. Correctness requirements

- Preserve required event ordering and delivery guarantees.
- Prevent premature slot reuse.
- Prevent borrowed references from escaping valid consumption lifetimes.
- Validate publication and consumption behaviour during errors and shutdown.
- Define behaviour when producers encounter exhausted capacity.
- Account for slow consumers and resulting backpressure.
- Validate compatibility with asynchronous runtime scheduling.

The `EventPoller` implementation advances its consumer cursor across the available event range when an `EventGuard` is dropped, including unread events. Explicitly address partial batch consumption to prevent unintended event loss.

Avoid blocking publication or unrestricted busy spinning on workers responsible for network readiness and heartbeat processing.

### 7. Benchmarking

Evaluate against equivalent communication implementations:

- `rtrb`
- `ringbuf`
- `crossbeam-channel`
- Future specialized SPSC implementations.

Measure:

- Throughput.
- p50, p95, p99 and p99.9 latency.
- Maximum observed latency.
- CPU utilization.
- Memory consumption.
- Allocation behaviour.
- Cache misses and cross-core communication costs.
- Burst handling.
- Behaviour under sustained saturation.
- End-to-end instance performance.

Include realistic MarketForge payloads covering trades, depth updates, feature vectors and order intents.

Compare equivalent delivery semantics, payload sizes, CPU placement and waiting strategies.

### 8. References

- [Repository](https://github.com/nicholassm/disruptor-rs)
- [Ring buffer](https://github.com/nicholassm/disruptor-rs/blob/master/src/ringbuffer.rs)
- [Atomic cursors](https://github.com/nicholassm/disruptor-rs/blob/master/src/cursor.rs)
- [Single producer](https://github.com/nicholassm/disruptor-rs/blob/master/src/producer/single.rs)
- [Event poller](https://github.com/nicholassm/disruptor-rs/blob/master/src/consumer/event_poller.rs)
- [SPSC benchmarks](https://github.com/nicholassm/disruptor-rs/blob/master/benches/spsc.rs)

### 9. Scope

Treat Disruptor as a communication implementation candidate within the existing component architecture.

Do not introduce additional execution profiles, arbitrary pipeline branching or implementation-specific Builder logic.

Do not assume performance superiority based on upstream benchmarks.

Defer dependency adoption, implementation, conformance testing and downstream integration until the Communication domain review.


## WS — Additional optimization candidates

**Reference:** [Barter](https://github.com/barter-rs/barter-rs)

### 1. Synchronous execution

- Evaluate an executor-free blocking implementation for compatible workloads.
- Preserve direct invocation and exclusive state ownership.
- Support required heartbeat, timeout and shutdown semantics.
- Benchmark against Tokio and Compio under equivalent workloads.

### 2. Static identifier resolution

- Resolve human-readable identifiers during composition or initialization.
- Prefer dense numerical indexing for instruments, streams, books and features.
- Generate direct field access for statically known singleton components.
- Eliminate unnecessary hashing and string comparisons from steady-state processing.

### 3. Independent state replication

- Evaluate optional snapshot-based and incremental state replication for TUI monitoring.
- Preserve exclusive ownership of authoritative computational state.
- Avoid introducing UI-related synchronization into the live processing pipeline.
- Validate update continuity and support replica resynchronization.

Defer implementation until the respective Runtime, Builder and TUI review stages.


## WS — Shared-memory publication and multiple consumers

**Status:** Deferred architectural extension.

Consider introducing an optional component capability allowing output publication to multiple independent consumers through shared memory.

### 1. Component capabilities

Illustrative metadata:

    [capabilities]
    shared_memory_publication = true
    multiple_consumers = true

Distinguish between:

- Support for shared-memory publication.
- Support for multiple independent consumers.
- Supported payload representations.
- Supported delivery and ownership semantics.

These capabilities are independent and subject to compatibility validation.

### 2. Potential applications

- Multiple trading instances consuming identical market data.
- Shared connectivity and ingestion infrastructure.
- Shared order book snapshots.
- Shared feature computation.
- Independent monitoring and research consumers.
- Parallel evaluation of alternative strategies.

### 3. Architectural principles

- Preserve independent, self-contained static instances as the default.
- Shared-memory publication remains optional.
- Avoid coupling computational components directly to IPC implementations.
- Prefer dedicated publication and subscription adapters.
- Preserve exclusive ownership of mutable authoritative state.
- Support immutable observations and explicitly managed buffer lifetimes.
- Distinguish reliable event delivery from latest-state publication.
- Avoid introducing additional execution profiles.

### 4. Correctness requirements

Account for:

- Consumer registration and disconnection.
- Slow or stalled consumers.
- Buffer exhaustion and backpressure.
- Event ordering and sequence continuity.
- Publisher failure and recovery.
- Consumer initialization and resynchronization.
- Shared-memory lifecycle and cleanup.
- Payload layout and version compatibility.

### 5. Candidate implementations

- [iceoryx2](https://github.com/eclipse-iceoryx/iceoryx2)
- [Wingfoil iceoryx2 adapter](https://github.com/wingfoil-io/wingfoil/tree/main/crates/wingfoil/src/adapters/iceoryx2)

### 6. Scope

Treat shared-memory publication as an optional deployment and communication capability.

Evaluate its performance against independent ingestion instances, accounting for aggregate CPU utilization, memory consumption, network bandwidth, connection limits and end-to-end latency.

Defer implementation until multi-instance workloads demonstrate measurable benefits.

Do not introduce mandatory IPC infrastructure or modify existing downstream components.


## WS — Shared-memory constraints and zero-copy publication

**Status:** Architectural consideration. Deferred implementation.

Shared-memory communication must not be assumed to provide end-to-end zero-copy processing. Integration adapters may introduce additional payload copies during publication and consumption.

### 1. Design principles

- Prefer established shared-memory libraries over custom IPC infrastructure.
- Preserve direct invocation and borrowing for worker-local communication.
- Prefer in-process communication mechanisms for partitioned execution.
- Consider shared-memory IPC primarily for independent processes.
- Avoid unnecessary intermediate payload materialization.

### 2. Component output capabilities

Evaluate optional support for externally provided output storage.

Potential capabilities:

- Direct construction into preallocated storage.
- In-place publication into reserved channel slots.
- Loaned buffer acquisition.
- Borrowed consumption.
- Explicit buffer lifetime and ownership management.
- Reusable allocation pools.

These capabilities may benefit ordinary buffers, SPSC queues, Disruptor implementations, computational pools and shared-memory IPC.

### 3. Compatibility constraints

- Validate payload layout, alignment and lifetime requirements.
- Prevent premature buffer reuse and invalid reference retention.
- Distinguish zero-copy transport from end-to-end zero-copy processing.
- Explicitly identify adapters requiring payload copying or serialization.
- Avoid silently introducing conversions or additional allocations.
- Preserve simpler owned-value transfer where more efficient.

### 4. Performance evaluation

Measure publication and consumption costs independently, including:

- Payload size and copy frequency.
- Allocation and initialization overhead.
- Cache locality and cross-core memory traffic.
- Synchronization overhead.
- End-to-end latency and throughput.

Compare direct borrowing, owned-value transfer, in-place construction and loaned buffer publication under equivalent workloads.

Do not assume copying is a bottleneck without measurement. Small payloads may be cheaper to copy than to manage through shared ownership.

### 5. References

- [iceoryx2](https://github.com/eclipse-iceoryx/iceoryx2)
- [Wingfoil publisher](https://github.com/wingfoil-io/wingfoil/blob/main/crates/wingfoil/src/adapters/iceoryx2/write.rs)
- [Wingfoil subscriber](https://github.com/wingfoil-io/wingfoil/blob/main/crates/wingfoil/src/adapters/iceoryx2/read.rs)

Defer implementation until demonstrated performance requirements justify additional ownership and lifetime complexity.


## WS — Aeron communication implementation and publication contracts

**Status:** Planned evaluation. Deferred implementation.

Evaluate Aeron as a selectable communication implementation for shared market-data distribution, independent static instances and future distributed deployment.

### 1. Component model

| Property | Definition |
|---|---|
| Domain | Communication |
| Family | Inter-process event distribution |
| Implementation | Aeron |
| Rust integration | Rusteron |
| Initial transport | Shared-memory IPC |
| Future transport | UDP unicast and multicast |
| Publication | Exclusive or concurrent |
| Consumption | Independent subscriptions |
| Infrastructure | Embedded or standalone Media Driver |

### 2. Initial use cases

- Shared market-data ingestion across independent trading instances.
- Distribution of normalized observations and order book updates.
- Independent strategy evaluation against identical observations.
- Shadow trading and parallel experimentation.
- External monitoring and research consumers.
- Reusable publication of computational results.

Preserve independent, self-contained static instances as the default deployment model.

### 3. Publication contract

Evaluate a standardized publication capability independently of Aeron.

Support the following lifecycle where applicable:

1. Reserve destination storage.
2. Obtain exclusive writable access.
3. Construct the payload directly in destination storage.
4. Commit successful publication.
5. Abort unsuccessful publication.

Prefer RAII guards that automatically abort uncommitted reservations.

Potential applications include:

- SPSC ring buffers.
- Disruptor implementations.
- Shared-memory communication.
- Preallocated computational buffers.
- Aeron publications.

Preserve conventional owned-value publication as an alternative.

### 4. Aeron-specific capabilities

Evaluate:

- Exclusive publication for single-producer workloads.
- Concurrent publication.
- `offer` versus `tryClaim`.
- Direct payload construction.
- Borrowed subscriber processing.
- Independent subscriber cursors.
- Batch consumption.
- Controlled polling.
- Tethered and untethered subscriptions.
- Embedded versus standalone Media Driver.
- Publication and subscription lifecycle management.

### 5. Configuration candidates

- Term buffer length.
- Publication window length.
- Maximum payload length and applicable transport limits.
- Fragmentation and reassembly.
- Polling fragment limit.
- Idle and waiting strategies.
- Publication timeout and unblock behaviour.
- Subscriber coupling.
- Backpressure policy.
- CPU affinity.
- Media Driver threading configuration.
- Shared-memory directory and capacity.

Validate parameter applicability against the selected Aeron implementation, transport and dependency version.

### 6. Correctness constraints

- Preserve required delivery and ordering guarantees.
- Prevent publication of partially initialized payloads.
- Prevent invalid retention of borrowed message storage.
- Validate reservation sizes and fragmentation restrictions.
- Account for stalled publishers and expired reservations.
- Explicitly handle slow or disconnected subscribers.
- Prevent noncritical consumers from unnecessarily blocking critical processing.
- Define snapshot acquisition, sequence continuity and resynchronization.
- Define publisher and subscriber restart semantics.
- Preserve payload layout and schema compatibility.
- Reject incompatible delivery guarantees.

Do not assume shared-memory transport guarantees end-to-end zero-copy processing.

### 7. Pipeline integration

Evaluate two complementary component capabilities:

- Terminal publication after an eligible processing stage.
- External subscription as an alternative input source at a compatible pipeline boundary.

Example deployment:

    Market-data instance
        Exchange → Ingestion → Aeron Publication

    Trading instance A
        Aeron Subscription → Spectra → Strategy → Execution

    Trading instance B
        Aeron Subscription → Spectra → Strategy → Execution

Preserve applicable integrity, recovery, convergence and downstream compatibility requirements.

Keep deployment topology independent of instance execution profiles.

### 8. Benchmarking

Compare against:

- Independent ingestion per static instance.
- iceoryx2.
- Other shared-memory publication implementations.
- In-process SPSC and Disruptor baselines where semantically comparable.

Evaluate:

- Publication and consumption latency.
- End-to-end observation latency.
- p50, p95, p99 and p99.9 latency.
- Throughput and burst handling.
- Aggregate CPU utilization.
- Memory consumption.
- Payload copying and allocation behaviour.
- Cache and cross-core memory traffic.
- Subscriber scalability.
- Slow-consumer interference.
- Maximum sustainable instance density.
- Recovery and resynchronization costs.

Include trades, incremental depth updates, snapshots and feature vectors as representative payloads.

### 9. References

- [Aeron](https://github.com/aeron-io/aeron)
- [Rusteron](https://github.com/gsrxyz/rusteron)
- [Publications and subscriptions](https://aeron.io/docs/aeron/publications-subscriptions/)
- [Log buffers and images](https://aeron.io/docs/aeron/log-buffers-images/)
- [Exclusive publication implementation](https://github.com/aeron-io/aeron/blob/master/aeron-client/src/main/c/aeron_exclusive_publication.c)
- [IPC publication implementation](https://github.com/aeron-io/aeron/blob/master/aeron-driver/src/main/c/aeron_ipc_publication.c)

### 10. Scope

Schedule an explicit experimental evaluation during the Communication domain review.

Prioritize shared-memory IPC and exclusive publication.

Defer Aeron Archive, Aeron Cluster, network distribution and production adoption.

Account for native C dependencies, FFI boundaries, build reproducibility and deployment complexity.

Do not introduce mandatory IPC infrastructure, additional execution profiles or Aeron-specific Builder logic.

Adopt independently useful publication contracts regardless of the eventual Aeron adoption decision.


## WS — Shared-memory configuration and payload-dependent optimization

**Status:** Proposed optimization direction. Deferred implementation.

Expose communication implementation parameters through standard Workshop configuration and introspection facilities.

Preserve implementation-specific configuration capabilities independently of optimization search spaces.

### 1. Candidate configuration parameters

| Implementation | Parameters |
|---|---|
| Zenoh | Pool size, message size threshold, initialization mode, automatic transport optimization, allocation policy, provider backend |
| iceoryx2 | Subscriber buffer size, publisher history size, maximum borrowed samples, maximum loaned samples, overflow policy |
| Aeron | Term buffer length, publication window, fragment limit, idle strategy, driver threading model, CPU affinity |
| SPSC | Capacity, batching, cursor caching, waiting strategy, cache-line isolation |
| Disruptor | Ring buffer capacity, producer topology, consumer barriers, batching, waiting strategy |

Validate parameter availability and applicability against concrete implementation versions.

### 2. Payload-dependent communication

Evaluate communication strategies selected according to payload characteristics.

| Strategy | Potential application |
|---|---|
| Inline value transfer | Small fixed-size events |
| Preallocated ring buffer | Frequent bounded observations |
| In-place publication | Direct event construction |
| Loaned buffers | Large or variable-length payloads |
| Shared buffer pools | Reusable storage across consumers |
| Shared-memory IPC | Independent application instances |

Investigate configurable payload-size thresholds governing communication strategy selection.

Prefer compile-time specialization where payload characteristics are statically known. Evaluate runtime selection for variable-size payloads.

### 3. Optimization variables

- Payload size and representation.
- Communication strategy selection thresholds.
- Pool capacity and allocation granularity.
- Buffer alignment.
- Publication and consumption batch sizes.
- Concurrent outstanding buffers.
- Initialization and allocation policies.
- Producer and consumer placement.
- Waiting and backpressure strategies.

Determine crossover points empirically for each relevant hardware configuration and workload.

### 4. Correctness and reproducibility

- Preserve equivalent delivery, ordering and ownership guarantees across strategies.
- Restrict optimization to semantically compatible configurations.
- Record requested, negotiated and effective communication mechanisms.
- Explicitly configure permitted fallback behaviour.
- Detect unintended transport fallback during benchmarking.
- Account for allocation, copying, synchronization and cache-coherence costs.
- Do not assume zero-copy communication is universally faster.

### 5. References

- [Zenoh configuration](https://github.com/eclipse-zenoh/zenoh/blob/main/DEFAULT_CONFIG.json5)
- [Zenoh shared-memory publisher](https://github.com/eclipse-zenoh/zenoh/blob/main/examples/examples/z_pub_shm.rs)
- [iceoryx2 configuration](https://docs.rs/iceoryx2/latest/iceoryx2/config/struct.PublishSubscribe.html)
- [Aeron](https://github.com/aeron-io/aeron)
- [Disruptor-rs](https://github.com/nicholassm/disruptor-rs)

### 6. Scope

Evaluate payload-dependent communication optimization as a general Workshop capability.

Keep implementation selection, communication configuration and optimization policies independent.

Defer automatic strategy selection, dependency adoption and downstream integration until the Communication and Optimization review stages.


## WS — Buffer management and reusable memory infrastructure

**Status:** High-priority architectural investigation.

Investigate buffer management as a reusable Workshop infrastructure capability applicable to both `single-thread` and `partitioned` execution profiles.

Evaluate whether centralized development facilities and standardized storage contracts can reduce redundant allocation, copying and memory-management complexity without compromising static composition or direct ownership.

### 1. Separation of responsibilities

Distinguish three independently configurable architectural concerns:

| Concern | Responsibility |
|---|---|
| Storage management | Allocation, capacity, alignment, reuse and recycling |
| Payload ownership | Owned, borrowed, loaned or shared immutable access |
| Communication | Transfer, publication, synchronization and delivery |

Establish explicit compatibility constraints between these concerns.

Avoid unnecessary coupling between computational components, storage implementations and communication mechanisms.

### 2. Candidate component family

| Property | Definition |
|---|---|
| Domain | Execution infrastructure |
| Family | Buffer management |
| Implementations | Local buffers, arenas, reusable pools, shared storage |
| Variants | Allocation, layout, ownership and recycling specializations |
| Execution profiles | Single-thread and partitioned |
| Consumers | Compatible computational and communication components |

Evaluate whether buffer management should expose independently selectable components, SDK facilities or a combination of both.

### 3. Candidate storage implementations

| Implementation | Single-thread | Partitioned |
|---|---|---|
| Directly owned storage | Yes | Yes |
| Fixed-size arrays | Yes | Yes |
| Preallocated vectors | Yes | Yes |
| Reusable scratch buffers | Yes | Yes |
| Fixed-capacity arenas | Yes | Yes |
| Slab allocation | Yes | Yes |
| Worker-local buffer pools | Yes | Yes |
| Cross-worker loaned buffers | Unnecessary | Yes |
| Immutable snapshot pools | Where applicable | Yes |
| Shared-memory IPC pools | External consumers | External consumers |

Preserve ordinary Rust ownership and directly allocated storage as the baseline.

### 4. Potential applications

| Component | Storage opportunity |
|---|---|
| Transport | Reusable receive and transmission buffers |
| Parsing | Direct construction into destination storage |
| Normalization | In-place transformation where compatible |
| Integrity | Reusable validation workspace |
| Recovery | Preallocated snapshot and pending-update buffers |
| Order Book | Reusable depth storage and snapshot publication |
| Ordering & Merge | Preallocated event storage |
| Conversion | Reusable conversion workspace |
| Spectra | Shared intermediate calculations and scratch buffers |
| Computational Pool | Loaned inputs and preallocated result storage |
| Preprocessing | Reusable numerical arrays |
| Inference | Preallocated input and output tensors |
| Communication | Reserved publication slots and reusable payload storage |

### 5. Storage and ownership capabilities

Evaluate standardized capabilities covering:

- Direct ownership.
- Immutable and exclusive mutable borrowing.
- Caller-provided output storage.
- In-place construction.
- In-place transformation.
- Buffer reservation.
- Loaned buffer acquisition.
- Explicit commit and abort.
- Automatic recycling through RAII.
- Immutable snapshot publication.
- Lightweight buffer handles.
- Scoped parallel borrowing.
- Variable-length payload storage.
- Batch allocation and consumption.

Components should declare supported capabilities and constraints without depending on specific allocation implementations.

### 6. Single-threaded execution

Prioritize:

- Direct ownership.
- Exclusive mutable access.
- Preallocated and reusable storage.
- Allocation-free steady-state processing where practical.
- Scratch-space reuse across non-overlapping computations.
- Elimination of unnecessary intermediate materialization.

Avoid introducing synchronization, reference counting, dynamic dispatch or generalized pool management where ordinary storage is sufficient.

### 7. Partitioned execution

Investigate:

- Worker-local allocation and recycling.
- Explicit ownership transfer across worker boundaries.
- Preallocated communication slots.
- Loaned buffers with bounded outstanding capacity.
- Immutable publication for multiple readers.
- Cache-line alignment and false-sharing avoidance.
- NUMA-aware allocation and worker placement.
- Cross-worker buffer return mechanisms.
- Buffer lifetime management during asynchronous computation.

Prefer retaining large payloads in reusable storage and transferring lightweight descriptors where empirically beneficial.

### 8. Static memory planning

Investigate whether Builder can resolve memory requirements during static composition.

Potential component declarations:

- Minimum and maximum storage requirements.
- Fixed and variable payload sizes.
- Required alignment.
- Scratch-space requirements.
- Maximum concurrent observations.
- Maximum outstanding buffer loans.
- Storage lifetime and reuse boundaries.
- Initialization requirements.
- Worker locality and transferability.

Potential Builder responsibilities:

- Determine compatible storage implementations.
- Generate concrete typed storage.
- Allocate required capacity during initialization.
- Reuse scratch space where lifetimes provably do not overlap.
- Identify incompatible storage and ownership requirements.
- Estimate and report instance memory requirements.
- Exclude unused memory infrastructure.

Do not infer memory reuse safety from pipeline ordering alone. Account for outstanding references, asynchronous operations, retained state and concurrent workers.

### 9. Configuration and optimization candidates

- Buffer capacity.
- Pool size.
- Allocation granularity.
- Payload-size classes.
- Memory alignment.
- Storage layout.
- Allocation and initialization strategy.
- Recycling strategy.
- Maximum outstanding loans.
- Batch size.
- Payload-size crossover thresholds.
- Worker-local versus shared allocation.
- Cache and NUMA placement.
- Eager versus lazy initialization.

Keep configuration availability independent of optimization search spaces.

### 10. Correctness and conformance

Verify applicable guarantees:

- Valid initialization before publication.
- Exclusive mutable access.
- Borrowed reference lifetime correctness.
- Prevention of premature buffer recycling.
- Prevention of stale handle reuse.
- Safe handling of partial initialization.
- Correct destruction and resource release.
- Explicit capacity exhaustion behaviour.
- Cancellation and failure recovery.
- Shutdown with outstanding buffer loans.
- Compatibility with execution profiles.
- Preservation of payload and financial semantics.

Unsafe implementations require documented safety invariants and dedicated verification.

### 11. Benchmarking

Compare storage strategies against ordinary directly owned Rust implementations.

Measure:

- Allocation and deallocation frequency.
- Bytes allocated and copied per observation.
- Peak and steady-state memory consumption.
- Buffer acquisition and recycling latency.
- Cache misses and cache-coherence traffic.
- Cross-core data movement.
- Memory bandwidth.
- Throughput.
- p50, p95, p99 and p99.9 latency.
- Behaviour under burst loads and capacity exhaustion.
- Complete instance performance.

Include representative workloads for small trades, variable-length depth updates, large snapshots, feature vectors and numerical computation.

Establish empirical crossover points between copying, borrowing, ownership transfer and loaned storage.

Do not assume zero-copy, pooling or custom allocation universally improves performance.

### 12. Reference implementations

Investigate independently:

- [Copper — preallocated processing records](https://github.com/copper-project/copper-rs/blob/master/core/cu29_runtime/src/copperlist.rs)
- [Copper — memory pools](https://github.com/copper-project/copper-rs/blob/master/core/cu29_runtime/src/pool.rs)
- [Wingfoil — pooled channels](https://github.com/wingfoil-io/wingfoil/tree/main/crates/wingfoil/examples/core/pooled_channel)
- [Disruptor-rs — preallocated ring buffers](https://github.com/nicholassm/disruptor-rs)
- [rtrb — bounded SPSC communication](https://github.com/mgeier/rtrb)
- [iceoryx2 — loaned shared-memory buffers](https://github.com/eclipse-iceoryx/iceoryx2)
- [Aeron — publication buffer claims](https://github.com/aeron-io/aeron)
- [Zenoh — configurable shared-memory providers](https://github.com/eclipse-zenoh/zenoh)

Evaluate reusable techniques independently of full-library adoption.

### 13. Scope and implementation priority

Conduct a dedicated buffer management and memory ownership review before finalizing component input/output contracts, communication infrastructure and Builder memory planning.

Prioritize:

1. Direct ownership and reusable local storage.
2. Caller-provided output storage and in-place construction.
3. Worker-local allocation and scratch-space reuse.
4. Cross-worker ownership transfer and loaned buffers.
5. Static memory planning.
6. Optional cross-process shared-memory publication.

Preserve simple implementations for components that do not benefit from specialized storage.

Do not introduce a mandatory universal allocator, centralized runtime memory manager, additional execution profiles or mandatory IPC infrastructure.

Defer implementation selection and downstream modifications until the dedicated architectural review establishes concrete requirements and measurable benefits.


## WS — FutureSDR-inspired buffer and computational optimizations

**Status:** Candidate performance optimizations. Investigate during Buffer Management and Spectra reviews.

**Reference:** [FutureSDR](https://github.com/FutureSDR/FutureSDR)

### 1. Double-mapped circular buffers

Evaluate [vmcircbuffer](https://crates.io/crates/vmcircbuffer) as an alternative circular buffer implementation.

Double mapping exposes consecutive virtual memory regions backed by the same physical storage, allowing contiguous access across circular buffer wrap boundaries.

Potential applications:

- Rolling Spectra windows.
- Historical observation buffers.
- WebSocket reception and parsing.
- Batched trade processing.
- SIMD-oriented numerical computation.
- Inter-worker communication.
- Feature history storage.

Evaluate page alignment, TLB pressure, initialization overhead, memory footprint and platform compatibility.

Benchmark against ordinary circular buffers, split-slice processing and explicitly copied contiguous windows.

Do not assume advantages for incremental calculations requiring only individual observations.

### 2. Direct buffer-to-buffer computation

Support computational interfaces operating on borrowed input and caller-provided output storage.

Illustrative interface:

    fn process(input: &[Trade], output: &mut [Feature]) -> usize

Potential benefits:

- Elimination of intermediate collections.
- Reduced allocation and copying.
- Contiguous memory access.
- Compiler vectorization opportunities.
- Reusable output storage.
- Efficient batch processing.

Preserve direct scalar invocation where more appropriate.

### 3. Typed buffer capabilities

Investigate specialized SDK interfaces for:

- Buffer readers and writers.
- Borrowed CPU-accessible slices.
- In-place computation.
- Explicit consumption and publication counts.
- Worker-local storage.
- Transferable cross-worker storage.
- Future hardware-accelerated storage.

Allow compatible buffer implementations to be selected independently of computational algorithms through static specialization.

Avoid universal buffer abstractions that introduce unnecessary overhead.

### 4. Processing granularity

Allow applicable components to declare:

- Minimum required input observations.
- Minimum required output capacity.
- Preferred batch size.
- Maximum supported batch size.
- Alignment requirements.
- Partial-batch processing support.
- In-place processing compatibility.

Distinguish mandatory algorithmic requirements from performance preferences.

Evaluate scalar, batched and SIMD processing independently.

Avoid introducing implicit waiting latency or changing event-processing semantics through automatic batching.

### 5. Execution locality

Investigate worker-local buffer endpoints and separately transferable connection handles.

Preserve:

- Direct ownership.
- Worker-local non-`Send` components where compatible.
- Explicit cross-worker communication boundaries.
- Synchronization only where required.

### 6. Benchmarking

Measure:

- Scalar versus batched processing.
- Ordinary versus double-mapped circular buffers.
- In-place versus out-of-place computation.
- Contiguous versus fragmented memory access.
- SIMD vectorization.
- Allocation and copying overhead.
- Cache and TLB behaviour.
- Throughput and tail latency.
- Complete instance performance.

Include representative rolling-window sizes, event frequencies, payload sizes and burst patterns.

### 7. References

- [FutureSDR stream buffer architecture](https://github.com/FutureSDR/FutureSDR/blob/main/book/src/stream_buffers.md)
- [Circular buffer implementation](https://github.com/FutureSDR/FutureSDR/blob/main/src/runtime/buffer/circular.rs)
- [Buffer interfaces](https://github.com/FutureSDR/FutureSDR/blob/main/src/runtime/buffer/mod.rs)
- [Generic computational block](https://github.com/FutureSDR/FutureSDR/blob/main/src/blocks/apply.rs)
- [Scheduler architecture](https://github.com/FutureSDR/FutureSDR/tree/main/src/runtime/scheduler)
- [vmcircbuffer](https://crates.io/crates/vmcircbuffer)

### 8. Scope

Prioritize double-mapped circular buffers, direct buffer-to-buffer computation and configurable processing granularity.

Evaluate techniques independently of FutureSDR adoption.

Preserve existing execution profiles and component ownership principles.

Defer implementation, dependency adoption and downstream modifications until dedicated performance investigations establish measurable benefits.


## WS — FutureSDR-inspired component development framework

**Status:** High-priority architectural reference.

**Primary reference:** [FutureSDR](https://github.com/FutureSDR/FutureSDR)

Investigate and adapt FutureSDR's component development patterns for the Workshop SDK, scaffolding, conformance, benchmarking and execution infrastructure.

Preserve MarketForge's static composition, constrained financial pipeline and performance-oriented execution model.

### 1. Architectural references

| FutureSDR concept | MarketForge application | Priority |
|---|---|---|
| `#[derive(Block)]` | Automatic component integration | Very high |
| `Kernel` | Component lifecycle contracts | Very high |
| `Mocker` | Independent component testing harness | Very high |
| Stream ports | High-frequency data interfaces | Very high |
| Message ports | Independent control interfaces | Very high |
| Buffer traits | Interchangeable storage implementations | High |
| Local domains | Worker-local ownership and execution | High |
| `WorkIo` | Optional scheduling feedback | Investigate |
| `ThreadSafeConnect` | Cross-worker connection establishment | Investigate |

### 2. Procedural component macros

Investigate SDK-provided procedural macros for automatic component integration.

Illustrative syntax:

    #[derive(Component)]
    #[component(
        domain = "spectra",
        family = "order-flow"
    )]
    pub struct TradeImbalance {
        #[input]
        trades: Input<Trade>,

        #[output]
        imbalance: Output<f64>,

        #[parameter]
        window: usize,

        buy_volume: f64,
        sell_volume: f64,
    }

Potential generated facilities:

- Typed component descriptors.
- Input and output contract declarations.
- Configuration introspection.
- Parameter metadata.
- Compatibility descriptors.
- Lifecycle integration.
- Builder integration interfaces.
- Testing adapters.
- Development-time discovery metadata.

Prefer compile-time generation and static specialization.

Avoid introducing mandatory runtime reflection, dynamic dispatch or unnecessary allocation.

### 3. Metadata ownership

Reevaluate the division of responsibilities between Rust definitions, procedural macros and `component.toml`.

| Source | Responsibility |
|---|---|
| `Cargo.toml` | Package identity, dependencies, compilation features |
| Rust definitions | Executable semantics, typed interfaces and configuration |
| Procedural macros | Generated integration facilities and technical descriptors |
| `component.toml` | Discovery, classification, presentation and documentation references |
| Registry | Persistent registration and verification evidence |

Minimize manually duplicated metadata.

Investigate exporting generated technical descriptors for offline inspection without requiring compilation, component execution or database connectivity during discovery.

Validate consistency between generated descriptors and authoritative definitions.

### 4. Component lifecycle

Establish standardized lifecycle capabilities.

| Method | Responsibility | Applicability |
|---|---|---|
| `initialize()` | Resource initialization | Where required |
| `restore()` | Restore previously established state | Optional |
| `process()` | Computational behaviour | Processing components |
| `flush()` | Complete pending operations | Where required |
| `reset()` | Reset internal state | Optional |
| `shutdown()` | Controlled resource release | Where required |

Support specialized lifecycle contracts for different component families.

Preserve ordinary synchronous functions and direct invocation for simple computational components.

Do not require every component to implement a universal asynchronous processing interface.

### 5. Data plane and control plane

Distinguish high-frequency computational observations from administrative and lifecycle messages.

| Data plane | Control plane |
|---|---|
| Market observations | Connection commands |
| Trades | Subscription changes |
| Depth updates | Recovery requests |
| Order book observations | State reset |
| Feature vectors | Configuration updates |
| Predictions | Shutdown notifications |

Establish independently typed interfaces where applicable.

- Preserve optimized data-plane processing.
- Avoid inserting administrative messages into hot-path representations unnecessarily.
- Define control-message ordering and interaction with computational state.
- Preserve exclusive state ownership.
- Support components without control interfaces.
- Avoid requiring independent channels where direct invocation suffices.

Control-plane support must not introduce unrestricted logical pipeline branching.

### 6. Standardized component testing harness

Introduce an SDK-provided component harness inspired by FutureSDR's `Mocker`.

Enable independent component execution without constructing a complete static instance or connecting to external services.

Illustrative usage:

    let mut harness = Harness::new(MyParser::default());

    harness.input(valid_trade_fixture());
    harness.run();

    assert_eq!(
        harness.output(),
        expected_trade()
    );

Support applicable capabilities:

- Typed input injection.
- Output capture and inspection.
- State inspection.
- Configuration injection.
- Initialization and shutdown.
- Repeated processing.
- Controlled buffer capacities.
- Deterministic clocks.
- Control-message injection.
- Failure injection.
- Recovery scenarios.
- Recorded observation replay.
- Allocation measurement.
- Isolated microbenchmarking.

Use the same authoritative computational implementation during harness execution and production composition.

Keep development-only infrastructure outside production execution.

### 7. Integration with Workshop Conformance and Benchmarking

Separate responsibilities between the execution harness and family-specific verification infrastructure.

| Facility | Responsibility |
|---|---|
| SDK harness | Controlled component execution |
| Family conformance | Required contractual behaviour |
| Capability conformance | Optional declared capability verification |
| Shared benchmarks | Comparable workloads and measurement definitions |
| Implementation tests | Algorithm-specific correctness |
| Implementation benchmarks | Specialized performance investigations |

Reuse the standardized harness wherever appropriate.

Allow component authors to define additional fixtures, assertions, workloads and measurement scenarios.

Preserve independent verification of correctness, compatibility and performance.

### 8. Buffer abstraction

Investigate specialized storage interfaces inspired by FutureSDR.

- Typed buffer readers and writers.
- Borrowed input slices.
- Caller-provided output storage.
- In-place transformation.
- Explicit consumption and publication counts.
- Configurable minimum buffer requirements.
- Custom buffer implementations.
- Worker-local storage.
- Cross-worker connection capabilities.
- Future hardware-accelerated storage.

Allow default buffer implementations for ordinary usage and specialized implementations for advanced composition.

Prefer generic specialization where appropriate.

Avoid forcing buffer abstractions onto direct computational interfaces that do not benefit from them.

Coordinate this investigation with the dedicated Buffer Management review.

### 9. Execution locality

Preserve support for worker-local components and non-`Send` state where execution topology permits.

Investigate independently transferable connection handles that establish communication between worker-local endpoints.

Avoid universal `Send` and `Sync` requirements.

Require appropriate thread-safety guarantees only at actual ownership transfer and shared-access boundaries.

### 10. Optional scheduling feedback

Investigate a lightweight scheduling interface for components requiring explicit runtime interaction.

Potential signals:

- Processing completed.
- Additional work immediately available.
- Awaiting input.
- Awaiting output capacity.
- Awaiting external completion.
- Pending flush.
- Recovery required.

Restrict scheduling feedback to applicable components.

Preserve direct invocation for ordinary synchronous computational stages.

### 11. CLI scaffolding integration

Integrate the component development framework into Workshop scaffolding.

Generated component crates should include applicable:

- Component declarations and derive macros.
- Typed input and output definitions.
- Configuration definitions.
- Lifecycle implementation templates.
- Compatible default storage interfaces.
- Standardized testing harness integration.
- Mandatory family conformance entry points.
- Shared benchmark entry points.
- Implementation-specific test templates.
- Documentation and manifest templates.

Support minimal, standard and extended scaffolding without removing mandatory contractual verification.

Component authors should primarily implement domain-specific computational behaviour.

### 12. Performance constraints

Evaluate generated infrastructure against equivalent handwritten Rust implementations.

Verify:

- Static dispatch.
- Compiler inlining opportunities.
- Allocation behaviour.
- Intermediate copying.
- Generated code size.
- Compilation time.
- Runtime scheduling overhead.
- End-to-end processing latency.

Do not assume procedural macros or generic abstractions automatically provide zero-cost execution.

### 13. References

- [FutureSDR repository](https://github.com/FutureSDR/FutureSDR)
- [Custom block development](https://github.com/FutureSDR/FutureSDR/blob/main/book/src/custom_blocks.md)
- [Block composition](https://github.com/FutureSDR/FutureSDR/blob/main/book/src/block.md)
- [Kernel lifecycle](https://github.com/FutureSDR/FutureSDR/blob/main/src/runtime/kernel.rs)
- [Developer interfaces](https://github.com/FutureSDR/FutureSDR/blob/main/src/runtime/dev.rs)
- [Generic Apply component](https://github.com/FutureSDR/FutureSDR/blob/main/src/blocks/apply.rs)
- [Mocker documentation](https://github.com/FutureSDR/FutureSDR/blob/main/book/src/mocker.md)
- [Mocker implementation](https://github.com/FutureSDR/FutureSDR/blob/main/src/runtime/mocker.rs)
- [Stream buffer architecture](https://github.com/FutureSDR/FutureSDR/blob/main/book/src/stream_buffers.md)
- [Scheduler architecture](https://github.com/FutureSDR/FutureSDR/tree/main/src/runtime/scheduler)

### 14. Scope and adoption

Treat FutureSDR as a primary architectural reference for Workshop development infrastructure.

Investigate reusable design patterns independently of adopting its runtime or dependencies.

Review applicable licensing requirements before directly reusing upstream source code.

Preserve MarketForge-specific architectural decisions:

- Constrained financial processing topology.
- Static Rust application generation.
- Direct invocation wherever possible.
- Explicit execution profiles.
- Component implementations and variants.
- Family-specific conformance.
- Configuration-driven composition.
- Reproducible benchmarking.
- Automated empirical optimization.

Prioritize procedural component macros, standardized testing infrastructure, lifecycle contracts and separation of data and control interfaces.

Reconcile these decisions with existing Workshop component architecture notes before implementation.

Do not perform repository-wide migrations, downstream refactoring or speculative runtime redesign as part of this review.
