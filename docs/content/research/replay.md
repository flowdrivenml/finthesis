# Replay a local financial workload

This experimental example runs two local fixtures retained under `engine/src/research/` after the project split. Spectra aggregates a supplied trade stream into bars. The paper fixture simulates a single spot order against supplied observations. The examples establish the behavior of these two workloads only. General strategy backtesting remains a [research goal](https://github.com/flowdrivenml/finthesis/blob/main/ROADMAP.md).

Both accept one bounded JSON request, read no credentials and
have no route to a venue. Run from a FinThesis checkout with a populated
Cargo cache. Install each engine once outside your trial loop.

```bash
ft engine build spectra --offline --jobs 1
ft engine build paper --offline --jobs 1
ft engine status
```

The default historical targets are unchanged. Forge verifies the installed
executable checksum before each invocation. Rebuild that target if the
checksum no longer matches.

## Check exact bar units

Save this as `ticks.json`. The two individual trades have prices 0.10 and
0.11 in quote units and quantities 0.003 and 0.002 in base units.

```json
{
  "version": 1,
  "stream": "example:spot:BTCUSD",
  "price_scale": 2,
  "quantity_scale": 3,
  "sampling": "ticks",
  "threshold": 2,
  "trades": [
    {"time_ns": 1, "price": 10, "quantity": 3, "side": "buy"},
    {"time_ns": 2, "price": 11, "quantity": 2, "side": "sell"}
  ]
}
```

```bash
ft --json research replay spectra ticks.json
```

The bar becomes available at 2 ns. Volume is 5, signed delta is 1 and
notional is 52 at the combined scale of 5. Incomplete bars are reported
separately. Keep the executable and canonical input SHA-256 values with
the report. They identify this computation, independently of any
registered experiment.
Forge checks that completed bars close on the first threshold crossing,
including temporary imbalances that later reverse. A time bar covers a
right-closed interval and becomes available on the first observation in
a later interval. Every trade must appear once in order, including any
partial tail. Paper receipts must reconcile each child order, fill,
withdrawal, reservation, fee and final state with the input events.
An unresolved placement retains its reservation and cannot receive fills. A successful exit cannot override invalid source units, event clocks or
overflowing deadlines. An unexpected child exit or signal is a failed
workload.

For a [selected historical stream](notebooks.md), use a normalized or
merged selection on the event clock. Verify from the source contract
that each record is one execution with a known aggressor side. Do not
substitute grouped trades. Choose exact scales for the instrument.

```python
from forge.features import workloads
from forge.features.trades import individual_trades

request = individual_trades(
    rows, price_scale=2, quantity_scale=3, sampling="ticks", threshold=100
)
receipt = await workloads.run(project.paths, "spectra", request)
```

Here `project` is an open `Research` project and `rows` is the result
of its `select` method. The adapter rejects rounding, missing base
quantities and more than 65,536 trades. The request must fit in 8 MiB.
Narrow the interval if the input or output exceeds the capture limit.

## Inspect a simulated order

```bash
ft --json research replay paper engine/src/research/execution/examples/paper.json
```

The [replay check](https://github.com/flowdrivenml/finthesis/blob/main/forge/tests/integration/cli/test_replay.py) verifies the result. The example buys 10 units for 997 before fees, with a fee numerator of
9,970 in ten-thousandths and zero remaining reservation. Change the
request's `mode` from `replay` to `paper` to drive the same decision code
one observation at a time. Both modes use supplied events and simulated
liquidity. Paper requests are limited to 1 MiB.

In the workspace command palette, select **research replay**, choose the
engine and enter the path. Review the action and inspect the result in
**Run history → Owned**. Cancellation retires the child before releasing the
workspace. Fix rejected inputs and submit again. Running a workload
does not register results or launch an optimization study.
