# Workshop and Live setup

## Workshop SDK

The dependency-free `marketforge-sdk` library at `workshop/sdk/` defines
`websocket::WebSocket`, `http::HttpTransport` and `numerical::DecodeNumber`.
Rust consumers can import `marketforge_sdk` through a path dependency.
Select a concrete implementation when composing each instance. The SDK
does not own an executor, message queue or exchange protocol.

Verify the isolated build and inspect the dependencies from the repository root.

```bash
cargo build --locked -p marketforge-sdk --no-default-features
cargo tree --locked -p marketforge-sdk --edges normal,build,features
```

## Standalone Live startup

The `marketforge-live` package under `engine/src/live/` builds independently
of Engine and the archived prototype. With default features it prints
`MarketForge Live: offline startup complete` and exits successfully.
It takes no configuration, credentials or runtime services. It does not
connect to exchanges or exercise a Workshop component pipeline.

```bash
cargo build --locked -p marketforge-live
./target/debug/marketforge-live
uv run --project forge --locked --group dev python -m pytest scripts/engine/testing/test_live_startup.py
```

The test builds in a temporary directory, copies just the executable to
an empty directory and checks its output and exit status with a five-second timeout.

## Live component checks

The `live-trades` feature enables the [current trade path](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/engine/src/live/README.md). It binds the instrument revision and numerical settings per subscription.
The [loopback checks](testing.md#typed-live-trades-and-depth-recovery) exercise
that path without exchange access. Admission and reference selection are
optional consumers. The independent [depth path](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/engine/src/live/DEPTH.md)
combines depth integrity, recovery and a selected book store.
Run these commands from the repository root after installing the Rust toolchain.
The TLS builds use rustls with AWS-LC and need a native C toolchain.

| Feature | Workshop package | What the Live check exercises |
|---|---|---|
| `websocket` | `marketforge-websocket` | Two independent connections on a shared Tokio runtime |
| `http` | `marketforge-http` | An HTTP/1.1 request and response with a local peer |
| `exchanges` | `marketforge-exchanges` | Offline endpoint and feed selection |
| `numerical` | `marketforge-numerical` | Exact decimal, fixed-point and tick decoding for independent fields |
| `depth,numerical` | `marketforge-depth` | Borrowed L2 snapshot, instrument context and bounded coverage |
| `trades` | `marketforge-trades` | Native public trades with independently selected numerical fields |
| `decode` | `marketforge-depth-decoding` | Native book messages and normalization to typed L2 batches |
| `normalize` | `marketforge-trades` with `normalize` | Typed execution fields and exact quantity selection |
| `integrity` | `marketforge-integrity` | Generation-bound depth updates and invalidation |
| `observations` | `marketforge-observations` | Independent public observations without L2 storage |
| `books` | `marketforge-books` | Static substitution of tree, dense and sorted-vector stores |
| `live-trades` | WebSocket, subscription, heartbeat and normalized trades | Dedicated and multiplexed typed delivery |
| `admission` | `marketforge-admission` | Trade and liquidation identity and ordering checks |
| `causal` | `marketforge-conversion` with `causal` | Execution price and reference selection at a decision boundary |
| `trade-recovery` | `marketforge-trade-recovery` | Loopback trade history and suspension when the REST and WebSocket join is unproven |
| `recovery` | `marketforge-recovery` | REST snapshot reconciliation with buffered depth updates |
| `live-depth-ws` | WebSocket, subscription, heartbeat, depth decoding, integrity and books | Typed WebSocket sessions without HTTP recovery. The depth CLI requires `live-depth`. |
| `live-depth` | WebSocket, subscription, heartbeat, depth decoding, integrity, recovery and books | Complete publications and loss of authority |
| `ordering` | `marketforge-ordering` | Delivery of whole messages across sources |
| `diagnostics` | `marketforge-observability` | Local counters, gauges and health |
| `observability` | `marketforge-observability` with `distribution` | Optional bounded timing distributions for trades |

```bash
cargo test --locked -p marketforge-live --features websocket --test websocket
cargo test --locked -p marketforge-live --features http --test http
cargo test --locked -p marketforge-live --features exchanges --test exchanges
cargo test --locked -p marketforge-live --features numerical --test numerical
cargo test --locked -p marketforge-live --features depth,numerical --test depth
cargo test --locked -p marketforge-live --all-features --tests
```

The `connectivity` test uses Bybit spot paths and two ephemeral loopback
destinations. It releases a pending HTTP response only after Live receives
and decodes a WebSocket price. The test supplies synthetic field values and
metadata. It never uses an exchange address for a connection.

### Transport guarantees

The initial implementations use the caller's Tokio runtime. Configure
runtime scheduling separately from per-connection limits and deadlines.
Both validate server certificates and endpoint identity. Cleartext is
limited to literal loopback addresses. The HTTP client issues one attempt,
preserves non-success statuses and encoded response bytes, and never
follows redirects or decompresses responses automatically.

A failed send with `Transmission::NotSent` excludes delivery of that
payload. With `Transmission::Uncertain`, bytes may have reached the peer.
Do not replay automatically. Successful WebSocket writes establish local
flush only. An HTTP response still requires application-level interpretation.
Use the [testing guide](testing.md#workshop-component-verification) for
cancellation checks, resource bounds and repeatable workloads.

### Evidence and exact values

The catalog describes public candidates for Binance, Bybit, Bitget, OKX
and Gate.io across spot, linear and inverse markets. Exact selection is
experimental. Restricted, ambiguous and unresolved variants are unavailable.
A documented route or a successful loopback test cannot establish native
availability or subscription acceptance. No native support is claimed.

Use independent scales and instrument metadata at field initialization.
For example, `12.35` is exactly 247 ticks of `0.05`, while `12.36` is
inexact and must be rejected. Keep integer results paired with their
original field configuration. Shared remains authoritative for financial
units and canonical Decimal values.

### Subscription and heartbeat policies

Enable `subscription` and `heartbeat` independently or together for
[protocol checks](testing.md#protocol-and-contract-verification). Both
use the WebSocket and exchange components. Bind the catalog profile,
instrument choices and connection limits before opening the connection.
The compiled subscription set can contain one or multiple identities.
One native frame can yield several ordered observations. Keep the
original frame or parsed document alive while using borrowed results.

Track acceptance separately for each subscription. Replace the connection
generation and reset heartbeat state when replacing a socket. Use one
monotonic clock and wake at the earliest applicable deadline, including
during interrupted I/O. Transport Ping/Pong belongs to the WebSocket
component. An exchange may also require text or JSON probes on binary feeds.

Development-only declarations describe effective settings and constraints.
They cannot establish verified guarantees. The default Live executable
requires no declarations, database, test runner or measurement backend.
