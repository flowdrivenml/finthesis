const billion = 1_000_000_000n;

export function utc(ns: string | null, compact = false) {
  if (!ns || !/^[-]?\d+$/.test(ns)) return "Unknown";
  const n = BigInt(ns);
  const part = ((n % billion) + billion) % billion;
  const base = new Date(Number((n - part) / 1_000_000n))
    .toISOString()
    .slice(0, 19)
    .replace("T", " ");
  return compact ? base : base + "." + String(part).padStart(9, "0") + "Z";
}

export function asNs(raw: string) {
  const value = raw.trim();
  if (!value) return null;
  if (/^-?\d{1,19}$/.test(value)) return value;
  const groups =
    /^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z?$/.exec(value);
  if (groups) {
    const base = groups[1] + "T" + groups[2];
    const date = new Date(base + "Z");
    if (
      !Number.isNaN(date.getTime()) &&
      date.toISOString().slice(0, 19) === base
    ) {
      return String(
        BigInt(date.getTime()) * 1_000_000n +
          BigInt((groups[3] ?? "").padEnd(9, "0")),
      );
    }
  }
  throw new Error(
    "Enter exact Unix nanoseconds or UTC in YYYY-MM-DD HH:MM:SS.fffffffffZ format.",
  );
}

export function interval(a: string, b: string) {
  const start = asNs(a),
    end = asNs(b);
  if (start && end && BigInt(start) >= BigInt(end))
    throw new Error("The exclusive end must be after the inclusive start.");
  return { start, end };
}

// Observed endpoints are inclusive. The requested interval already has an
// exclusive upper bound, so expanding it would admit an event at that bound.
export function coverageBounds(
  tracks: readonly {
    a: string | null;
    b: string | null;
    exclusiveEnd?: boolean;
  }[],
) {
  const points = tracks.flatMap(({ a, b, exclusiveEnd }) => [
    ...(a ? [BigInt(a)] : []),
    ...(b ? [BigInt(b) + (exclusiveEnd ? 0n : 1n)] : []),
  ]);
  const min = points.reduce((x, y) => (x < y ? x : y), points[0] ?? 0n);
  const max = points.reduce((x, y) => (x > y ? x : y), min + 1n);
  return { min, max, available: points.length > 0 };
}

export function size(value: string | null | undefined): string {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "—";
  if (n >= 2 ** 30) return (n / 2 ** 30).toFixed(1) + " GiB";
  if (n >= 2 ** 20) return (n / 2 ** 20).toFixed(1) + " MiB";
  if (n >= 1024) return (n / 1024).toFixed(1) + " KiB";
  return n + " B";
}

/** The UTC day of a time in nanoseconds. */
export function day(ns: string | null | undefined) {
  if (!ns || !/^-?\d+$/.test(ns)) return null;
  return new Date(Number(BigInt(ns) / 1_000_000n)).toISOString().slice(0, 10);
}
