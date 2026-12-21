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
