# Local observation records

## Observe an explicit local file

`mf runs observe FILE` reads one local report up to 64 KiB without
database initialization or a network connection. Relative paths start
at the working directory. Supply the trade observer's `health.json` or
`shutdown.json`, the collector's `complete-v1`, or a saved
`bootstrap-fixture` stdout document. Use a regular file without symlinks.
See [offline startup](../../workflows/offline-live.md) for a complete example.

```bash
mf runs observe reports/health.json
mf --json runs observe reports/shutdown.json
```

The `kind` field identifies the record. Recorded status describes only
the reported instant. A process ID is reusable. The signed
`sample_age_ms` is null when wall time was unavailable and negative when
the producer clock is ahead. Check the reporting interval and sample
time before relying on an observation. Neither a ready flag nor a
successful read establishes present liveness, ownership or authority
to control a process. Forge rejects readiness without a committed frame
and checks that the bootstrap high agrees with the bars at their declared
price scale. Malformed, incomplete and oversized reports fail.
