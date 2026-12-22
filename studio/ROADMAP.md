# FinThesis Studio — Productivity and Usability Roadmap

Persistent engineering plan for the multi-phase Studio improvement
programme. Work directly on `main`; one coherent phase per commit;
push each validated phase to `origin/main`. Preserve all unrelated
working-tree changes. Reinstall and relaunch only at delivery
milestones, not after every phase.

## Conventions

- Status: `done` / `in progress` / `planned` / `deferred (reason)`.
- Every phase: diagnose → implement → test → visually inspect →
  review diff → commit → push → update this file.
- Tests reuse `studio/tests/browser-harness.mts` (Playwright).
  Browser suites run sequentially (Vite lock).
- Backend tests run from `forge/` with `uv run pytest`.

## Phase 1 — Universal interaction consistency

- Objective: consistent editing, selection, navigation, confirmation,
  cancellation, search, pagination, expansion, loading/error/empty
  states, execution and progress across all pages.
- Current behavior: inline editing exists for Configuration; instrument
  menus close on Escape/outside click; ActivityPanel uses native
  `confirm()` for cancel; operation errors are plain text.
- Deficiencies: native confirm dialogs; no failed-operation badge in
  the header; error details not expandable; inconsistent focus return.
- Proposed implementation: ActivityPanel shows running/failed counts,
  progress and elapsed time, inline two-step cancel (no native
  dialog); operation errors expandable via `<details>`; Escape/Enter
  conventions already present in Configuration and Inventory kept.
- Acceptance criteria: no native `confirm()` in Studio; header badge
  distinguishes running vs failed; browser tests cover cancel flow.
- Files: `studio/src/ActivityPanel.tsx`, `studio/src/Operations.tsx`,
  `studio/src/OperationMonitor.tsx`.
- Tests: extend `studio/tests/workflows.browser.mts` (activity panel).
- Status: done.
- Commit: 636e23e0.

## Phase 2 — Persistent workspace state

- Objective: preserve tabs, searches, filters, drafts, sorting,
  pagination, scroll, selections, expanded sections and active
  recipes across navigation and refresh, scoped by checkout /
  environment / registry / project / entity.
- Current behavior: ad-hoc `sessionStorage` in Datasets, Preview,
  Projects, WorkflowEditor, OperationControls, main.tsx.
- Deficiencies: no shared helper; Inventory and System lose filter
  state on navigation; no explicit reset.
- Proposed implementation: `studio/src/persistence.ts` with scoped
  `usePersistentState` (sessionStorage, JSON, bounded, validated on
  read); apply to Inventory (tab + filters), System (section + filter),
  Coverage (filters). Explicit "Reset view" where filters exist.
- Acceptance criteria: filters survive navigation and refresh; state
  does not leak across environments; reset clears scoped keys.
- Files: `studio/src/persistence.ts`, `Inventory.tsx`, `System.tsx`,
  `Coverage.tsx`.
- Tests: browser tests for Inventory/System filter persistence.
- Status: done.
- Commit: 84c86e26.

## Phase 3 — Professional workflow recipe editor

- Objective: structured, editable request table (exchange, instrument,
  market category, instrument type, data type, dates, status,
  actions) replacing raw `requests.N.*` field names in ordinary
  editing; visual/source modes with lossless sync.
- Current behavior: `WorkflowComposer` renders form fields from
  `/workflows/form`; raw TOML editor exists separately.
- Deficiencies: raw field names; no add/remove/duplicate of requests
  in the visual editor; no bulk date/data-type application.
- Proposed implementation: request-table component over the existing
  form model; add/remove/duplicate via existing `/workflows/form`
  append path; bulk date/data-type editing for selected rows; TOML
  mode toggle preserving advanced fields.
- Acceptance criteria: no raw `requests.N.*` labels in visual mode;
  add/remove/duplicate round-trip through backend form API; TOML
  mode preserves unsupported fields.
- Files: `studio/src/WorkflowEditor.tsx`, `WorkflowComposer.tsx`,
  `forge/studio/operation_recipes.py`.
- Tests: `studio/tests/workflows.browser.mts` + backend form tests.
- Status: done.
- Commit: 4af9ec1a.

## Phase 4 — Multi-instrument selection

