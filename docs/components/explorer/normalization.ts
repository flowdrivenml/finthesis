import type { Lesson, Step, Trial } from "./lesson";

// The consecutive sequence contract is the example in docs/content/concepts/depth.md.
// Recovery and initial synchronization are exercised in normalize/reconcile/disk_tests.rs.
const book: Step[] = [
  ["10", "Snapshot", "normalized"],
  ["11", "Update"],
  ["12", "Update"],
];

export const normalization: Lesson = {
  question: "What if update 13 never arrives?",
  intro:
    "This example feed numbers each order book update consecutively. A snapshot establishes the starting state.",
  initial: 1,
  trials: [
    {
      label: "Complete feed",
      steps: [
        ...book,
        ["13", "Update", "research"],
        ["14", "Update"],
        ["15", "Update"],
      ],
      tone: "success",
      title: "The sequence is continuous",
      explanation:
        "Each update follows its predecessor. The Engine also checks the decoded levels, event times and quantity transformations.",
    },
    {
      label: "Missing update",
      steps: [
        ...book,
        ["13", "Missing", "error"],
        ["14", "Gap found", "error"],
        ["15", "Unread"],
      ],
      tone: "error",
      title: "Strict policy stops this job",
      explanation:
        "Update 14 exposes a gap after 12. The last known book cannot establish the state at 14. With sequence_gap set to fail, this job cannot publish.",
    },
    {
      label: "New snapshot",
      steps: [
        ...book,
        ["13", "Missing", "error"],
        ["14", "Rejected", "merged"],
        ["15", "Snapshot", "research"],
      ],
      tone: "warning",
      title: "A new segment can start at 15",
      explanation:
        "Here the rule tolerates one gap. The Engine rejects update 14 and resumes from an authoritative snapshot at 15. The missing history stays unknown and the result is degraded.",
    },
    {
      label: "No snapshot",
      question: "Can an update start a book?",
      intro:
        "A recording starts with two incremental updates. The initial snapshot is absent.",
      steps: [
        ["10", "Absent", "error"],
        ["11", "Rejected", "error"],
        ["12", "Unread"],
      ],
      tone: "error",
      title: "An update needs a starting book",
      explanation:
        "The Engine cannot apply update 11. The strict missing_snapshot rule stops the job. A loss allowance alone cannot establish the missing levels.",
    },
    {
      label: "Duplicate",
      question: "Are these trades the same event?",
      intro:
        "Two recordings cover the same market. Their profile declares trade IDs that are comparable across sources.",
      steps: [
        ["A", "Trade 1", "inputs"],
        ["B", "Trade 1", "normalized"],
        ["B", "Trade 2", "inputs"],
        ["2", "Rows kept", "research"],
      ],
      tone: "success",
      title: "One verified duplicate, no lost trades",
      explanation:
        "Both copies of trade 1 agree on the canonical values, so the Engine writes it once. Equal timestamps alone cannot prove a duplicate.",
    },
    // normalize/reconcile/policy_tests.rs exercises this nested overlap
    // with three unverified exclusions and an earlier-source preference.
    {
      label: "Source loss",
      question: "Which trades count as lost?",
      intro:
        "Source A starts earlier and covers B’s entire interval. Neither recording supplies reliable trade IDs.",
      steps: [
        ["A", "3 trades", "inputs"],
        ["B", "3 in overlap", "normalized"],
        ["3", "Excluded", "merged"],
        ["3", "Rows kept", "research"],
      ],
      tone: "warning",
      title: "Excluding an unverified trade consumes the loss budget",
      explanation:
        "Here prefer_source keeps A. An explicit loss policy allows three unverified exclusions and marks the result degraded. A cap of two would fail.",
    },
    {
      label: "Time reversal",
      question: "Can trade time move backwards?",
      intro:
        "Read three trade timestamps in source order. The integrity rule and the trade ordering policy both apply.",
      steps: [
        ["100 ns", "Trade 1", "inputs"],
        ["120 ns", "Trade 2", "normalized"],
        ["110 ns", "Trade 3", "error"],
      ],
      tone: "error",
      title: "Trade 3 moves back by 10 ns",
      explanation:
        "The source reports 110 ns after the Engine accepts 120 ns. A strict timestamp_regression rule fails here. Bounded trade reordering also requires a policy that tolerates the anomaly.",
    },
    {
      label: "Contract units",
      question: "How much BTC do ten contracts represent?",
      intro:
        "The historical specification for this linear contract gives a value of 0.01 BTC per contract. The trade price is 85,000 USDT per BTC.",
      steps: [
        ["10", "Contracts", "inputs"],
        ["0.01 BTC", "Per contract", "normalized"],
        ["0.10 BTC", "Base", "research"],
        ["8,500", "USDT", "research"],
      ],
      tone: "info",
      title: "The historical specification determines quantity",
      explanation:
        "Multiply the contract count by the contract value, then by the price to obtain 8,500 USDT. Preparation needs applicable contract terms covering the archive interval.",
    },
  ],
  checks: [
    [
      "Seven integrity policy categories",
      "Trades and depth use parse_failure, invalid_record, timestamp_regression and transformation_failure. Depth checks missing_snapshot and, for sequenced updates, sequence_gap. The Engine reserves invalid_book for explicit book invariants. Invalid levels count under invalid_record.",
      "/reference/configuration/normalization-runtime",
      "Normalization policy rules",
    ],
    [
      "Strict failure and bounded loss",
      "A fail rule rejects the first violation. A degrade rule needs a limit. Counts apply across the job. Rates can also apply per file, stream or UTC time window. A gap counts a failed continuity check, regardless of how many updates are missing.",
      "/concepts/depth",
      "Order book reconstruction",
    ],
    [
      "Profiles, units and timestamps",
      "The profile maps the source schema, side, quantity and time units. Historical specifications supply contract terms. Canonical Parquet stores event times in Unix nanoseconds and prices and quantities as Decimal256 with scale 28.",
      "/workflows/normalization/author-profile",
      "Normalization profiles",
    ],
    [
      "Reconciliation and source ownership",
      "Compare accepted and rejected records with the source ranges that contributed rows. The Engine counts verified duplicates separately from exclusions. A source preference can exclude unique observations only within its loss limits.",
      "/concepts/normalization",
      "Source reconciliation",
    ],
    [
      "Depth indexes and reconstruction",
      "A depth index links each observation to a span of canonical Parquet rows. The span can be empty or contain many levels. A new snapshot can establish a segment boundary. Rotating a file does not reset the book.",
      "/reference/data-formats/publication-normalized",
      "Normalized publications",
    ],
    [
      "Resource limits",
      "Memory, scratch space, open files and work limits can block or stop a job even with clean input. A loss allowance cannot authorize exceeding resource limits.",
      "/reference/data-formats/prepared-normalization",
      "Prepared normalization jobs",
    ],
  ],
};

// engine/src/lab/normalize/metrics/policy.rs, evaluate_integrity_policy:
// enabled sequence_gap, action = "degrade", max_count only. The count is
// job-wide. Equality is allowed. Other checks and recovery still apply.
export function policy(violations: number, limit: number): Trial {
  const clean = violations === 0;
  const failed = violations > limit;
  const status = clean ? "Clean" : failed ? "Failed" : "Degraded";
  return {
    label: "Gap limit",
    steps: [
      [String(violations), "Gap checks failed", "normalized"],
      [String(limit), "max_count"],
      [
        status,
        "Policy result",
        clean ? "research" : failed ? "error" : "merged",
      ],
    ],
    tone: clean ? "success" : failed ? "error" : "warning",
    title: status + " · sequence_gap",
    explanation: clean
      ? "No continuity check failed. This rule records no loss. The job still has to pass its other checks."
      : failed
        ? "The violation count exceeds max_count. This normalization job cannot publish, even if a later snapshot restores the book."
        : "The count is within the limit, including equality. The degrade rule records the gaps. Reconstruction still requires a valid starting state for each new segment.",
  };
}
