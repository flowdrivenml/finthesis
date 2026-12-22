# Manual catalogue registration

Register the execution venue, its instrument, applicable historical specifications, and each required Rust profile before registering external archives. The order matters because SQLite assigns the exchange and instrument IDs and creates a canonical historical instrument mapping when it inserts the instrument. A profile identifies a venue and market category and can be installed once that venue exists.

The example below is synthetic, so use the testing database to keep it apart from real data. Install the managed Rust validator first.

```bash
ft database migrate --testing
ft engine build normalize
```

Catalogue registration requires no API adapter, market statistics, or ranking snapshot. Initialization collects only the venues and scopes that have API adapters. A provider such as Databento distributes data, while the venue is the explicit execution identity. Publisher and provider details belong in source provenance. Source-native instrument IDs are scoped to their publisher and source and are independent of SQLite IDs.

For a browser review of the same registry, run `ft studio --testing` and open **Markets**. Open the **Exchanges** tab to check the venue. Under **Instruments**, select an identity and inspect **Specification evidence**. A current specification alone cannot establish that its terms applied on a historical date.

Choose **Add declaration** and select the entity. Paste the [declaration TOML](../../examples/catalogue/index.md) and choose **Review declaration**. Check the registry and identity before you **Confirm registration**. Review again if dependencies have changed. Use the CLI for local declaration files.

The linked files use an AAPL-shaped equity identity at a fictional venue and two synthetic source records. Their economics are demonstration values. Use verified declarations and source evidence for real recordings.

- [Exchange and instrument](exchanges-and-instruments.md)
- [Current and historical specifications](specifications.md)
- [Trades and L2 depth profiles](../normalization/author-profile.md)
- [Register external archives](../acquisition/external-data.md)
