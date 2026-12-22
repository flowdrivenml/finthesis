# Convert historical data

Conversion values historical trades and order book changes in another quote currency. Use it to compare markets quoted in different currencies. The output keeps the original observations and adds target values with the evidence behind them.

This guide converts your BTCUSDT merge to USDT. The trades are already quoted in USDT, so the rate is 1 and no reference data is needed. It is a safe first run.

See [historical quote conversion](../concepts/conversion.md) for how the values are computed, or [try the valuation checks](explorer.md#inspect-convert) with direct and two-leg routes and stale prices.

<a id="1-choose-a-source-publication"></a>

## Before you start

> [!IMPORTANT]
> Publishing a converted output currently requires Linux for the [atomic directory rename](../development/convert.md).

Start Studio with `ft studio`. You need a registered merge from the recipe `my_merge`. If you don't have one, follow [merge normalized data](merge.md). The [standard installation](../getting-started/installation.md) includes the converter.

<a id="2-create-and-inspect-a-recipe"></a>

## 1. Create a recipe

1. Open **Workflows** and select **Convert**.
2. Select **New recipe**.
3. Set **Source type** to **Merge**.
4. In **Source recipe**, choose `my_merge`.
5. Set **Target quote** to `USDT`.
6. In **Conversion recipe name**, enter `my_conversion`.
7. Select **Create conversion recipe**.

This saves a new recipe that records the source's fingerprint. Your merged data is unchanged.

<a id="3-review-reference-trades"></a>

## 2. Check the settings

Check that the target quote is USDT. **Conversion settings** holds the target and the reference policy. Leave the policy at **Automatic** for this example.

If you change anything, select **Save recipe** and wait for **Saved**.

<a id="4-validate-and-preview"></a>

## 3. Prepare

Leave **Dry run · Prepare only** unchecked and select **Prepare**. FinThesis checks the source files, instrument information, references and settings. Preparation does not convert any data.

**Blocked** means something is missing, such as a route to the target currency. Read the report before continuing.

<a id="5-run-conversion"></a>

## 4. Run conversion

> [!WARNING]
> **Run** starts immediately, without asking you to confirm.

Select **Run**. Progress appears on the **Output** tab. The run succeeded when the state reads **Complete**.

<a id="6-inspect-the-result"></a>

## 5. Inspect the result

Open **Datasets** and select **Converted**. Select your output, open **Integrity**, then select **Verify converted output**. This reads the whole output, so it can take time.

For this example, expect identity valuations on the BTCUSDT observations. Review the status totals before using the data.

## What next?

[Inspect your dataset](inspection/datasets.md) and use it in your research.

## If something goes wrong

| What you see | Likely cause | What to do |
| --- | --- | --- |
| **Prepare** finds no source publication | The recipe has no committed merge in this registry. | Run the merge first. |
| **Blocked** | A source, specification or reference route is missing or ambiguous. | Read the run report under **Runs**. |
| **Failed** | The Engine or verification reported an error. | See [conversion troubleshooting](../maintenance/conversion.md). |

## Convert to another currency

A target other than the source quote needs reference trades. Automatic selection discovers
observed trade streams from the committed publication and uses their historical
base and quote currencies to find potential routes. An identity valuation needs
no trade references for a trades or combined source. When there is only one
eligible route, preparation can proceed without ranking evidence.

Use **Conversion settings** to switch to Manual and search
for eligible trade streams, or use `ft convert edit my_conversion` to
supply exact IDs. To configure external candidates, select a specific
trade-only merge permitted by the source layout. Combined publications give
internal trades precedence. See [reference eligibility and layout rules](../concepts/conversion.md#how-references-become-eligible)
and [selection settings](../reference/configuration/conversion.md#reference-selection).

Conversion works on full committed publications, including any reconstruction context. In Studio you can also pick an exact publication as the source, with **Source type** set to **Publication**. Use **Choose a merged reference publication** to inspect trade streams. An external reference must come from a distinct, eligible trade-only publication. **Replace source publication** reviews a new binding on a saved recipe. Changing the interval to match it needs separate approval, so recheck the reference streams before saving.

## Do it manually with TOML

Use this to script conversion or keep the recipe under version control. The commands use the production registry. Add `--testing` to every `new`, `prepare`, `run`, `runs` and `datasets` command to use testing.

You need a registered merge publication and the converter, installed by the standard installation or with `ft engine build convert`.

### Choose a source publication

List recent merges and inspect a suitable publication.

```bash
ft datasets list --operation merge --view publications --sort time --order desc
ft datasets show --publication-id PUBLICATION_ID
```

Replace `PUBLICATION_ID` with the positive numeric **registry publication ID**. File IDs, Engine publication IDs, Forge run IDs, recipe names, and paths refer to different objects. Check the layout, instrument and coverage. Conversion operates on full committed publications, including any reconstruction context.

### Create the recipe

```bash
ft convert new my_conversion \
  --from-publication PUBLICATION_ID --target-quote USDT
ft convert show my_conversion
```

This pins the exact merge, its registry and committed interval. In an interactive terminal, creation opens the editor. Accept the generated values for this identity example. The recipe is stored under `data/.config/workflows/data_engineering/conversion/`.

| Source option | Input identity | When to use it |
| --- | --- | --- |
| `--from-publication` | Exact merged registry publication | Use an existing committed merge independently of its producing recipe |
| `--from-merge` | Merge recipe name or TOML path | Discover committed outputs related to a managed merge |
| `--from-normalize` | Normalization recipe name or TOML path | Find merges through retained normalization requests and lineage |
| `--from-acquisition` | Acquisition recipe name or TOML path | Find merges through registered raw contributions and normalized lineage |

For example, `ft convert new from_merge --from-merge getting_started --target-quote USDT` fingerprints the upstream TOML. Recipe-based creation is local. All four routes ultimately require eligible committed merges. Run the missing upstream stages separately if preparation cannot discover their outputs. For competing revisions, pin the intended publication, or use a direct binding. See [recipe selectors](../reference/configuration/conversion.md).

### Validate and prepare

```bash
ft convert validate my_conversion
ft convert prepare my_conversion --dry-run
```

Validation checks the TOML locally. Preparation resolves the guarded registry, full inputs, historical instrument metadata, references and runtime settings. A dry run can show planned Rust job paths. It creates no prepared jobs and skips Rust validation of the proposed jobs. Reuse checks can validate an earlier retained job. To retain and validate a job before running it, use `ft convert prepare my_conversion`. Inspect the selected references, potential routes, ranking evidence, and validation in the preparation report. A missing route or an ambiguous primary route blocks preparation with the affected currency and reference candidates. See [prepared conversion jobs](../reference/data-formats/prepared-conversion.md).

### Run

```bash
ft convert run my_conversion
```

A run by recipe handles preparation and can reuse verified completed work. To run a previously retained submission, pass the saved collection or individual retained job path. The [CLI reference](../reference/cli/convert.md) explains their requirements.

### Inspect from the terminal

```bash
ft runs list --operation convert
ft runs show RUN_ID
ft runs report RUN_ID
ft datasets list --view publications --operation convert
ft datasets show --output-ref OUTPUT_REF
ft datasets schema --output-ref OUTPUT_REF --part 1
ft datasets verify --output-ref OUTPUT_REF
```

Copy the Forge run ID from Runs and the full indexed output reference from execution output or Datasets. The processed input has a registry publication ID. The converted result has a durable output reference and a manifest with its conversion job ID and physical inventory. Forge indexes Engine-verified conversion outputs without catalogue registration. For this identity case, expect identity valuations on selected BTCUSDT observations. Review status totals and the verified file inventory before consumption. See [converted outputs](../reference/data-formats/publication-converted.md), [Runs](inspection/runs.md), and [Datasets](inspection/datasets.md).

For blocked preparation, unavailable valuations, or interrupted execution, see [Conversion troubleshooting](../maintenance/conversion.md).

<a id="recorded-case-bybit-combined-merge-to-usdt"></a>
<a id="verify-the-portable-result-without-a-terminal-ui"></a>

Use the [portable conversion fixture](../development/testing.md#conversion-verification) to verify standalone execution with synthetic data.
