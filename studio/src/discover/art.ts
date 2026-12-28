/** Which drawing belongs to each developer profile and each category. This is
 * the one list; a profile never shows the same drawing for two categories. */
import { printNames, type ColourSet, type Print } from "../covers/art/index.ts";
import { random } from "../covers/draw.ts";

/** One Studio colour set for each group, in the order of the groups. */
const groupColours: Record<string, ColourSet> = {
  "Quantitative research": "mint",
  "Trading and execution": "blush",
  "Data engineering": "sage",
  "Strategies and simulation": "mist",
  "Pricing and risk": "pine",
  "Infrastructure and platforms": "stone",
};
export const coloursFor = (group: string): ColourSet =>
  groupColours[group] ?? "mint";

export const profileArt: Record<string, Print> = {
  "quantitative-developer": "bells",
  "financial-ml-engineer": "network",
  "research-platform-engineer": "slabs",
  "hft-developer": "speed",
  "execution-algorithm-developer": "slices",
  "market-microstructure-developer": "depth",
  "market-data-engineer": "streams",
  "financial-data-engineer": "drums",
  "defi-developer": "honeycomb",
  "algorithmic-trading-developer": "candles",
  "backtesting-engine-developer": "rewind",
  "retail-trading-developer": "peaks",
  "derivatives-pricing-developer": "options",
  "risk-engine-developer": "umbrella",
  "portfolio-optimization-developer": "pie",
  "trading-infrastructure-engineer": "bridge",
  "fpga-developer": "chip",
  "trading-platform-developer": "windows",
  // Not in the design.
  "ai-trading-engineer": "robot",
  "options-analytics-developer": "wave",
  "crypto-trading-developer": "funding",
  "fundamental-research-developer": "book",
  "prediction-market-developer": "dice",
};

export const categoryArt: Record<string, Print> = {
  "academic-implementations": "book",
  "ai-trading-agents": "robot",
  "algorithmic-trading": "candles",
  "alpha-factors": "peaks",
  "alternative-data": "network",
  "anomaly-detection": "lens",
  arbitrage: "basis",
  "automatic-differentiation": "spread",
  backtesting: "rewind",
  bayesian: "bells",
  "betting-exchanges": "scales",
  "causal-inference": "scales",
  "company-filings": "book",
  "copy-trading": "network",
  "crypto-derivatives": "funding",
  "curated-lists": "stars",
  "data-validation": "gaps",
  dataframes: "slabs",
  "deep-learning": "slabs",
  "defi-protocols": "honeycomb",
  derivatives: "options",
  "distributed-computing": "globe",
  "earnings-events": "clock",
  educational: "book",
  "energy-trading": "bolt",
  "event-forecasting": "clock",
  "exchange-connectors": "bridge",
  "execution-algorithms": "slices",
  "experiment-tracking": "rewind",
  "explainable-ai": "impact",
  "feature-engineering": "slices",
  "feature-stores": "drums",
  "finance-mcp": "bridge",
  "chart-patterns": "lens",
  "financial-charting": "candles",
  "financial-datasets": "drums",
  "financial-econometrics": "spread",
  "financial-llms": "book",
  "financial-machine-learning": "network",
  "financial-news": "stars",
  "financial-sentiment": "wave",
  "financial-terminals": "chip",
  "fixed-income": "funding",
  "forex-trading": "globe",
  "fpga-networking": "streams",
  "fpga-trading": "chip",
  "fundamental-analysis": "scales",
  "futures-commodities": "candles",
  "gpu-acceleration": "honeycomb",
  "grid-dca": "gaps",
  "hdl-design": "windows",
  "high-frequency-trading": "speed",
  "high-level-synthesis": "slabs",
  "high-performance-computing": "rocket",
  "kernel-bypass-networking": "streams",
  lakehouse: "windows",
  "low-latency": "bolt",
  "machine-learning": "windows",
  "macro-data": "globe",
  "market-alerts": "lighthouse",
  "market-data": "streams",
  "market-data-protocols": "tape",
  "market-making": "spread",
  "market-microstructure": "depth",
  "market-simulation": "dice",
  "market-tui": "bolt",
  "matching-engines": "basis",
  "mathematical-solvers": "impact",
  messaging: "planes",
  metatrader: "windows",
  mev: "speed",
  "model-serving": "bridge",
  "monte-carlo": "dice",
  "news-trading": "planes",
  "notebook-tooling": "windows",
  "numerical-computing": "chip",
  observability: "lighthouse",
  "onchain-analytics": "network",
  optimization: "target",
  "options-analytics": "tape",
  "order-flow-analytics": "tape",
  "order-management": "slabs",
  "paper-trading": "dice",
  "performance-analytics": "bells",
  "performance-engineering": "impact",
  "pine-script": "peaks",
  "portfolio-optimization": "pie",
  "portfolio-trackers": "slices",
  "prediction-market-apis": "bridge",
  "prediction-market-bots": "robot",
  "prediction-market-data": "lens",
  "prediction-markets": "dice",
  "quantitative-finance": "bells",
  "query-engines": "chip",
  "reinforcement-learning": "rewind",
  "research-notebooks": "windows",
  "risk-engines": "windows",
  "risk-management": "umbrella",
  "rl-trading": "rewind",
  "signal-processing": "wave",
  "smart-contracts": "lock",
  "social-sentiment": "globe",
  "statistical-arbitrage": "scales",
  statistics: "basis",
  "stock-screeners": "lens",
  "strategy-libraries": "slabs",
  "strategy-validation": "target",
  "stream-processing": "wave",
  "technical-indicators": "spread",
  "time-series": "clock",
  "time-series-databases": "clock",
  "trading-bots": "robot",
  "trading-journals": "book",
  "trading-terminals": "windows",
  "trend-momentum": "peaks",
  visualization: "pie",
  "volatility-modelling": "wave",
  "workflow-orchestration": "gears",
};

/** A drawing for each of a profile's categories, none used twice. Categories
 * and profiles the reader added get one from their name. */
export function drawingsFor(categories: string[]) {
  const used = new Set<Print>();
  return categories.map((id): [string, Print] => {
    let art = Object.hasOwn(categoryArt, id) ? categoryArt[id] : undefined;
    if (!art || used.has(art)) {
      const free = printNames.filter((name) => !used.has(name));
      const from = free.length ? free : printNames;
      art = from[Math.floor(random(id)() * from.length)];
    }
    used.add(art);
    return [id, art];
  });
}

export const artOfProfile = (id: string): Print =>
  Object.hasOwn(profileArt, id)
    ? profileArt[id]
    : drawingsFor(["profile " + id])[0][1];
