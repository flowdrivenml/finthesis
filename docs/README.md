# FinThesis documentation

The [public handbook](https://flowdrivenml.github.io/finthesis/) is a Next.js App Router application with Fumadocs UI, React, TypeScript, Tailwind and MDX. Every route is exported under the project prefix. GitHub Pages serves HTML, JavaScript, local fonts, downloads and a static search index. The build copies the license notices for Source Serif 4, Source Sans 3, JetBrains Mono, KaTeX and Mermaid into `assets/licenses/`.

## Local development

Use Node.js 24, npm and Python 3.12 or newer. From the repository root run

```bash
cd docs
npm ci
npx playwright install chromium
npm run dev
```

Open [the preview](http://localhost:3000/finthesis/). Use `npx playwright install --with-deps chromium` on a Linux host that needs browser libraries. Restart after changing content, navigation or downloads so the server refreshes the filesystem inventory. Stop the development server before production verification.

```bash
npm run verify
python3 ../scripts/engine/generation/generate_profile_schema.py --check
python3 scripts/serve.py
```

The last command serves [the production export](http://127.0.0.1:4173/finthesis/) until interrupted. The checks run independently as `npm run format:check`, `npm run typecheck`, `npm run build`, `npm run check` and `npm test`, in that order. The browser suite starts its own local server if needed. No Forge dependencies, registry or exchange connection are needed. Run affected application tests separately when changing implementation examples.

## Add a page

1. Place a UTF-8 `.mdx` or `.md` file under `content/` with one plain `# Title`. Use `##` and `###` for the table of contents. Use relative source links such as `[Time](../concepts/time.mdx)`. Directory indexes resolve to the directory URL. The root index is the introduction at `/introduction/`. The landing page lives in `app/page.tsx`.
2. Add the route once to `navigation.json`, without a leading slash or extension. Order determines sidebar and adjacent pages. The Archive group carries a historical notice and is excluded from search. Add old-to-new route pairs in `redirects.json` when moving material. Redirects preserve queries and hashes. Retain the equivalent destination anchors.
3. Use Markdown for prose, fenced code, tables, footnotes and canonical references. MDX additionally supports Fumadocs components such as `<Callout type="warn" title="…">`, native `<details>` and `<Diagram name="architecture" />`. Keep essential warnings visible. Use dollar delimiters for inline mathematics and double dollars on separate lines for display equations. KaTeX renders at build time.
4. Define ordinary directed graphs in `components/diagrams/definitions.ts`. Give each node ID a `[role, label]` pair. Choose a view and caption, then connect nodes with `[source, target, label?, kind?]` tuples. A fenced block with language `flow` and the diagram key on its own line works in both formats. Use `mermaid` fences for sequences or states. Verify keyboard focus, reset, full screen and narrow layouts. Keep graph definitions consistent with source code and surrounding explanations.

### Workflow Explorer

The explorer has a wide layout in `app/workflows/explorer/`. Its Markdown entry supplies the search title and description. Keep the route in navigation and out of the generic article export. The client in `components/explorer/` renders a static teaching model. Compare instrument scopes and streams with `ft --json acquisition sources` and check request changes against the Forge acquisition, normalization and pipeline models. Only exchange requests have enough information for recipe previews. Keep local paths and registry identifiers out of the examples.

Run `npm test -- explorer.spec.ts` against the export. For changes to the initial view, refresh `content/assets/screens/workflow-explorer.webp` from the dark `.we-box` at a 1250 px viewport after fonts and graph connections load.

### Stable contracts

`inventory.csv` records the public sources and feature counts from ddceaea9 in original navigation order, followed by the unlisted maintenance bridge. Preserve it as a migration baseline. The checker compares current sources with navigation and the export, verifies fragments and assets, and requires byte equality between the Bybit download and the managed recipe.

Forge reads `content/reference/configuration/*.md` and `<a id="setting-…"></a>` anchors directly. Keep each explicit ID unique. Regenerate `profile-fields.md` and its paired schema with `python3 scripts/engine/generation/generate_profile_schema.py` from the repository root. Several tests read research and pipeline code blocks by path. Keep downloads under `content/examples/` and illustrations under `content/assets/`. The build mirrors these into ignored `public/` and exports to ignored `out/`. Never store secrets or private recordings there.

## Publication

The [Documentation workflow](../.github/workflows/docs.yml) publishes authorized changes from `main` through the Pages artifact and supports manual dispatch from that branch. Select **GitHub Actions** as the Pages source. The build jobs require a clean install, current generated schema and passing checks. After deployment, verify the run SHA and open the public URL. Use `DOCS_ORIGIN=https://flowdrivenml.github.io npm test` from the matching revision to exercise production. Do not edit `gh-pages` or publish generated output through Git.

## Authoring technical examples

The server renders code once with Shiki. Keep the language on the fence. Use `bash` for runnable commands, `syntax` for a command pattern, `output` for captured terminal text and `pycon` for Python prompts. Use inline backticks for a single path. Add optional fence metadata after the language, for example `toml title="pipeline.toml" description="Requested UTC interval" {2-3} numbers wrap`. Long examples expand in place. In MDX, wrap adjacent fences in `<CodeTabs labels={["First", "Second"]}>` and close with `</CodeTabs>`.

Use `bash registry` only for supported read-only Runs and Datasets examples. Write the default command. The page selector adds the testing argument to each selected command. Check both choices with the CLI before extending the allowlist. Keep changes to persistent state outside this selector.

Markdown supports GitHub alerts such as `> [!WARNING]` followed by quoted prose. MDX callouts also support `tip`, `important`, `error`, `success`, `prerequisite`, `compatibility`, `example` and `research`. For screenshots, use a Markdown image under `assets/screens/` followed by an italic caption. Identify the fixture and the next action. Check the enlarged view for private paths or identifiers.

Navigation uses short labels from `lib/source.ts` where the title would repeat the group or crowd the sidebar. The introductory paragraph supplies the default sharing description. Check section search against the exported anchor when editing headings. The sitemap omits archived routes and redirects.
