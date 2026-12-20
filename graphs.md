Architectural dimensions

| Dimension | Properties |
|---|---|
| Execution profile | Single-thread, partitioned |
| Runtime | Tokio, Compio, blocking, custom executor with overhead removal |
| Component identity | Domain, family, implementation, variant |
| Component necessity | Mandatory, optional, conditional |
| Cardinality | Singleton, multiple instances |
| Representation | Multiple supported canonical representations |
| State ownership | Stateless, exclusively owned, externally provided |
| Communication | Direct invocation, channels, publication |
| Storage | Direct, preallocated, pooled, circular |
| Computational resources | Dedicated worker, optional computational pool |
| Extensibility | Replacement, termination, re-entry |
| Lifecycle | Initialization, processing, recovery, shutdown |
| Interfaces | Data plane, control plane |
| Compatibility | Requirements, capabilities, prerequisites |
| Verification | Conformance, benchmarks, evidence |
| Configuration | Defaults, profiles, specialization, optimization |



Component properties we need to remember

| Property | Responsibility |
|---|---|
| `domain` | Architectural responsibility |
| `family` | Interchangeable component contract |
| `implementation` | Concrete algorithm |
| `variant` | Structural specialization |
| `required` | Mandatory participation |
| `cardinality` | Permitted instance count |
| `inputs` | Accepted input contracts |
| `outputs` | Produced output contracts |
| `representations` | Supported data representations |
| `execution_profiles` | Compatible execution models |
| `state_ownership` | State access and ownership constraints |
| `transferability` | Cross-worker compatibility |
| `buffer_capabilities` | Supported storage mechanisms |
| `termination_point` | Permitted terminal extension |
| `reentry_point` | Permitted downstream re-entry |
| `compute_pool` | Computational offloading eligibility |
| `multiple_consumers` | Fan-out compatibility |
| `publication` | External publication capabilities |
| `lifecycle` | Supported lifecycle operations |
| `requirements` | External prerequisites |
| `capabilities` | Provided functionality |


| ID | Diagram | Responsibility |
|---|---|---|
| D01 | Logical pipeline | General architecture and domain hierarchy |
| D02 | Component anatomy | Internal component structure and properties |
| D03 | Single-thread execution | Multiple streams, direct invocation and ownership |
| D04 | Partitioned execution | Workers, placement, channels and computational pools |
| D05 | Data representation | Native, canonical and specialized representations |
| D06 | Communication and storage | Buffers, ownership transfer and publication |
| D07 | Extension boundaries | Termination, replacement and re-entry |
| D08 | Component lifecycle | Initialization, operation, recovery and shutdown |