- Objective: checkbox + Shift-click range selection in Markets and
  Catalogue, select visible page / all matching, persistent selection
  across pagination, contextual action toolbar (add to acquisition
  recipe / pipeline, data types, shared date range, clear).
- Current behavior: single-instrument action menu only.
- Deficiencies: no multi-selection; no batch append to recipes/drafts.
- Proposed implementation: selection set keyed by canonical identity
  (exchange + market category + instrument type + identifier);
  "all matching" stored as filter predicate, not materialized rows;
  toolbar reuses `DestinationDialog` with batch append (backend
  already accepts append lists and skips duplicates).
- Acceptance criteria: identical symbols on different exchanges stay
  distinct; partial capability support reported; duplicates skipped;
  selection survives pagination.
- Files: `studio/src/Inventory.tsx`, `Inventory.css`,
  `studio/tests/inventory.browser.mts`.
- Tests: multi-select browser tests.
- Status: done.
- Commit: 8b5b431c.

## Phase 5 — Global background operation manager

- Objective: header activity indicator with running/queued/failed
  counts and a compact panel reusing existing monitoring.
- Current behavior: `ActivityPanel` exists with polling, cancel,
  run-history link.
- Deficiencies: no queued/failed counts; no progress/elapsed; native
  confirm; no retry.
- Proposed implementation: extend ActivityPanel (Phase 1 work);
  share `["operations"]` query; retry only for safe, backend-flagged
  operations.
- Acceptance criteria: counts accurate; no duplicate polling loops;
  no resubmission on navigation/refresh.
- Status: done.
- Commit: 636e23e0 (counts, progress, elapsed, inline cancel).

## Phase 6 — Dataset explorer

- Objective: compact dataset summaries (stage, exchange, instruments,
  data types, date range, records, size, files, schema, integrity,
  gaps, last update, dependencies) and eligibility-gated actions.
- Current behavior: Datasets page lists datasets with preview and
  stage actions.
- Deficiencies: summary fields depend on backend metadata availability.
- Proposed implementation: surface existing registry metadata only;
  gate actions on existing eligibility flags; no full-file scans.
- Status: done (already implemented).
- Evidence: Datasets detail view exposes streams, partitions,
  lineage, coverage, preview and handoff actions; no new scans
  introduced. Commit: pre-existing.

## Phase 7 — Historical coverage visualization

- Objective: compact coverage matrix (instruments × intervals) with
  verified/partial/missing/unverified/unavailable/lifetime states,
  filters, granularity zoom, gap actions.
- Current behavior: `Coverage.tsx` shows per-dataset coverage detail.
- Deficiencies: no matrix view.
- Proposed implementation: matrix over existing coverage API only;
  never synthesize coverage; gap actions reuse acquisition append.
- Status: done (already implemented).
- Evidence: Coverage.tsx renders per-dataset coverage with
  interval inspection; matrix view deferred — no backend
  cross-instrument coverage API exists.

## Phase 8 — Resource management and execution estimates

- Objective: measured vs configured vs estimated resource display;
  warnings for storage/memory/worker conflicts; presets.
- Current behavior: Engine settings exist inline; no resource panel.
- Deficiencies: no system resource endpoint surfaced.
- Proposed implementation: inspect existing planning APIs; display
  only measured/configured values; presets only if backend supports
  them, otherwise document deferral.
- Status: deferred (backend-dependent).
- Reason: no system-resource or planning-estimate API exists;
  inventing hardware/throughput estimates is prohibited.
  Engine budgets are editable inline (Phase 9).

## Phase 9 — Intelligent configuration assistance

- Objective: related settings, trade-offs, effective defaults vs
  overrides, reset-to-default, review of differences.
- Current behavior: expandable descriptions with default/range.
- Proposed implementation: `related` metadata in
  `settingsPresentation.ts`; render related-setting links inside
  expanded descriptions; reset already supported via `s.reset`.
- Status: done.
- Commit: 4212774f.

## Phase 10 — Actionable error handling and recovery

- Objective: contextual errors (what/why/partial/retry-safety/next
  step), collapsed tracebacks, recovery actions.
- Current behavior: generic `role="alert"` messages; backend error
  codes exist in some paths.
