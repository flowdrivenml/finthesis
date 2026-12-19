## WS-02 — Name the WebSocket implementation distinctly

**Observed:** `marketforge-websocket` is both the crate name and the implementation ID for the Tokio + Tungstenite backend. The Registry family is `websocket` and the contract is `websocket.transport`. The current name reads like the name of the whole capability.

**Proposed change:** Use **WebSocket transport** as the user-facing category and **Tokio + Tungstenite** as the built-in implementation label. Keep the family and contract identifiers stable. Decide separately whether to rename the Rust crate. Any change to the registered implementation ID needs to account for existing bindings, saved plans, and evidence references.

**Acceptance:** Workshop and Builder show the transport category and concrete implementation separately. A future user-provided backend can appear under the same family with its own name.


## WS-03 — Validate component scaffolding with a second WebSocket transport

**Depends on:** WS-01 (component scaffolding). Registry design is deferred.

Use a user-owned **Compio + Tungstenite** transport as the first real consumer of the WebSocket scaffold. Generate the crate outside MarketForge core, then implement the `websocket.transport` SDK contract using `compio::ws`. Keep the existing Tokio + Tungstenite implementation as the reference.
| Compio | `event_interval`, `local_queue_size`, `sync_queue_size`, `capacity`, `cqsize`, `thread_pool_limit`, `sqpoll_idle`, `sqpoll_cpu`, `single_issuer`, `coop_taskrun`, `taskrun_flag`, `defer_taskrun` |



### Acceptance

- The scaffold gives the author a buildable starting point with the SDK dependency and an entry point for shared contract tests.
- The completed adapter passes the applicable WebSocket Conformance cases on loopback. Check handshake, ordered messages, frame and buffer limits, backpressure, receive cancellation, uncertain send outcomes, and bounded close.
- Run a small standalone Compio client against the same controlled peer used for the Tokio reference. Record any contract requirement that needs adapter-specific handling or cannot be expressed by the current SDK.
- Record what the scaffold generated, what the author had to write, and where the workflow was unclear.

This first pass proves that a user can scaffold and validate their own transport. Selecting it in Builder and running a generated Live instance under Compio are follow-up work. Passing the contract tests establishes behavior, with performance still unmeasured.


## WS-04 — Expose the full WebSocket transport and runtime configuration

**Priority:** High  
**Reference:** `.agents/design/live/networking/websocket-transport.md` §§7.1–7.6  
**Baseline:** `8b12d6a0`

Make every parameter below explicit in the configuration model. Each applicable parameter must be settable through the generated Live instance configuration and applied by its owning transport or runtime. Preserve existing defaults when users omit settings. Where a parameter is unavailable for the selected backend, runtime flavor, platform, kernel, or build, explain why and reject explicit requests rather than silently ignoring them.

Configuration coverage is independent of optimization. A study separately declares which parameters it varies and which values it tries. A parameter does not need to be an optimization candidate to be exposed.

| Configuration group | Required parameters |
|---|---|
| TCP | `nodelay`, `recv_buffer_bytes`, `send_buffer_bytes`, `keepalive`, `keepalive_idle`, `keepalive_interval`, `keepalive_retries`, `connect_timeout`, `local_address`, `tcp_quickack`, `tcp_busy_poll` |
| TLS | `tls_provider`, `tls_session_resumption`, `handshake_timeout` |
| WebSocket | `read_buffer_size`, `write_buffer_size`, `max_write_buffer_size`, `max_message_size`, `max_frame_size`, `flush_policy`, `compression`, `write_timeout`, `close_timeout` |
| Tokio | `runtime_flavor`, `worker_threads`, `event_interval`, `global_queue_interval`, `max_io_events_per_tick`, `max_io_events_per_busy_tick`, `max_blocking_threads`, `disable_lifo_slot` |

Retain the existing `read_timeout`, `max_read_ahead`, and TLS trust-root configuration. Map `max_write_bytes`, `max_message_bytes`, and `max_frame_bytes` explicitly to their corresponding design settings. Keep the write buffering threshold distinct from the pending-write cap.

### Acceptance

- TCP, TLS, and WebSocket settings belong to the transport. Scheduler and driver settings belong to the runtime instance. Tokio and Compio expose their own applicable settings without requiring equivalent knobs on both.
- Validate dependencies and combinations before starting the runtime or connecting. Distinguish settings applied at startup from those requiring build specialization. Ordinary operational changes do not require recompilation.
- Builder and Live carry the selected settings through to the actual transport or runtime. Receipts record requested values, effective values where observable, and the actual I/O driver. Values passed to a library are labeled separately from independently verified effective values.
- Certificate and endpoint identity validation remain mandatory. Frame, message, and buffer limits retain their resource bounds. Advanced `io_uring` modes are opt-in.
- No parameter in the inventory disappears merely because it is outside an optimization study. Compio parameters become operational when the Compio backend is implemented. Until then, explicit Compio settings are rejected with a clear reason.
