import type { Lesson, Step, Trial } from "./lesson";

const native: Step = ["100 USDT", "Native price", "inputs"];
const converted: Step = ["99.9 USDC", "Target price", "converted"];
const unavailable: Step = ["null", "Target price", "merged"];

// One external trade, with no older observation or alternative route.
// Prices are exact worked examples. Only the event-time comparison changes.
export function valuation(age: number): Trial {
  if (age <= 0) {
    return {
      label: age === 0 ? "Same time" : "Future rate",
      steps: [
        native,
        [age === 0 ? "0 s" : `+${-age} s`, "External trade", "error"],
        unavailable,
      ],
      tone: "warning",
      title: "Unavailable · no look-ahead",
      explanation:
        age === 0
          ? "The reference trade shares the source timestamp. External trades must be strictly earlier. An internal trade at the same time can qualify if its full ordering key comes first."
          : "The reference trade happens after this event. With no earlier eligible trade, the Engine retains the event and leaves its target price null.",
    };
  }
  if (age > 5) {
    return {
      label: "Stale rate",
      steps: [native, [`${age} s old`, "Limit 5 s", "error"], unavailable],
      tone: "warning",
      title: "Unavailable · event retained",
      explanation:
        "The last trade is too old. The source event stays in the output with a null target price. A publication can pass verification when it records this outcome correctly.",
    };
  }
  return {
    label: "Fresh rate",
    steps: [native, [`${age} s old`, "Reference", "research"], converted],
    tone: "success",
    title: "Converted · source preserved",
    explanation:
      (age === 5
        ? "A trade exactly five seconds old still qualifies."
        : "The earlier trade is within the five-second limit.") +
      " Multiplying 100 USDT by 0.999 USDC per USDT gives 99.9 USDC. The native price stays alongside it.",
  };
}

export const conversion: Lesson = {
  question: "Can a verified event have no valuation?",
  intro:
    "A trade in a combined timeline has a price of 100 USDT. To value it in USDC, try an external trade at 0.999 USDC per USDT with a five-second age limit.",
  trials: [
    valuation(2),
    valuation(8),
    valuation(-1),
    {
      label: "Same quote",
      steps: [
        native,
        ["1", "Identity rate", "research"],
        ["100 USDT", "Target price", "converted"],
      ],
      tone: "success",
      title: "Identity · no reference needed",
      explanation:
        "Set the target to USDT and the selected event keeps its native price at rate 1. USDT and USDC are distinct currencies.",
    },
    {
      label: "Missing rate",
      steps: [native, ["No trade", "Before event", "error"], unavailable],
      tone: "warning",
      title: "Unavailable · no observation yet",
      explanation:
        "The plan binds a reference stream, but its first trade has yet to arrive. A route can exist before it has a usable price. Automatic preparation rejects a missing route.",
    },
    {
      label: "Two legs",
      steps: [
        native,
        ["÷ 50,000", "USDT → BTC", "normalized"],
        ["× 49,950", "BTC → USDC", "normalized"],
        converted,
      ],
      tone: "success",
      title: "Converted · two eligible trades",
      explanation:
        "Divide 100 USDT by 50,000 USDT per BTC to get 0.002 BTC. Multiply by 49,950 USDC per BTC to get 99.9 USDC. Each leg needs a fresh trade.",
    },
    {
      label: "Alternative",
      steps: [
        native,
        ["Stale leg", "Via BTC", "error"],
        ["× 0.999", "Direct", "research"],
        converted,
      ],
      tone: "success",
      title: "Converted · the next route succeeds",
      explanation:
        "Here the first planned route through BTC has a stale leg. With path_policy set to all, the Engine tries the next route and uses the fresh direct trade. With primary, only the first route remains.",
    },
    {
      label: "Skipped",
      steps: [
        ["Perpetual", "Source trade", "inputs"],
        ["Spot only", "Valuation policy", "normalized"],
        ["Skipped", "Event retained", "merged"],
      ],
      tone: "info",
      title: "Skipped · outside the selection",
      explanation:
        "This combined timeline contains spot and perpetual instruments. The policy selects only spot. The Engine retains the perpetual trade without attempting to value it.",
    },
  ],
  checks: [
    [
      "Reference eligibility",
      "Each leg needs a positive trade price from the bound dataset and stream. Compare event times in nanoseconds. An external trade must be earlier. An internal trade must already have been seen with a smaller key ordered by timestamp, stream rank, task and event ordinal.",
      "/concepts/conversion",
      "Reference timing",
    ],
    [
      "Routes and alternatives",
      "Direct legs multiply by the trade price. Inverse legs divide by it. The hop limit is one to four legs. The all policy takes the first successful planned route. A path through the currencies alone cannot guarantee a valuation.",
      "/reference/data-formats/prepared-conversion",
      "Conversion policy",
    ],
    [
      "Numerical validation",
      "The Engine rebuilds the exact ratio from recorded prices and directions and checks the rate and target values. Decimal256(76, 28) allows 76 digits, including 28 after the decimal point. Halfway cases round to even.",
      "/reference/data-formats/publication-converted",
      "Target fields",
    ],
    [
      "Source preservation and provenance",
      "Compare native prices, quantities, event order and instrument identities with the original merge. For a converted trade, follow the recorded path and each leg’s dataset, stream, event key, direction and price.",
      "/workflows/conversion",
      "Inspect a conversion",
    ],
    [
      "Manifest accounting",
      "Identity, converted, unavailable and skipped counts must sum to events written. Depth levels have separate counts. Verification checks the output and its evidence. Check valuation coverage before using target prices in research.",
      "/reference/data-formats/publication-converted",
      "Read the counts",
    ],
  ],
};
