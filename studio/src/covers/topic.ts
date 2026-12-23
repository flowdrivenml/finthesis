/** Which illustration a notebook gets. A cover is decoration, never a result. */
export const topics = {
  gaps: ["Coverage", "gap coverage missing quality integrity"],
  funding: ["Funding", "funding carry"],
  basis: ["Basis", "basis perp spot pair cointegration arbitrage"],
  impact: ["Impact", "slippage impact cost execution fill"],
  spread: ["Spread", "spread hour season heatmap"],
  depth: ["Order book", "depth book imbalance liquidity queue"],
  tape: ["Trade flow", "trade flow vwap volume tape tick"],
} as const;

export type Topic = keyof typeof topics;
export const topicNames = Object.keys(topics) as Topic[];
export const isTopic = (value: unknown): value is Topic =>
  typeof value === "string" && Object.hasOwn(topics, value);

export function words(name: string): string[] {
  return name
    .replace(/\.(py|ipynb)$/i, "")
    .toLowerCase()
    .split(/[\s_-]+/)
    .filter(Boolean);
}

/** The first topic, in table order, with a whole word (or plural) in the name. */
export function matchTopic(name: string): Topic | undefined {
  const found = words(name);
  return topicNames.find((topic) =>
    topics[topic][1]
      .split(" ")
      .some((key) =>
        found.some(
          (word) => word === key || word === key + "s" || word === key + "es",
        ),
      ),
  );
}

export function topicFor(name: string, chosen?: string | null): Topic {
  return isTopic(chosen) ? chosen : (matchTopic(name) ?? "tape");
}
