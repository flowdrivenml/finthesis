# Markets and statistics

Use Markets to collect current instrument metadata, refresh retained observations, and publish rankings. For historical files and date coverage, use [Acquisition](../acquisition/index.md).

In [Studio](../studio.md), open **Markets → Observations** to inspect stored instruments. Choose **Update market** for one exchange and market. See [Initialize one market](../../reference/cli/maintenance.md#initialize-one-market) for the equivalent CLI request. **Load missing metadata** checks freshness before contacting the provider. **Sync metadata** requests instrument details. **Refresh observations** requests current market statistics. Check the scope and registry under **Review request** before confirming the provider request.

**Rankings** shows published snapshots and their entries. **Policies** reads the validated local policy. Editing a policy in the terminal leaves the old snapshot intact. Open an instrument to check **Specification evidence**. Where available, **Draft acquisition** carries the identity into Workflows. Check provider support and historical dates before planning the download.

| I want to… | Command |
| --- | --- |
| Collect current instrument metadata | `ft markets sync` |
| Refresh current statistics for synchronized scopes | `ft markets refresh` |
| Browse stored instruments and observations | `ft markets list` |
| Inspect one stored instrument | `ft markets show REFERENCE` |
| Create or check a local policy | `ft markets rank new NAME` or `ft markets rank validate NAME` |
| Publish a snapshot from retained observations | `ft markets rank build NAME` |
| Refresh once and publish standard rankings | `ft markets rank update [turnover or volume]` |
| List published snapshots | `ft markets rank list` |
| Inspect a snapshot and its evidence | `ft markets rank show NAME_OR_UUID` |
| Preview snapshot maintenance | `ft markets rank delete NAME_OR_UUID` |

Database commands default to production. Pass `--testing` for the testing registry. Sync, refresh and standard update make public exchange requests. Build reads retained inputs and writes a snapshot. List and show read stored records.

Start with [instrument discovery](instrument-discovery.md), [statistics refresh](market-statistics.md), or [ranking workflows](rankings.md). See the [CLI reference](../../reference/cli/markets.md) and [TOML reference](../../reference/configuration/markets.md) for exact syntax and defaults.
