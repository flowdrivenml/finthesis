# Galata — Architectural and Quantitative Research Reference

Status: Research draft
Priority: High
Reference: https://github.com/sercanatalik

## Overview

Galata is a modular Rust-based algorithmic trading ecosystem covering market data acquisition, quantitative research, portfolio risk, execution, monitoring and operational management.

Retain as an architectural reference throughout MarketForge development. Investigate individual implementations when developing corresponding subsystems.

Preserve MarketForge's static composition, independent executable instances, component-oriented architecture and hardware-aware optimization.

## 1. Spectra — Quantitative Mathematics

Reference: https://github.com/sercanatalik/galata-quant

Investigate:

- Hayashi–Yoshida asynchronous covariance and correlation.
- Cross-exchange lead-lag estimation.
- Order flow imbalance and price impact regression.
- Effective spread, realized spread and adverse selection.
- Amihud illiquidity.
- Realized variance and bipower variation.
- Statistical jump detection.
- Intraday seasonality.
- HAR volatility models.
- GARCH and GJR-GARCH.
- Constant and dynamic conditional correlation.
- Correlation stability and structural change detection.
- Filtered historical simulation.
- Value at Risk and Expected Shortfall.
- Robust statistical estimators.

Implement explicit mathematical failure semantics for insufficient observations, invalid inputs, numerical instability and unsupported estimations.

## 2. Lab — Research-to-Production Promotion

Establish a standardized component promotion workflow:

1. Develop mathematical hypotheses in Jupyter.
2. Implement independent Python reference calculations.
3. Validate against analytical and synthetic cases.
4. Freeze reference datasets and expected outputs.
5. Implement optimized Rust components.
6. Verify numerical equivalence within justified tolerances.
7. Verify batch, incremental and replay equivalence.
8. Expose promoted Rust implementations through Python bindings.

Preserve research provenance, dataset versions, implementation revisions and numerical tolerances.

Investigate statistical research governance, including Deflated Sharpe Ratio (DSR), Probability of Backtest Overfitting (PBO) and preregistered evaluation criteria.

## 3. Engine — Data Integrity

References:

- https://github.com/sercanatalik/galata-datawatch
- https://github.com/sercanatalik/galata-history

Investigate:

- Immutable raw payload preservation.
- Explicit gap events with cause, bounds and provenance.
- Deterministic reconstruction of derived datasets.
- Durable progress tracking without full dataset decoding.
- Historical coverage verification.
- Centralized clock ownership.
- Deterministic replay of adapter behaviour.
- Separation of financial arithmetic from statistical computation.

Ensure existing MarketForge mechanisms are evaluated before introducing additional abstractions.

## 4. Workshop — Portfolio Risk Governance

Investigate coordination between independently deployed trading instances.

- Global exposure allocation.
- Per-instance risk budgets.
- Cross-strategy position aggregation.
- Correlated exposure estimation.
- Shared collateral management.
- Concurrent order reservations.
- Portfolio-wide risk limits.
- Emergency trading restrictions.
- Degraded operation during coordinator unavailability.

Explore preallocated risk budgets that preserve local execution performance while respecting global constraints.

## 5. Execution — Operational State Model

Reference: https://github.com/sercanatalik/galata-controlroom

Maintain independent state domains:

- Process lifecycle.
- Strategy lifecycle.
- Trading permissions.
- Connectivity health.
- Market data validity.
- Account state.
- Position and order state.
- Risk authorization.

Investigate explicit operational commands:

- Enable
- Disable
- Pause
- Resume
- Reduce-only
- Cancel all
- Emergency flatten
- Graceful shutdown
- Reconcile
- Restart
- Rollback

Define deterministic semantics, authorization, idempotency, confirmation requirements and failure handling for each operation.

## 6. Deployment — Independent Supervision

Reference: https://github.com/sercanatalik/galata-watcher

Investigate independent supervision of trading instances.

Monitor:

- Process and component heartbeats.
- Stale market data.
- Connectivity degradation.
- Unexpected order activity.
- Orphaned orders.
- Position discrepancies.
- Margin and liquidation proximity.
- Risk limit violations.
- Resource exhaustion.
- Execution latency degradation.

Supervision must remain operational when the monitored trading instance fails.

## 7. Workspace — Operational Control Room

References:

- https://github.com/sercanatalik/galata-controlroom
- https://github.com/sercanatalik/galata-desk

Investigate unified TUI management of local and remote instances.

- Instance inventory and health.
- Strategy performance.
- Positions and outstanding orders.
- Risk utilization.
- Component diagnostics.
- Configuration management.
- Operational controls.
- Deployment history.
- Alerts and incident timelines.
- Immutable operational audit records.

## 8. Infrastructure — Additional References

### Cereyan

https://github.com/sercanatalik/cereyan

Local-first Python pipeline orchestration backed by Rust.
Investigate durable state machines, scheduling, recovery and experiment orchestration.

### Galata Vault

https://github.com/sercanatalik/galata-vault

Investigate credential isolation, encrypted storage and restricted execution authority.

### Galata MCP

https://github.com/sercanatalik/galata-mcp

Investigate AI-assisted diagnostics, research access and operational inspection with explicit separation of read access and trading authority.

## 9. Architectural Considerations

Preserve MarketForge's independent robot architecture.

Investigate optional shared infrastructure only where justified by:

- Duplicate market data acquisition.
- Exchange rate limits.
- Shared computational workloads.
- Portfolio-wide risk coordination.
- Centralized operational visibility.

Avoid mandatory service dependencies in latency-sensitive execution paths unless required by risk and correctness constraints.

## 10. Review Strategy

Revisit the corresponding Galata repository before designing or extending each subsystem.

For every relevant concept:

1. Identify the problem being solved.
2. Inspect the actual implementation and tests.
3. Compare against existing MarketForge mechanisms.
4. Identify missing capabilities and failure modes.
5. Evaluate performance and architectural compatibility.
6. Adopt independently justified concepts.

Galata is a reference implementation, not a normative specification or mandatory dependency.
