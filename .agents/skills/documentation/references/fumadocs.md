# Fumadocs Documentation

## 1. Purpose

Maintain FinThesis's public documentation using the existing Fumadocs infrastructure.

This reference governs documentation organization, profile selection, website integration, presentation compatibility, and local validation.

General writing requirements belong to `authoring.md`, mathematical requirements to `mathematics.md`, and category-specific styles to `profiles/`.

## 2. Documentation Profiles

Select the profile according to the document's primary purpose, not solely its directory.

| Profile | Reference | Typical Location |
|---|---|---|
| Getting Started | `profiles/getting-started.md` | `getting-started/` |
| Workflows | `profiles/workflows.md` | `workflows/` |
| Concepts | `profiles/concepts.md` | `concepts/` |
| Reference | `profiles/reference.md` | `reference/` |
| Examples | `profiles/examples.md` | `examples/` |
| Maintenance | `profiles/maintenance.md` | `maintenance/` |
| Research tutorials | `profiles/research-tutorials.md` | `research/` |
| Scientific methods | `profiles/scientific-methods.md` | `research/` or relevant methodological section |
| Development | `profiles/development.md` | `development/` |

A document's location does not necessarily determine its profile.

For example:

- A Python API reference under `research/` uses the Reference profile.
- A contributor installation guide may use the Workflows profile.
- A formal feature specification uses the Scientific Methods profile.
- An architectural overview uses the Development profile.

Prefer one primary profile per document.

Load additional profiles only when explicitly required or permitted by the parent skill's reference-selection rules.

Direct assignment of this reference does not independently authorize loading other references.

## 3. Parameter Resolution

Resolve authoring parameters in the following order:

1. Explicit user parameters.
2. Selected documentation profile.
3. Mathematical defaults, where applicable.
4. General Fumadocs defaults.
5. Inferred authoring defaults.

General Fumadocs defaults:

~~~yaml
audience: technical
density: compact
prose_style: continuous
section_policy: adaptive
~~~

Infer unspecified parameters from the document's purpose.

Profiles control presentation and technical depth. They must not weaken mathematical correctness, factual accuracy, reproducibility, or essential validity requirements.

## 4. Infrastructure

| Path | Responsibility |
|---|---|
| `docs/content/` | English MDX, canonical Markdown, screenshots and downloads |
| `docs/app/` | Next.js App Router, CSS, landing page, catch-all handbook and build-time search route |
| `docs/lib/source.ts` | Read sources, resolve links and construct the Fumadocs tree |
| `docs/navigation.json` | Ordered group names and routes |
| `docs/redirects.json` | Static legacy route mappings |
| `docs/components/mdx.tsx` | Markdown and MDX compilation, anchors, math and component bindings |
| `docs/components/diagrams/` | Typed graphs, layout, React Flow and specialized renderers |
| `docs/next.config.mjs` | Static export and project prefix |
| `docs/package.json`, `docs/package-lock.json` | Scripts and locked dependencies |
| `docs/check_links.py`, `docs/tests/` | Artifact inspection and browser tests |
| `docs/public/`, `docs/out/` | Generated assets and export, never source files |

Read `docs/README.md` before editing. Inspect relevant examples, including
the tests and generators that consume a source by its exact path.

## 5. Organization

- Preserve the existing documentation hierarchy.
- Extend authoritative pages before creating new ones.
- Group substantial subsystems by coherent technical responsibilities.
- Define shared concepts and contracts once.
- Use cross-references instead of duplicating explanations.
- Separate operational guides, conceptual explanations, exact references, scientific methods, and implementation architecture.
- Keep internal `.agents/` materials separate from public documentation.
- Introduce new documentation categories only when justified by actual content.

Avoid both oversized monolithic documents and excessive fragmentation into trivial pages.

## 6. Incremental Improvement

Apply improved authoring conventions to newly created pages and substantially rewritten sections.

For existing documentation:

- Preserve established terminology, structure, and technical meaning.
- Modify only the affected sections.
- Preserve compatible URLs, anchors, and cross-references.
- Retain generated documentation and established generation workflows.
- Do not refactor unrelated pages merely to enforce newer writing conventions.

Repository-wide documentation restructuring requires explicit authorization.

## 7. Navigation & Links

Add the route once in `docs/navigation.json` without the extension or
surrounding slashes. Group entries by reader task. The first plain H1
supplies the title. H2 and H3 headings form the table of contents.
A nested `index.md` maps to its folder. The top-level index maps to
`introduction`. The landing page occupies the root URL.