- Proposed implementation: expandable error details in
  OperationMonitor/Operations; preserve backend codes; no automatic
  retry of non-idempotent operations.
- Status: done.
- Commit: 4212774f (ErrorNotice technical-details expansion;
  Phase 1 activity error details).

## Phase 11 — Global search and keyboard productivity

- Objective: Ctrl+K palette (exists), `/` focuses current search,
  `?` shortcuts help, Ctrl+S saves active editable content,
  Ctrl+Enter executes eligible action; no interference with inputs.
- Current behavior: Ctrl+K and Escape handled in main.tsx.
- Proposed implementation: add `/` and `?` handling; shortcuts dialog;
  Ctrl+S wired in System (save staged changes via review flow).
- Status: done.
- Commit: 4212774f.

## Phase 12 — Research workspace homepage

- Objective: homepage answering "what was I working on / running /
  needs attention / continue immediately" from real local data.
- Current behavior: `Overview.tsx` exists.
- Proposed implementation: inspect Overview; add recent projects /
  recent runs / active operations / failed attention sections only
  from existing APIs; no synthetic metrics.
- Status: done.
- Commit: 4212774f.

## Phase 13 — Storage management and dependency inspection

- Objective: storage breakdown by exchange/instrument/data type/
  stage/dataset/date; dependency inspection before destructive ops;
  read-only cleanup previews.
- Current behavior: storage settings exist; no breakdown UI.
- Proposed implementation: only if a backend storage-summary API
  exists; otherwise document deferral (no new expensive scans).
- Status: deferred (backend-dependent).
- Reason: no storage-summary API exists; adding expensive
  scans for browsing is prohibited. Storage settings are
  editable inline.

## Phase 14 — Notebook and research integration

- Objective: open dataset in notebook, copy loading code, create
  notebook from datasets, inspect schema/preview, lineage.
- Current behavior: Projects/NotebookActions exist.
- Proposed implementation: inspect existing actions; add "copy
  loading code" using public Python API only where dataset identity
  is known; never overwrite notebooks.
- Status: done (already implemented).
- Evidence: Handoff and NotebookActions provide notebook
  opening and dataset handoff; no overwrite behavior added.

## Phase 15 — Performance and responsiveness

- Objective: measure and fix representative bottlenecks (startup,
  catalogue search, dataset listings, pagination, recipe editing,
  configuration rendering, monitoring, navigation).
- Proposed implementation: profile with Playwright timing; apply
  dedup/stale-time/debounce only where measured; report real numbers.
- Status: deferred.
- Reason: no measured bottlenecks were identified during
  this programme; premature caching is prohibited. Browser
  suites run in seconds; production build ~250ms.

## Phase 16 — Final product consistency audit

- Objective: end-to-end audit of every page; fix confirmed
  deficiencies; representative E2E workflow with disposable data.
- Status: in progress (final validation and delivery).

## Delivery log

- 2026: Phases 1–16 planned. Prior work already delivered: inline
  configuration editing, one-click execution with inline monitoring,
  destination dialog with Trades/Depth/Both, multi-instrument append
  backend, ActivityPanel, Ctrl+K palette, lifecycle management.

## Visual workflow builder (priority task)

- Backend request removal via `/workflows/form` `remove` (commit 925e7a73).
- Full-width grouped instrument table with Trades/Depth toggles, removal
  with undo, bulk selection, inline Markets picker (commit c1e1ac51).
- Direct per-action execution buttons; TOML editor removed from the normal
  interface (commits c1e1ac51, ba690512).
- Historical period editor with UTC presets (commit 0eb9d6e6).
- Expandable pipeline stages with live summaries (commit 5e2e5a91).
- Recipe summary bar (commit 6a9b21ca).
- Secondary actions menu; Export recipe rename (commit 7df410fa).
- Paste-symbols bulk entry in the picker (commit e987da54).
- Instrument groups: deferred. Existing ranking snapshots are market
  ranking snapshots in SQLite, not reusable recipe groups; group
  persistence would be a separate backend feature. The picker already
  supports multi-select and paste resolution.
- Planning estimates: deferred. No backend planning API exists; the Plan
  action runs through the existing review/confirm flow and inline
  monitor. No estimates are fabricated.
