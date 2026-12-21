# Workshop commands

## Inspect Workshop evidence

Use `mf workshop components`, `mf workshop validation` or
`mf workshop benchmarks` with a verified registry. Specify
`--testing` for the testing database. Use `--search TEXT` for a
literal substring, `--offset N` and `--limit N` for paging or
`--id ID` to read one entry. Oversized evidence is omitted.
Follow the same verification UUID from validation to a recorded
benchmark before comparing its workload and units.

`mf workshop plans` lists exported Builder decisions locally.
`mf --json workshop plans --id NAME.json` checks the stored decision
with the matching Workshop package. Inspect the decision field even
when the command succeeds. See the [interactive workflow](../../workflows/forge-tui.md#inspect-an-exported-plan).