Use relative Markdown links with extensions. The build resolves them to
public routes and prefixes asset paths. Use Next Link for app routes.
Manual file references in JSX require the project prefix. Add one-hop
mappings for moved pages in `redirects.json` and preserve fragment IDs.
Keep historical procedures under Archive, outside the active search index.
Pin links to implementation evidence for archived versions.

## 8. Presentation

Write ordinary content in Markdown or MDX. Use MDX for component markup.
Repository MDX executes at build time. Never insert untrusted expressions.
Use backticks around literal configuration placeholders, braces and shell
variables. Use GFM tables for specifications, fenced code with language
labels for commands, and named footnotes for implementation evidence.

~~~mdx
<Callout type="warn" title="Registry selection">
  Verify the testing purpose before modifying the registry.
</Callout>

<details>
<summary>Additional evidence</summary>

Inspect the retained manifest.[^manifest]

</details>

[^manifest]: Link to the authoritative implementation.
~~~

Use visible warnings for validity constraints. Reserve collapsible content
for supporting material. Keep citations tied to actual sources.
Use `$...$` for inline mathematics and `$$` on separate lines for display
equations. Check KaTeX output and accessible MathML. Follow
`mathematics.md` for notation and scientific validity.

Use `<Diagram name="architecture" />` in MDX or a fenced `flow` block
containing the graph key in Markdown. See `diagrams.md` for typed
definitions, specialized Mermaid sequences and state transitions.

## 9. Integration contracts

Keep `content/reference/configuration/*.md` as canonical Markdown.
Forge's explorer reads literal `<a id="setting-…"></a>` anchors.
The generated profile reference uses its own exact field IDs.
Do not duplicate these sources in MDX or edit generated definitions.
Preserve the examples and research notebook paths used by tests.
`scripts/assets.mjs` mirrors assets and downloads before build or preview.
Verify byte equality for the managed Bybit example.

## 10. Examples & Generated Content

- Keep documented examples consistent with supported interfaces and maintained example files.
- Distinguish observed results from illustrative output.
- Verify implementation-dependent examples through focused checks.
- Preserve existing documentation generators.
- Regenerate generated references through their established mechanisms.
- Do not manually rewrite generated fields or remove application-dependent anchors.
- Never expose credentials or sensitive configuration.

## 11. Local Environment

Use Node 24, Python 3.12 or newer and an isolated npm installation in
`docs/`. Keep Forge and Engine environments independent.

~~~bash
cd docs
npm ci
npx playwright install chromium
npm run dev
~~~

Preview at `http://localhost:3000/finthesis/`. Stop the server before building.

## 12. Local Validation

From `docs/` run

~~~bash
npm run verify
python3 ../scripts/engine/generation/generate_profile_schema.py --check
~~~

The verification script runs formatting checks, type checking, production export, Python link
checks and Playwright on the static output. Inspect failures and selected
counts. Resolve broken references, duplicate IDs and missing downloads.
`app/search.json/route.ts` exports the search index. Verify search with
the network panel open and follow a result. No production API is required.
For manual inspection run `python3 scripts/serve.py` and open
`http://127.0.0.1:4173/finthesis/`.

## 13. Visual Verification

Inspect affected rendered pages when changes involve:

- Mathematical expressions.
- React Flow graphs and specialized Mermaid diagrams.
- Complex tables.
- Admonitions and collapsible sections.
- Navigation, styling, or layout.

Verify readability, rendering, links, and relevant narrow-screen behavior.

Report unavailable visual verification rather than claiming success.

## 14. Git & Publication

Follow the mandatory Git standard.

Keep documentation changes local by default.

Do not commit generated website output, caches, or virtual environments.

Do not push, trigger publishing workflows, deploy, or modify `gh-pages` without the applicable authorization. Never manually modify generated publication branches.

Remote publication procedures belong to `publishing.md`.

## 15. Completion

Report concisely:

- Documentation created or updated.
- Selected documentation profile.
- Relevant navigation, example, and generated-reference changes.
- Validation results.
- Visual verification where applicable.
- Significant decisions and unresolved limitations.

Do not generate extensive evidence reports unless separately required.

## Core Principle

Maintain a coherent documentation website through category-appropriate writing, precise technical content, incremental improvement, selective presentation features, and reliable local validation.

Preserve existing documentation unless changes are required or explicitly authorized.
