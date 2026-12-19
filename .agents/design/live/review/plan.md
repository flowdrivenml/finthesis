# MarketForge implementation review plan

Baseline: `8b12d6a0633f85fe9da4de80237212306086ad37` on GitHub `main`. Use a targeted local diff when the workstation checkout differs.

Follow [the implementation roadmap](https://github.com/flowdrivenml/marketforge/blob/8b12d6a0633f85fe9da4de80237212306086ad37/.agents/tasks/ROADMAP.md) in order. Use batch `RESULT.md` and `REVIEW.md` files as indexes into the code. Cross-check [Batch 37 acceptance](https://github.com/flowdrivenml/marketforge/blob/8b12d6a0633f85fe9da4de80237212306086ad37/.agents/tasks/37-roadmap/ACCEPTANCE.md) before treating a capability as operational.

For each stage, answer: **What can I use today? Through which entry point? What remains unverified or deferred?** Trace one representative path from entry point to output. Read additional code where a specific concern, dependency, or documented gap warrants it. Record the revision once and cite paths and symbols instead of copying source into the notes.

## Review order

- [ ] **A — Foundation (A01–A04).** Map Forge, Engine, SDK, Live, and Builder entry points and ownership. Trace one historical recipe through normalization, merge, and publication as the baseline for downstream review. Check that ordinary Live builds do not depend on collector persistence.
- [ ] **B — Connectivity and infrastructure (B01–B10).** Trace one feed through transport, subscription, classification, heartbeat, and reconnect. Review fixture provenance and identify where Registry, Conformance, and benchmark evidence enter the workflow.
- [ ] **C — Trade processing and initial Builder (C01–C08).** Follow native trade → normalized observation → typed consumer. Check scale, timestamps, identity, integrity, and gap recovery. Match one generated trade plan and artifact to its declared inputs and compare the composition with the handwritten path.
- [ ] **D — Market state and financial observations (D01–D13).** Follow snapshot + deltas → synchronized book → invalidation and recovery. Check what consumers see during gaps, whether book implementations are financially equivalent, and which BBO, ticker, liquidation, funding, open-interest, and reference-price paths are usable.
- [ ] **E — Analytics, persistence, and observability (E01–E08).** Review causal ordering, conversion, and available Spectra outputs. Trace independent collector publication through rolling Parquet, pinned replay, retention, and restart. Check historical schema compatibility and keep recording and instrumentation overhead visible.
- [ ] **F — Bootstrap and lifecycle (F01–F07).** Audit both joins: historical → collector and collector → Live. Trace bounded catch-up, readiness, stop and retirement ownership, failure recovery, depth restoration, and Spectra continuation. Identify the evidence that supports no missed or double-applied observations.
- [ ] **G — Execution (G01–G08).** Review typed order state, signing boundaries, submit/amend/cancel, uncertain outcomes, and reconciliation. Map offline support and outstanding acceptance for Bybit, Hyperliquid, and deferred OKX. Use existing evidence. Venue operations remain out of scope.
- [ ] **Robot engineering (RB01–RB05).** Follow observation → decision → risk → simulated order → fill and trace. Check causality, fees, latency, liquidity, reservations, and refusal behavior. Document exactly which replay and loopback paper paths share decision logic.
- [ ] **H — Advanced Builder and optimization (H01–H08).** Start with Batch 36’s review. Trace one supported family through constraints, allocation, Conformance, generation, and artifact admission. Inspect how Spectra enters the composition. Record selection, topology, lifecycle, and H07 training or measurement gaps separately from the available compiler infrastructure.
- [ ] **Workspace and Lab (W01, R01–R05).** Review project identity, notebook and template generation, exact dataset selection, snapshots, registration, and Optuna resume. Reuse the completed scaffold smoke test: project creation, notebook creation, schema validation, and in-process Forge discovery passed. If useful, run one small notebook against a known local Parquet publication and compare its output with an independently expected result. The normal JupyterLab session remains unverified in the review environment.
- [ ] **Optimization and Python–Rust integration (O01–O09).** Trace one study or trial through pinned inputs, compatibility checks, evidence, and promotion. Identify what can run locally and what needs representative data, a verified runner, controlled hardware, or independent measurements.
- [ ] **Linux deployment (L01–L04).** Trace target profile → build receipt → staging → activation → readiness → rollback. Check release identity, interruption recovery, and Live/collector ownership. Record which steps have local rehearsal evidence and which still require VM and systemd acceptance.
- [ ] **Interactive Forge TUI (T01–T07).** Walk Data → Use in Research → Lab project → notebook → snapshot or study. Then inspect Workshop → Instances → Runs for how plans, builds, and release evidence link together. Record missing actions, missing context, and forced CLI handoffs. Use those observations to define the TUI extension and its acceptance criteria.

## Notes for implementation agents

For each item, record the roadmap ID, source path and symbol, observed behavior, expected behavior, proposed change, and acceptance check. Label defects as confirmed only when supported by code or runtime evidence. Keep hypotheses and deferred acceptance gates explicit.

Finish the review with a capability inventory, prioritized corrections, and a TUI extension spec. Implementation follows as a separate task.
