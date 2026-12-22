/** Readable financial and temporal formatting without discarding exact raw values. */

export function formatDecimal(
  raw: string | undefined | null,
  options: { compact?: boolean; maxDecimals?: number } = {},
): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "—";
  const num = Number(raw);
  if (!Number.isFinite(num)) return raw;
  const abs = Math.abs(num);
  if (options.compact) {
    if (abs >= 1e12) return (num / 1e12).toFixed(2) + "T";
    if (abs >= 1e9) return (num / 1e9).toFixed(2) + "B";
    if (abs >= 1e6) return (num / 1e6).toFixed(2) + "M";
    if (abs >= 1e3) return (num / 1e3).toFixed(2) + "K";
  }
  const maxDecimals =
    options.maxDecimals ??
    (abs >= 1000 ? 2 : abs >= 1 ? 4 : abs >= 0.01 ? 6 : 8);
  return num.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: maxDecimals,
  });
}

export function formatPrice(raw: string | undefined | null): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "—";
  const num = Number(raw);
  if (!Number.isFinite(num)) return raw;
  const abs = Math.abs(num);
  if (abs === 0) return "0";
  const maxDecimals = abs >= 1000 ? 2 : abs >= 1 ? 4 : abs >= 0.001 ? 6 : 8;
  return num.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: maxDecimals,
  });
}

export function formatPercent(raw: string | undefined | null): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "—";
  const num = Number(raw);
  if (!Number.isFinite(num)) return raw;
  return (num * 100).toFixed(4).replace(/\.?0+$/, "") + "%";
}

export function formatExactOrDash(raw: string | undefined | null): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "—";
  return raw;
}

export function formatNsDate(raw: string | undefined | null): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "—";
  try {
    const ns = BigInt(raw);
    const ms = Number(ns / 1_000_000n);
    if (!Number.isFinite(ms)) return "—";
    return new Date(ms).toISOString().slice(0, 10);
  } catch {
    return "—";
  }
}

export function formatUtcTimestamp(raw: string | undefined | null): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "—";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  return date.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

export function formatRelativeTime(
  raw: string | undefined | null,
  now = Date.now(),
): string {
  if (raw === undefined || raw === null || raw.trim() === "") return "Never";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  const diffSeconds = Math.max(0, Math.round((now - date.getTime()) / 1000));
  if (diffSeconds < 45) return "just now";
  const minutes = Math.round(diffSeconds / 60);
  if (minutes < 60)
    return `${minutes} ${minutes === 1 ? "minute" : "minutes"} ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} ${hours === 1 ? "hour" : "hours"} ago`;
  const days = Math.round(hours / 24);
  return `${days} ${days === 1 ? "day" : "days"} ago`;
}

export const EXCHANGE_LABELS: Record<string, string> = {
  bybit: "Bybit",
  binance: "Binance",
  okx: "OKX",
  bitget: "Bitget",
  gateio: "Gate.io",
};

export function exchangeLabel(code: string | undefined | null): string {
  if (!code) return "—";
  return EXCHANGE_LABELS[code.toLowerCase()] ?? code;
}

export function marketLabel(code: string | undefined | null): string {
  if (!code) return "—";
  return code.charAt(0).toUpperCase() + code.slice(1);
}

export function statusLabel(code: string | undefined | null): string {
  if (!code) return "—";
  const lower = code.toLowerCase();
  if (["active", "trading", "live", "tradable", "online"].includes(lower))
    return "Active";
  return code.charAt(0).toUpperCase() + code.slice(1).toLowerCase();
}

export function isActiveStatus(code: string | undefined | null): boolean {
  if (!code) return false;
  return ["active", "trading", "live", "tradable", "online"].includes(
    code.toLowerCase(),
  );
}
