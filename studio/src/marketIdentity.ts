// Shared canonical financial market identity and exact-nanosecond UTC
// presentation utilities. Never converts absolute nanosecond timestamps to
// floating-point JS numbers and never fabricates missing metadata or margin
// eligibility.

export type MarketMember = {
  instrument_id?: string | null;
  symbol?: string | null;
  exchange?: string | null;
  market_category?: string | null;
  instrument_type?: string | null;
  kind?: string | null;
  data_types?: readonly string[] | null;
};

export type CanonicalInstrument = {
  key: string;
  instrument_id: string | null;
  symbol: string | null;
  exchange: string | null;
  market_category: string | null;
  instrument_type: string | null;
  market_label: string;
  data_types: string[];
};

const BILLION = 1_000_000_000n;

function titleWord(raw: string): string {
  const cleaned = raw.trim().replace(/_/g, " ");
  if (!cleaned) return "";
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1).toLowerCase();
}

export function formatExchange(value: string | null | undefined): string {
  const raw = value?.trim();
  if (!raw) return "—";
  const lower = raw.toLowerCase();
  const known: Record<string, string> = {
    binance: "Binance",
    bybit: "Bybit",
    okx: "OKX",
    deribit: "Deribit",
    kraken: "Kraken",
    coinbase: "Coinbase",
    bitget: "Bitget",
    htx: "HTX",
    kucoin: "KuCoin",
    mexc: "MEXC",
  };
  return known[lower] ?? titleWord(raw);
}

export function formatDataType(value: string | null | undefined): string {
  const raw = value?.trim();
  if (!raw) return "—";
  const lower = raw.toLowerCase();
  if (lower === "trade" || lower === "trades") return "Trades";
  if (lower === "depth" || lower === "order_book_l2" || lower === "l2") {
    return "Depth";
  }
  return titleWord(raw);
}

export function formatMarketLabel(
  marketCategory: string | null | undefined,
  instrumentType: string | null | undefined,
): string {
  const cat = marketCategory?.trim().toLowerCase() ?? "";
  const type = instrumentType?.trim().toLowerCase() ?? "";
  if (!cat && !type) return "—";
  if (cat === "spot" && (type === "spot" || !type)) return "Spot";
  if (!cat && type === "spot") return "Spot";
  if (cat && type) {
    if (cat === type) return titleWord(cat);
    const typeWord = type.replace(/_/g, " ").toLowerCase();
    return `${titleWord(cat)} ${typeWord}`;
  }
  return titleWord(cat || type);
}

export function canonicalInstrumentKey(entry: MarketMember): string {
  return JSON.stringify([
    (entry.exchange ?? "").trim().toLowerCase(),
    (entry.instrument_id ?? "").trim(),
    (entry.symbol ?? "").trim(),
    (entry.market_category ?? "").trim().toLowerCase(),
    (entry.instrument_type ?? "").trim().toLowerCase(),
  ]);
}

export function groupCanonicalInstruments(
  entries: readonly MarketMember[],
): CanonicalInstrument[] {
  const map = new Map<
    string,
    {
      instrument_id: string | null;
      symbol: string | null;
      exchange: string | null;
      market_category: string | null;
      instrument_type: string | null;
      kinds: Set<string>;
    }
  >();

  for (const entry of entries) {
    const key = canonicalInstrumentKey(entry);
    let bucket = map.get(key);
    if (!bucket) {
      bucket = {
        instrument_id: entry.instrument_id?.trim() || null,
        symbol: entry.symbol?.trim() || null,
        exchange: entry.exchange?.trim() || null,
        market_category: entry.market_category?.trim() || null,
        instrument_type: entry.instrument_type?.trim() || null,
        kinds: new Set<string>(),
      };
      map.set(key, bucket);
    }
    if (entry.kind?.trim()) {
      bucket.kinds.add(formatDataType(entry.kind));
    }
    if (Array.isArray(entry.data_types)) {
      for (const dt of entry.data_types) {
        if (dt?.trim()) bucket.kinds.add(formatDataType(dt));
      }
    }
  }

  return Array.from(map.entries())
    .map(([key, bucket]) => ({
      key,
      instrument_id: bucket.instrument_id,
      symbol: bucket.symbol,
      exchange: bucket.exchange,
      market_category: bucket.market_category,
      instrument_type: bucket.instrument_type,
      market_label: formatMarketLabel(
        bucket.market_category,
        bucket.instrument_type,
      ),
      data_types: Array.from(bucket.kinds).sort((a, b) => a.localeCompare(b)),
    }))
    .sort((a, b) =>
      [a.symbol ?? "", a.exchange ?? "", a.market_label, a.instrument_id ?? ""]
        .join("\0")
        .localeCompare(
          [
            b.symbol ?? "",
            b.exchange ?? "",
            b.market_label,
            b.instrument_id ?? "",
          ].join("\0"),
        ),
    );
}

