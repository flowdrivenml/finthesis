import type { Workflow, Plan } from "./model";

export interface Settings {
  ordering: "auto" | "causal" | "chronological";
  age: 5 | 60 | 300;
}
export const defaults: Settings = { ordering: "auto", age: 60 };
const start = "2026-10-27T00:00:00Z";
const end = "2026-10-30T00:00:00Z";
const quote = (value: string) => JSON.stringify(value);
export const hasDepth = (workflow: Workflow) =>
  workflow.inputs.some((input) => input.feeds.includes("order_book_l2"));

// Pipeline always performs acquisition, normalization and merge. Missing
// option tables select defaults, so shorter paths need standalone recipes.
export function recipes(workflow: Workflow, plan: Plan, settings = defaults) {
  if (workflow.source !== "exchange" || Object.keys(plan.errors).length)
    return [];
  const requests = workflow.inputs.flatMap((input) =>
    input.feeds.map((feed) =>
      [
        "[[requests]]",
        "exchange = " + quote(input.venue),
        "instrument_type = " +
          quote(input.market === "linear" ? "perpetual" : "spot"),
        "market_category = " + quote(input.market),
        "data_type = " + quote(feed),
        'scope = { kind = "instrument", identifier = ' +
          quote(input.symbol) +
          " }",
      ].join("\n"),
    ),
  );
  const pipeline = plan.available.includes("merged");
  const parts = [
    "version = " + (pipeline ? "2" : "1"),
    `[interval]\nstart = ${start}\nend = ${end}`,
    ...requests,
  ];
  if (pipeline && settings.ordering !== "auto")
    parts.push("[merge]\ntimeline_ordering = " + quote(settings.ordering));
  if (plan.last === "converted")
    parts.push(
      "[convert]\ntarget_quote = " +
        quote(workflow.target) +
        "\nmax_staleness_ns = " +
        settings.age * 1e9,
    );
  const text = parts.join("\n\n") + "\n";
  if (pipeline) return [{ name: "Pipeline", text }];
  const files = [{ name: "Acquisition", text }];
  if (plan.last === "normalized") files.push({ name: "Normalization", text });
  return files;
}

// Only called for valid exchange plans. Review and execution stay separate
// so pasting a preview into a reactive notebook cannot start a download.
export function examples(workflow: Workflow, plan: Plan, settings = defaults) {
  const pipeline = plan.available.includes("merged");
  const normalized = plan.last === "normalized";
  const converted = plan.last === "converted";
  const python = [
    "from forge.workflows import Workflows",
    "",
    "ft = Workflows.open()",
    "recipe = (",
    "    ft.pipeline()",
  ];
  const cli = [`# ${start} to ${end} (exclusive)`];
  workflow.inputs.forEach(({ venue, market, symbol, feeds }, i) => {
    cli.push(`# ${venue} ${market} ${symbol} · ${feeds.join(", ")}`);
    python.push(
      i === 0 ? "    .acquire(" : "    .include(",
      `        exchange=${quote(venue)}, market=${quote(market)},`,
      `        instruments=[${quote(symbol)}],`,
      `        streams=[${feeds.map(quote).join(", ")}],`,
    );
    if (i === 0)
      python.push(`        start=${quote(start)}, end=${quote(end)},`);
    python.push("    )");
  });
  if (pipeline) {
    cli.push("# Merge order · " + settings.ordering);
    python.push(
      "    .normalize()",
      settings.ordering === "auto"
        ? "    .merge()"
        : `    .merge(timeline_ordering=${quote(settings.ordering)})`,
    );
    if (converted) {
      cli.push(
        `# Target ${workflow.target} · reference age ≤ ${settings.age} s`,
      );
      python.push(
        `    .convert(target=${quote(workflow.target)}, max_staleness_ns=${settings.age}_000_000_000)`,
      );
    }
  } else python.push("    .acquisition()");
  python.push(")");
  if (normalized) {
    python.push(
      'normalization = ft.parse("normalize", recipe.to_toml())',
      "await normalization.validate()",
    );
  }
  python.push(
    "plan = await recipe.plan()",
    "print(plan.status, plan.blockers)",
  );
  if (pipeline || normalized)
    cli.push("ft normalize config show --section integrity_policy");
  if (pipeline)
    cli.push("ft pipeline validate explorer", "ft pipeline plan explorer");
  else {
    cli.push("ft acquisition validate explorer");
    if (normalized) cli.push("ft normalize validate explorer");
    cli.push("ft acquisition plan explorer --cache-only");
  }
  const run = "(await recipe.run()).require_success()";
  return {
    Python: {
      review: python.join("\n") + "\n",
      run: normalized
        ? `raw = ${run}\nresult = (await normalization.run()).require_success()\n`
        : `result = ${run}\n`,
    },
    CLI: {
      review: cli.join("\n") + "\n",
      run: pipeline
        ? "ft pipeline run explorer\n"
        : normalized
          ? "ft acquisition download explorer &&\n    ft normalize execute explorer\n"
          : "ft acquisition download explorer\n",
    },
  };
}
