# Gaps in a recording

You see a period with no events. That alone does not say whether data is missing.

## Cause

A market can be quiet. A recording can also have stopped. The first and last event of a file leave everything between them unproven.

## What to do

1. Look at the dataset's evidence under **Lineage** and **Partitions** in **Datasets**.
2. For depth, look for a break in the sequence numbers. That is concrete evidence of missing input.
3. For archives, check that every expected file is there.
4. If the source can provide the period again, get it and prepare the dataset again.

## Check that it worked

Run the same checks on the new dataset. Record what you could not prove, because unknown coverage stays unknown.

## Related

- [Time and coverage](../concepts/time.mdx)
- [Data integrity](../concepts/evidence.md)