export function summarizeMarkets(
  instruments: readonly MarketMember[],
  fallbackCategory?: string | null,
  fallbackType?: string | null,
): string {
  if (instruments.length === 1) {
    const only = instruments[0];
    return formatMarketLabel(only.market_category, only.instrument_type);
  }
  if (instruments.length > 1) {
    const labels = new Set<string>();
    const categories = new Set<string>();
    for (const item of instruments) {
      const cat = item.market_category?.trim().toLowerCase() ?? "";
      const type = item.instrument_type?.trim().toLowerCase() ?? "";
      if (cat) categories.add(titleWord(cat));
      else if (type) categories.add(titleWord(type));
      const full = formatMarketLabel(
        item.market_category,
        item.instrument_type,
      );
      if (full !== "—") labels.add(full);
    }
    if (labels.size === 1) return Array.from(labels)[0];
    if (categories.size > 0) {
      const order: Record<string, number> = { Spot: 0, Linear: 1, Inverse: 2 };
      return Array.from(categories)
        .sort((a, b) => {
          const oa = order[a] ?? 99;
          const ob = order[b] ?? 99;
          return oa !== ob ? oa - ob : a.localeCompare(b);
        })
        .join(", ");
    }
    return "—";
  }
  return formatMarketLabel(fallbackCategory, fallbackType);
}

export function summarizeDataTypes(
  instruments: readonly MarketMember[],
  fallbackDataType?: string | null,
): string {
  const kinds = new Set<string>();
  for (const item of instruments) {
    if (item.kind) kinds.add(formatDataType(item.kind));
    if (item.data_types) {
      for (const dt of item.data_types) kinds.add(formatDataType(dt));
    }
  }
  if (kinds.size > 0) return Array.from(kinds).sort().join(", ");
  if (!fallbackDataType?.trim()) return "—";
  const parts = fallbackDataType
    .split(",")
    .map((p) => formatDataType(p))
    .filter((p) => p !== "—");
  return parts.length ? Array.from(new Set(parts)).sort().join(", ") : "—";
}

export function summarizeExchanges(
  instruments: readonly MarketMember[],
  fallbackExchange?: string | null,
): string {
  const seen = new Set<string>();
  for (const item of instruments) {
    if (item.exchange?.trim()) seen.add(formatExchange(item.exchange));
  }
  if (seen.size > 0) return Array.from(seen).sort().join(", ");
  if (!fallbackExchange?.trim()) return "—";
  const parts = fallbackExchange
    .split(",")
    .map((p) => formatExchange(p))
    .filter((p) => p !== "—");
  return parts.length ? Array.from(new Set(parts)).sort().join(", ") : "—";
}

export function formatEventCount(
  value: string | number | null | undefined,
): string {
  if (value === null || value === undefined || value === "") return "—";
  const raw = String(value).trim();
  if (!/^-?\d+$/.test(raw)) return "—";
  try {
    return BigInt(raw).toLocaleString("en-US");
  } catch {
    return raw;
  }
}

function splitUtcParts(ns: string | null | undefined): {
  date: string;
  timeMs: string;
  exact: string;
} | null {
  if (!ns || !/^-?\d+$/.test(ns.trim())) return null;
  const n = BigInt(ns.trim());
  const subsec = ((n % BILLION) + BILLION) % BILLION;
  const epochSeconds = (n - subsec) / BILLION;
  const msTotal = epochSeconds * 1000n + subsec / 1_000_000n;
  const dateObj = new Date(Number(msTotal));
  if (Number.isNaN(dateObj.getTime())) return null;
  const iso = dateObj.toISOString(); // YYYY-MM-DDTHH:mm:ss.sssZ
  const date = iso.slice(0, 10);
  const timeBase = iso.slice(11, 19);
  const millis = String(subsec / 1_000_000n).padStart(3, "0");
  const nanos = String(subsec).padStart(9, "0");
  return {
    date,
    timeMs: `${timeBase}.${millis}`,
    exact: `${date} ${timeBase}.${nanos}Z`,
  };
}

export function exactUtc(ns: string | null | undefined): string {
  return splitUtcParts(ns)?.exact ?? "—";
}

export function sharedUtcDate(
  timestamps: readonly (string | null | undefined)[],
): string | null {
  const dates = new Set<string>();
  for (const ts of timestamps) {
    const parts = splitUtcParts(ts);
    if (parts) dates.add(parts.date);
  }
  return dates.size === 1 ? Array.from(dates)[0] : null;
}

export function formatStreamTimestamp(
  ns: string | null | undefined,
  sharedDate: string | null,
): string {
  const parts = splitUtcParts(ns);
  if (!parts) return "—";
  if (sharedDate && parts.date === sharedDate) return parts.timeMs;
  return `${parts.date} ${parts.timeMs}`;
}

export function compareNs(
  a: string | null | undefined,
  b: string | null | undefined,
): number {
  const va = a && /^-?\d+$/.test(a.trim()) ? BigInt(a.trim()) : null;
  const vb = b && /^-?\d+$/.test(b.trim()) ? BigInt(b.trim()) : null;
  if (va === null && vb === null) return 0;
  if (va === null) return 1;
  if (vb === null) return -1;
  return va < vb ? -1 : va > vb ? 1 : 0;
}
