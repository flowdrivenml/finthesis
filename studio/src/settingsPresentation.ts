import type { components } from "./schema";

type Setting = components["schemas"]["Setting"];

const DOCS_BASE = "https://flowdrivenml.github.io/finthesis/";

export const SECTION_DOCS: Record<string, { label: string; url: string }> = {
  application: {
    label: "Application configuration",
    url: DOCS_BASE + "reference/configuration/application",
  },
  normalize: {
    label: "Normalization configuration",
    url: DOCS_BASE + "reference/configuration/normalization",
  },
  merge: {
    label: "Merge configuration",
    url: DOCS_BASE + "reference/configuration/merge",
  },
  convert: {
    label: "Conversion configuration",
    url: DOCS_BASE + "reference/configuration/conversion",
  },
  pipeline: {
    label: "Pipeline configuration",
    url: DOCS_BASE + "reference/configuration/pipeline",
  },
};

const LABELS: Record<string, string> = {
  version: "Configuration version",
  schema_version: "Configuration version",
  "storage.data_root": "Data directory",
  "presentation.mode": "Progress display",
  "presentation.color": "Terminal colors",
  "presentation.editor": "Default editor",
  "http.requests_per_second": "Requests per second",
  "http.max_concurrent": "Maximum concurrent requests",
  "http.timeout_seconds": "Request timeout",
  "http.max_attempts": "Maximum attempts",
  "cache.max_bytes": "Maximum cache size",
};

const WORDS: Record<string, string> = {
  max: "Maximum",
  min: "Minimum",
  id: "ID",
  url: "URL",
  api: "API",
  http: "HTTP",
  toml: "TOML",
  json: "JSON",
  csv: "CSV",
  utc: "UTC",
  l2: "L2",
};

function humanize(segment: string): string {
  let words = segment.split("_").filter(Boolean);
  if (words[words.length - 1] === "seconds") words = words.slice(0, -1);
  if (words[words.length - 1] === "bytes") words = words.slice(0, -1);
  return words
    .map((word, index) => {
      if (word in WORDS) return WORDS[word];
      return index === 0 ? word[0].toUpperCase() + word.slice(1) : word;
    })
    .join(" ");
}

export function settingLabel(field: string): string {
  if (field in LABELS) return LABELS[field];
  const last = field.split(".").pop() ?? field;
  if (last in LABELS) return LABELS[last];
  return humanize(last);
}

function trimNumber(value: string): string {
  const num = Number(value);
  return Number.isFinite(num) ? String(num) : value;
}

function humanizeBytes(bytes: bigint): string {
  for (const [suffix, unit] of [
    ["TiB", 2n ** 40n],
    ["GiB", 2n ** 30n],
    ["MiB", 2n ** 20n],
    ["KiB", 1024n],
  ] as const) {
    if (bytes >= unit) {
      const whole = bytes / unit;
      const tenth = ((bytes * 10n) / unit) % 10n;
      return tenth === 0n
        ? `${whole} ${suffix}`
        : `${whole}.${tenth} ${suffix}`;
    }
  }
  return `${bytes} B`;
}

export function humanizeEnum(value: string): string {
  return value
    .split("_")
    .filter(Boolean)
    .map((word, index) =>
      word in WORDS
        ? WORDS[word]
        : index === 0
          ? word[0].toUpperCase() + word.slice(1)
          : word,
    )
    .join(" ");
}

export function formatSettingValue(
  field: string,
  kind: string,
  value: string,
): string {
  if (value === "Unset") return "Not set";
  if (kind === "boolean") {
    if (value === "true") return "Enabled";
    if (value === "false") return "Disabled";
    return value;
  }
  if (kind === "bytes" && /^\d+$/.test(value))
    return humanizeBytes(BigInt(value));
  if (kind === "mib" && /^\d+(\.\d+)?$/.test(value))
    return `${trimNumber(value)} MiB`;
  if (kind === "milliseconds" && /^\d+(\.\d+)?$/.test(value))
    return `${trimNumber(value)} ms`;
  if (field.endsWith("_seconds") && /^\d+(\.\d+)?$/.test(value))
    return `${trimNumber(value)} seconds`;
  if (kind === "rate" && /^\d+(\.\d+)?$/.test(value))
    return `${trimNumber(value)} requests per second`;
  if (kind === "enum") return humanizeEnum(value);
  return value;
}

export function settingValue(setting: Setting): string {
  return formatSettingValue(setting.field, setting.kind, setting.value);
}

export function choiceLabel(kind: string, value: string): string {
  if (kind === "boolean") {
    if (value === "true") return "Enabled";
    if (value === "false") return "Disabled";
  }
  if (kind === "enum") return humanizeEnum(value);
  return value;
}
