## WS-01 — Scaffold and register custom Workshop components

**Priority:** High  
**Verified at:** `8b12d6a0`

Workshop lacks a supported workflow for starting a custom component. The `mf workshop` CLI browses existing records. The Python Registry API can register an already-written implementation via `Inventory(provider)` and `register()`. Builder generates instance wiring for supported components. Neither API scaffolds a new component crate.

### Proposed workflow

1. **`mf workshop component new`** scaffolds a Rust crate outside MarketForge core for a supported SDK contract. Generate `Cargo.toml`, a trait implementation skeleton, a declaration exporter, and starter tests that reuse shared Conformance cases where available. The user supplies the implementation.
2. **`mf workshop component register`** validates the local declaration and registers the binding with source, dependency lock, and feature provenance. Show the binding identity and distinguish registration from Conformance verification.
3. Expose both operations through the same Python service so a Jupyter notebook can scaffold and register a component too.

### Acceptance

- A user can scaffold one supported component type into an empty directory without editing MarketForge core.
- The scaffold identifies the implementation work required. After implementing the contract, the user can run the included tests and register the component through the CLI.
- The registered binding appears in Workshop. Scaffold creation and registration alone never produce a Conformance pass.
- Existing files are preserved on naming or destination conflicts.

**Follow-up:** Make a registered out-of-tree component selectable in Builder and verify that the generated instance calls its concrete Rust implementation directly.


## WS-05 — Scaffold implementations in new and existing Rust crates

**Extends:** WS-01 (component scaffolding), WS-03 (custom transport validation).

A Workshop implementation and a Rust crate have separate identities. A crate can expose one or several implementations. The scaffold must support both authoring workflows:

| Mode | Behavior |
|---|---|
| New crate | Default for user extensions. Create a standalone Rust crate, which may live outside the MarketForge checkout. Generate `Cargo.toml`, the SDK contract skeleton, an implementation-level `default.toml`, a declaration exporter, and an entry point for applicable Conformance tests. |
| Existing crate | Add an implementation to a user-selected crate. Generate a module, its own `default.toml`, declaration, and Conformance entry point. Preview changes to module wiring or dependencies and refuse collisions. Preserve existing implementations and their configuration. |

### Acceptance

- Both modes produce a separately identifiable implementation. Registry and Builder reference its implementation identity and SDK contract. Multiple implementations may share the same Cargo package.
- Each implementation owns its typed configuration, default profile, constructor declaration, and applicable tests.
- A user can scaffold a transport in an external crate and scaffold two distinguishable implementations in one existing crate.
- For order-book extensions, keep the built-in books crate intact. Add a public order-book integration contract and Builder construction support before claiming an external book works in generated Live. The current Live runner takes the built-in `Book` wrapper, whose internal `Storage` trait is private.

**Reference:** `workshop/components/books/src/lib.rs`, `workshop/sdk/src/depth.rs`, `engine/src/live/live_depth.rs`, `workshop/builder/generate_depth.py`.
