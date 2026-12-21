# Getting Started — Documentation Profile

## Purpose

Help a first-time reader complete one bounded task and recognize a correct
result. Establish enough context to choose the next workflow without
requiring prior familiarity with Forge or the Engine.

## Default Authoring Parameters

~~~yaml
document_kind: workflow
audience: user
density: explanatory
mathematical_depth: minimal
implementation_detail: none
prose_style: procedural
section_policy: adaptive
visual_density: low
collapsible_depth: low
missing_information_policy: ask
citation_style: linked references
~~~

Explicit user parameters take precedence. Infer status from the implementation.

## Composition

Begin with the outcome, its prerequisites and the time or resource demands
that can be established. Prefer one maintained example. State the working
directory, environment and required tools before the first command. Keep
each step executable in order from a clean starting state.

1. Choose a starting point, such as an existing dataset or an empty checkout.
2. Establish prerequisites and verify installation or reader availability.
3. Select a bounded example with known inputs and explain its scope.
4. Perform one operation and identify its observable result.
5. Inspect the result, explain what it establishes and link the next task.

Separate optional variations from the primary path. Link the installation
guide for platform-specific detail and the reference for complete options.
Use the actual launcher, package and workspace names.

## Data and safety

State whether a command contacts a provider, requires credentials, writes
registry records or produces persistent files. Distinguish testing from
production and explain which resources they share. Never assume a testing
flag makes an operation read-only. Keep prerequisites, irreversible effects
and essential limitations visible.

Identify the venue, instrument, trade or depth feed, interval bounds and
timezone for market examples. Distinguish requested dates from observed
coverage. Mark synthetic observations explicitly. Avoid assumptions about
future availability of public archives.

## Verification and recovery

Give a concrete inspection command or UI action. Explain which artifact,
status or schema the reader should see and which identifiers vary. Separate
expected structure from actual measured output. Address the most likely
first failure with a non-destructive diagnostic and a relevant recovery link.

Exercise commands in the documented order when authorized. Verify the
selected example against its maintained source, check links and report any
unavailable dependencies or external steps separately.

## Anti-patterns

Avoid multiple competing installation paths in a quick start, unintroduced
placeholders, shell-specific helpers, implicit notebook state and examples
that require a large unannounced download. Do not equate an empty query
with a verified absence of market activity.
