# Workshop and Live verification

## Workshop component verification

Run these offline conformance cases before measuring a workload. Cargo
may need to fetch the locked dependencies on the first build. Network
tests create bounded local peers and ephemeral TLS identities.

```bash
cargo test --locked -p marketforge-websocket -p marketforge-http -p marketforge-exchanges -p marketforge-numerical
cargo bench --locked -p marketforge-websocket --bench loopback
cargo bench --locked -p marketforge-http --bench local
cargo bench --locked -p marketforge-exchanges --bench inventory
cargo bench --locked -p marketforge-numerical --bench decode
```

Check ordering, control frames and bounded read-ahead during WebSocket
writes. Cancelling a pending WebSocket receive preserves partial frames
and pending control replies so the caller can send and resume reading.
Cancelling a pending send closes the connection and leaves delivery
uncertain. HTTP permits one request at a time per handle. A cancelled
exchange discards its leased connection. Inspect `failed_transmission()`
before starting the next operation. Test oversized responses both with and
without a declared length.

Compare like-for-like workloads only. Record the revision, build profile,
runtime, connection count, payload distribution, timing boundaries, sample
count and failures. Separate setup from steady-state transfer and successful
decoding from rejection. Catalog loading measures initialization only.
See [Live component checks](setup.md#live-component-checks) for the combined
test and its evidence limits.

### Protocol and contract verification

Run the following checks from the repository root. They use local peers,
synthetic messages and controlled monotonic deadlines.

```bash
cargo test --locked -p marketforge-subscription -p marketforge-websocket
cargo test --locked -p marketforge-live --features subscription --test subscription
cargo test --locked -p marketforge-live --features heartbeat --test heartbeat
cargo test --locked -p marketforge-live --features subscription,heartbeat --test protocols
cargo test --locked -p marketforge-sdk --test composition
cargo test --locked -p marketforge-declarations -p marketforge-conformance --all-features
cargo test --locked -p marketforge-measurement -p marketforge-benchmarking
```

The compiler checks include an intentionally invalid overlapping borrow.
The combined case distinguishes transport Pong from an application reply
and checks that traffic cannot extend a pending subscription deadline.
A bounded WebSocket write stays pending across acknowledgment expiry.
Subscription tests check exact JSON numbers, borrowed envelopes and SBE
root timestamps and exponents. The JSON tree is a reference implementation.
Synthetic schema fixtures establish no native subscription acceptance.

Use the Forge environment on a clean checkout to run
`python -m workshop.benchmarking.verify_cents`. It verifies a signed
scale-two field before running bounded Criterion samples. The mean and
confidence interval cover a batch of ten fields. The default command
requires no database. Keep the printed manifest and its raw Criterion
files together. Use `--artifacts DIR` outside the checkout to choose their
location. The manifest identifies verification and benchmark builds
separately and binds the measurement to its verified case.
Optional testing-only evidence storage is described
in `workshop/benchmarking/README.md`. Measurements apply only to the
recorded workload, build, configuration and host.

## Depth and fixture checks

Run these checks offline. Depth tests compare supported behavior with
Shared and independently calculated states. The Live case consumes a
bounded image without a book storage implementation. Unknown liquidity
outside the image cannot be treated as an empty price level.

```bash
cargo test --locked -p marketforge-sdk --test depth
cargo test --locked -p marketforge-depth -p marketforge-fixtures
cargo test --locked -p marketforge-live --features depth,numerical --test depth
cargo run --locked -p marketforge-fixtures -- list
```

Only explicit acquisition commands contact exchanges. Follow the
[fixture guide](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/fixtures/README.md)
for public route selection, limits and offline replay. Keep the matrix
and original application bytes outside Git. Check transport outcomes,
subscription replies and observed records separately.

## Native decoding and L2 storage

Use the following offline cases to test the selected bindings separately.
They use synthetic inputs by default. The shared book cases check ordered
reads, rejection without partial mutation and exact units. They compare
snapshots and absolute updates with Shared where the contracts agree.

```bash
cargo test --locked -p marketforge-trades -p marketforge-depth-decoding -p marketforge-books
cargo test --locked -p marketforge-live --features trades --test trades
cargo test --locked -p marketforge-live --features decode --test decode
cargo test --locked -p marketforge-live --features books --test books
cargo test --locked -p marketforge-conformance --features books --test books
```

For the original public samples, verify the matrices, records and pinned
schemas using the [trade replay](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/parsing/trades/README.md)
and [depth oracle](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/parsing/depth/README.md).
The following example requires the Binance spot snapshot from the original
capture. Its body SHA-256 is `5eb0b5fc0b59457e696d95703914057b9bddfb35e7b31f789425ccbbf356b1af`.

```bash
export MARKETFORGE_B04_FIXTURES="$HOME/.local/share/marketforge/fixtures"
export MARKETFORGE_B04_DEPTH_RUN="$MARKETFORGE_B04_FIXTURES/b04-19d8a39d"
cargo test --locked -p marketforge-live --features trades,decode --test trades --test decode
cargo run --locked -p marketforge-live --features books,decode --example checked_snapshot -- "$MARKETFORGE_B04_DEPTH_RUN/0105/1.bin"
```

The example checks all 100 levels in aggregate, then applies controlled
synthetic edits. It establishes local storage compatibility only. Stream
synchronization and recovery remain outside these checks. The
[book workloads](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/benchmarking/README.md#book-workloads)
measure validated operations in separate development binaries.

### Normalization, integrity and comparison

Run each optional consumer separately to detect accidental feature dependencies.

```bash
cargo test --locked -p marketforge-live --features normalize --test normalize
cargo test --locked -p marketforge-live --features integrity --test integrity
cargo test --locked -p marketforge-live --features observations --test observations
```

The [trade normalization replay](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/parsing/trades/README.md)
checks exact execution values against captured messages. The
[depth integrity checks](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/integrity/README.md)
separate native sequence evidence from scripted snapshot reconciliation.
[Observation coverage](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/parsing/observations/COVERAGE.md)
distinguishes captured financial fields from accepted subscriptions without data.

Run the [book policy comparison](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/benchmarking/README.md#comparing-book-policies)
only after builds, tests and fixture acquisition finish. Retain the tested checkout,
build environment and external run manifests for replay.

### Typed Live trades and depth recovery

Run the executable and component checks against local peers. The same
aggregate arrives twice in `trade_consumers`. With admission enabled the
consumer suppresses the second copy. With causal conversion enabled it
checks the quote amount using the execution price. Both options are
independent of the socket and subscription code.

```bash
cargo test --locked -p marketforge-live --features live-trades --test live_trades
for selection in live-trades live-trades,admission live-trades,causal live-trades,admission,causal
do
    cargo test --locked -p marketforge-live --features "$selection" --test trade_consumers
done
cargo test --locked -p marketforge-live --features admission --test admission
cargo test --locked -p marketforge-live --features causal --test causal
cargo test --frozen -p marketforge-trade-recovery
cargo test --frozen -p marketforge-live --features trade-recovery --test trade_recovery
cargo test --locked -p marketforge-live --features recovery --test recovery
```

[Admission](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/admission/README.md)
fences connection generations independently of retained financial identities.
[Conversion](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/conversion/README.md)
checks both event time and when each price became available.

[Offline trade recovery](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/trade-recovery/README.md)
tests pagination, independent historical coverage and atomic delivery
with a synthetic consecutive sequence. Two loopback peers also exercise
one native Binance spot page while WebSocket trades and heartbeats
continue. A matching execution leaves admission suspended because REST
and WebSocket identity equivalence and interval coverage remain unproven.

With the existing B04 archive, run the two opt-in replay tests separately.
They check the pinned index, request and payload integrity, exact trade
fields and recorded receipts. The historical body travels unchanged
through loopback with a fresh receipt time. The tests reject substituted
or corrupted inputs and make no external requests.

```bash
export MARKETFORGE_B04_FIXTURES="$HOME/.local/share/marketforge/fixtures"
cargo test --frozen -p marketforge-trade-recovery --test native_replay -- --ignored
```

[Depth recovery](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/recovery/README.md)
restores current book authority within the reconciled coverage. Gaps in the
observation history remain. The scripted peers establish local behavior.
Separate captures of snapshots and updates cannot prove a native bridge.

### Ordering and operational measurements

Run these checks with local peers. The trade test compares the same
two-row messages with diagnostics disabled and enabled. A tie in the
exchange timestamp exercises source ranking while each message keeps
its original availability. The depth test observes recovery and passes
complete publications to the ordering component.

```bash
cargo test --locked -p marketforge-live --features live-depth --test live_depth
cargo test --locked -p marketforge-live --features ordering,live-trades,decode,causal --test ordering
cargo test --locked -p marketforge-live --features ordering,diagnostics,live-trades --test live_trades
cargo test --locked -p marketforge-live --features ordering,diagnostics,live-depth --test live_depth
cargo test --locked -p marketforge-ordering -p marketforge-observability --all-features
```

[Ordering](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/ordering/README.md)
can wait for every source or release under a bounded policy. A silent
source can resume with older events. Check the selected policy before
interpreting delivery order as chronology.
[Diagnostics](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/observability/README.md)
are independent of required receipt metadata and protocol deadlines.
Run [overhead measurements](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/benchmarking/observe/README.md)
separately from builds and other tests. On Linux x86-64, run the inspection
first. Keep the allocation test separate from the timed workload.

```bash
bash workshop/benchmarking/observe/inspect.sh
cargo test --locked --release -p marketforge-benchmarking --test observability -- --nocapture
cargo bench --locked -p marketforge-benchmarking --bench observability
```

### Direct trade consumption

Run the two-row JSON and SBE workload against a local peer. The test
checks complete batch delivery and turnover with a thread-local consumer.
The release example measures completion from scheduled arrival. Run it
separately from compilation and other workloads.

```bash
cargo test --locked --release -p marketforge-live --features live-trades --example trade_topology -- --nocapture
cargo build --locked --release -p marketforge-live --features live-trades --example trade_topology
target/release/examples/trade_topology
```

See the [workload definition](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/benchmarking/README.md)
for offered rates, warm-up and interpretation. The synthetic venue runs
on its own thread. The consumer executes inline.

### Trade plan compatibility

The [Builder example](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/builder/README.md)
uses the same preflight as the diagnostic trade session. Run
`python -m pytest -c forge/pyproject.toml workshop/builder -m 'not database'`
to check plans offline. Run the database selection with the guarded
[Registry setup](#workshop-registry). A verified feed selection covers
the exact catalog checks only. The composition remains experimental.

The Builder tests also compile generated trade sessions with the local Cargo
cache and compare their output with handwritten sessions on loopback peers.
Allow time for a release build on the first run. The database test reuses
a compiled executable while changing the evidence for its selection.
It checks that a missing suite or a conflicting result prevents admission
under a mandatory proof requirement.

### Generated depth sessions

Run `python -m pytest -c forge/pyproject.toml workshop/builder/test_depth.py`
for loopback depth generation. The handwritten CLI uses fixed-point
BTree storage. Generated sessions can also select dense and sorted-vector
books, independent tick fields and direct or indexed queries. Observation
feeds deliver validated rows without reconstructing a book. A recovery
test holds the HTTP snapshot open until the WebSocket peer receives a Pong.

With the [Registry setup](#workshop-registry), run
`python -m pytest -c forge/pyproject.toml workshop/builder -m database`
to check trade and depth evidence on fresh and cached builds. An exact
current failure vetoes the selection even before registration.

### Book analytics

Run the [analytics tests](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/book-analytics/README.md)
and the Live depth tests together to check replacement and recovery.
A partial range can have a known subtotal while liquidity beyond the
published coverage remains unknown. Compare direct and indexed results
at the same publication and include index maintenance in timed comparisons.

```bash
cargo test --locked -p marketforge-book-analytics --all-features
cargo test --locked -p marketforge-live --features live-depth --test live_depth
```

### Simulated execution

These checks use synthetic inputs and local peers. They require no
exchange keys. Exercise [authenticated connectivity](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/connectivity/auth/README.md)
separately from [financial contracts](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/components/execution/README.md)
before checking their composition.

```bash
cargo test --locked -p marketforge-auth --features http
cargo test --locked -p marketforge-auth --features websocket
cargo test --locked -p marketforge-execution
cargo test --locked -p marketforge-auth --features orders,http,websocket
cargo test --locked -p marketforge-conformance --features http --test execution
```

The combined test uses a scripted [Bybit wallet update](https://bybit-exchange.github.io/docs/v5/websocket/private/wallet).
It checks the account, simulated environment and connection generation.
A separate local peer drops an HTTP response after reading the request.
The resulting uncertainty supplies no evidence of acceptance or rejection.
The `orders` tests use local peers to inspect simulated submissions,
amendments and cancellations. They check shared quota windows and per-item replies.
The lifecycle tests reserve item identities before dispatch, retain uncertainty
across reconnects and reconcile order status separately from identified
fills and fees. These tests use explicitly scoped synthetic history.
An unresolved response requires independent review
before any further action. No requests go to exchanges.
Exchange authentication, listing availability and
account permissions remain unverified.

## Workshop Registry

Use the Forge environment from the repository root. The first check
discovers typed declarations without PostgreSQL. The second requires
the verified testing database with core migration 0027 installed.

```bash
python -m pytest -c forge/pyproject.toml workshop/registry -m 'not database'
python -m pytest -c forge/pyproject.toml workshop/registry -m database
```

The [Registry guide](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/workshop/registry/README.md)
explains immutable implementation revisions, configuration snapshots
and evidence links. Eligibility requires complete, consistent evidence
for the requested scope. The historical signed cents example verifies
one requirement and cannot promote the full numerical contract.
