## WS-06 — Standardize Workshop component repository structure

**Priority:** High 
**Supersedes:** WS-05 regarding multiple independently selectable implementations within a single crate.

Organize first-party components using the following hierarchy:

    workshop/components/<category>/<family>/<implementation>/

Example:

    workshop/components/
    ├── connectivity/
    │   ├── websocket/
    │   │   ├── tokio-tungstenite/
    │   │   └── compio-tungstenite/
    │   └── http/
    │       └── tokio-hyper/
    └── market-state/
        └── order-book/
            ├── common/
            ├── btree/
            ├── dense/
            └── sorted-vec/

### Architectural rules

- One independently selectable implementation per Rust crate.
- Category and family directories provide logical organization.
- Each implementation owns its source, dependencies, configuration profiles, documentation, tests and benchmark entry points.
- Family-level `common/` crates may provide reusable implementation infrastructure without becoming independently selectable Registry components.
- Configuration variants and compile-time specializations may coexist within an implementation crate.
- External implementations may reside outside the Workshop tree.
- Registry identity must remain independent of filesystem location.
- Scaffolding must follow this hierarchy by default.
- Preserve dependency isolation and static composition.

### Follow-up

Review the existing tree against the agreed hierarchy and record the proposed moves.
Keep downstream fixes and migrations out of this task.

