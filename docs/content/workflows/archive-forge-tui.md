# Observations, builds and release rehearsal

### Follow a local observation

Choose **Live, bootstrap and collector · local** in Run sources. Enter
the path to a trade `health.json` or `shutdown.json`, a collector
`complete-v1` or a [saved bootstrap report](offline-live.md). Relative
paths start at Forge's working directory. Press **Enter**, click
**Refresh** or use **Ctrl+R** for one read. Correct a missing path and
retry without leaving the viewer.

**F5** enables automatic refresh every two seconds. Press **F5** again
to freeze the displayed sample. Age is calculated at read time. Editing
the path stops refresh and clears the old sample. **Escape** or **Back**
closes the viewer. None of these actions controls the producer. A saved
record cannot confirm that a process is still alive or ready.

## Follow Workshop evidence

Open **Workshop → Components**. Choose a binding and press **F2**
to find its validation or benchmark records. Use **Enter** for the
exact record and **F2** to follow a verification UUID. Failed and
unlinked validation records may have no corresponding measurement.
Treat these records as history. Browsing them starts no validation,
build or measurement. Refresh with **Ctrl+R** after a failed query.

## Inspect an exported plan

Open **Instances → Plans** to list canonical snapshots under
`target/workshop/plans`. Press Enter to inspect a decision with the
matching Workshop package available. Check required limits, missing
evidence and reasons for rejection before requesting a fresh build.
The snapshot records one earlier resolution. Changed inputs require
another resolution. The CLI equivalent is `mf workshop plans --id NAME.json`.

## Inspect recorded builds

Open **Instances → Builds** or search for **Go to Instances Builds** with
Ctrl+P. The local view pauses registry checks. It reads the selected project’s
`target/workshop/trades` and `target/workshop/depth` directories without
creating them. Missing stores give an empty inventory. Check the project root
if expected builds are absent.

Search by assessment, selection, build or executable digest, role or compiler
profile. Page Down and Page Up browse the matches. Press Enter to reread the
selected assessment and manifest. Separate rows can share executable bytes.
Use Page Down inside the detail to move from the full identifiers and
recorded execution settings to wiring and requirement findings. Press
Escape and Ctrl+R to refresh after a build or a metadata error.

**Derived topology** maps the saved specification to connection owners.
For trades, match each logical subscription to its owner and local index.
For an OKX spot JSON trade pair, a shared owner lists both symbols
with local indices zero and one and a common frame limit. A dedicated
pair lists each at local index zero under its own owner and allowance.
For a mixed OKX pair, check the channel under each symbol. Public
`trades` can group trades. Business `trades-all` reports individual
trades. Swapping the channels changes the comparison even if the
symbols and owner indices stay the same.
The Bitget shared trio has one limit across three symbols. Each owner
in the dedicated trio has a separate allowance. For single
depth builds, check whether output runs inline or through a writer. Paired
ordinary and RPI books have independent publication limits. Keep their
liquidity and publication order separate. Check the capacity and price grid
under each owner. Configured slots count both sides of each book.
For a native v2 pair, the recorded publication limit covers all attempts
by that owner. The ordinary book can reconnect once after a 1 ms backoff.
The RPI book has zero reconnects. Comparing builds shows whether the
reconnect policy changed.

When comparing builds, read `writer_threads` and `queue_lines` as
ceilings for the entire executable. A queued diagnostic uses one writer
thread and four queue entries even when it serves several sockets.
Zero rules out that resource. An omitted ceiling leaves it unconstrained.

Follow a wire by role name, even when two roles have the same component
identity. A callback can have no registry node. Check each requirement’s
recorded status and any case or result references. A verification gap
describes the saved assessment. Missing details in older records give no
proof either way. A metadata error means the reader could not interpret
or validate that record.

An incomplete scan reports only the available subset. The reader examines
up to 4,096 directory entries and 512 assessments per store. Metadata checks
do not verify the binary, establish current compatibility or authorize a
deployment. Plans refused before construction have no assessment here.

### Compare recorded builds

1. Highlight a valid build and choose **F2 Actions → Pin baseline**.
   The Actions menu shows the store and a short digest. The baseline
   stays pinned across searches and pages in this project.
2. Select another assessment in the same store and choose
   **F2 Actions → Compare with baseline**. Forge rereads both assessments
   and their manifests. If either is missing or damaged, refresh with
   **Ctrl+R** and choose valid records.
3. Check the selection, recipe and executable digests separately. A
   changed assessment can still reference the same executable. Compare
   owner groups, limits and findings by role. **Unavailable** means the
   records lack enough detail for that comparison.
4. Use **Page Down** for the full baseline and selected details. Press
   **Escape** to return to the table. Use **F2 Actions → Clear baseline**
   to finish or pin another build to replace the baseline.

## Inspect a local release

In **Instances → Releases**, press Enter to preview a candidate.
Use F2 to inspect service status and attempt history. Review the
target, instance and release before confirming any action. Follow
[the Linux rehearsal](rehearsal.md) to test activation and rollback
without a remote connection.
