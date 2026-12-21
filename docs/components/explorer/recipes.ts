import type { Workflow, Plan } from "./model";

// Pipeline always performs acquisition, normalization and merge. Missing
// option tables select defaults, so shorter paths need standalone recipes.
export function recipes(workflow: Workflow, plan: Plan) {
  if (workflow.source !== "exchange" || Object.keys(plan.errors).length)
    return [];
  const requests = workflow.inputs.flatMap((input) =>
    input.feeds.map((feed) =>
      [
        "[[requests]]",
        'exchange = "' + input.venue + '"',
        'instrument_type = "' +
          (input.market === "linear" ? "perpetual" : "spot") +
          '"',
        'market_category = "' + input.market + '"',
        'data_type = "' + feed + '"',
        'scope = { kind = "instrument", identifier = "' + input.symbol + '" }',
      ].join("\n"),
    ),
  );
  const pipeline = plan.available.includes("merged");
  const parts = [
    "version = " + (pipeline ? "2" : "1"),
    "[interval]\nstart = 2026-10-27T00:00:00Z\nend = 2026-10-30T00:00:00Z",
    ...requests,
  ];
  if (plan.last === "converted")
    parts.push(
      '[convert]\ntarget_quote = "' +
        workflow.target +
        '"\nmax_staleness_ns = 60000000000',
    );
  const text = parts.join("\n\n") + "\n";
  if (pipeline) return [{ name: "Pipeline", text }];
  const files = [{ name: "Acquisition", text }];
  if (plan.last === "normalized") files.push({ name: "Normalization", text });
  return files;
}
