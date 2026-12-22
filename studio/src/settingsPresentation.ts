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
  mb: "MiB",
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

export const APPLICATION_ORDER = [
  "http.requests_per_second",
  "http.max_concurrent",
  "http.timeout_seconds",
  "http.max_attempts",
  "storage.data_root",
  "presentation.mode",
  "presentation.color",
  "presentation.editor",
  "version",
];

const GROUP_ORDER = [
  "Network and acquisition",
  "Execution and parallelism",
  "Memory management",
  "Temporary storage",
  "Processing",
  "Output and compression",
  "Integrity",
  "Storage",
  "Presentation",
  "General",
  "Advanced",
];

export function settingGroup(field: string): string {
  const last = field.split(".").pop() ?? field;
  if (field.startsWith("http.")) return "Network and acquisition";
  if (field.startsWith("storage.")) return "Storage";
  if (field.startsWith("presentation.")) return "Presentation";
  if (last === "schema_version" || last === "version") return "General";
  if (/worker|parallel|thread|concurren/i.test(last))
    return "Execution and parallelism";
  if (/memory|bytes|mib|budget/i.test(last)) return "Memory management";
  if (/scratch|temp|tmp/i.test(last)) return "Temporary storage";
  if (/compress|output|format/i.test(last)) return "Output and compression";
  if (/integrity|verif|checksum|hash/i.test(last)) return "Integrity";
  if (/batch|chunk|block|window|lookback/i.test(last)) return "Processing";
  return "Processing";
}

export function settingPriority(field: string): number {
  const index = APPLICATION_ORDER.indexOf(field);
  if (index >= 0) return index;
  const group = GROUP_ORDER.indexOf(settingGroup(field));
  return 100 + (group < 0 ? 50 : group) * 10;
}

export function sortSettings(settings: Setting[]): Setting[] {
  return [...settings].sort(
    (a, b) =>
      settingPriority(a.field) - settingPriority(b.field) ||
      a.field.localeCompare(b.field),
  );
}

export type ControlKind =
  "boolean" | "select" | "bytes" | "duration" | "integer" | "decimal" | "text";

export function controlKind(setting: Setting): ControlKind {
  if (setting.kind === "boolean") return "boolean";
  if (setting.kind === "enum" || setting.choices.length > 1) return "select";
  if (setting.kind === "bytes") return "bytes";
  if (setting.kind === "milliseconds" || setting.field.endsWith("_seconds"))
    return "duration";
  if (setting.kind === "integer") return "integer";
  if (setting.kind === "rate") return "decimal";
  return "text";
}

export function constraintNumber(
  setting: Setting,
  key: "minimum" | "maximum",
): number | undefined {
  const value = setting.constraint?.[key];
  return typeof value === "number" ? value : undefined;
}

export const DESCRIPTIONS: Record<string, string> = {
  "http.requests_per_second":
    "Limits how many provider requests may be started per second. Lower values reduce rate-limit risk; higher values can improve acquisition throughput.",
  "http.max_concurrent":
    "Controls how many HTTP requests may be active at the same time. Increasing it can improve throughput but raises memory use and provider rate-limit risk.",
  "http.timeout_seconds":
    "How long to wait for a provider response before giving up. Shorter timeouts fail faster; longer timeouts tolerate slow providers.",
  "http.max_attempts":
    "How many times a failed request is retried before giving up. More attempts improve resilience but can delay failure reporting.",
  "storage.data_root":
    "The directory holding FinThesis data. Changing it affects both registries after restart; existing data stays in its original location.",
  "presentation.mode":
    "Controls how progress is displayed in the terminal during long-running operations.",
  "presentation.color": "Controls whether terminal output uses color codes.",
  "presentation.editor":
    "The editor opened when Studio launches an external editor. Automatic uses the system default.",
};

/** Related settings shown inside expanded descriptions. */
export const RELATED: Record<string, string[]> = {
  "http.requests_per_second": ["http.max_concurrent", "http.timeout_seconds"],
  "http.max_concurrent": ["http.requests_per_second", "http.max_attempts"],
  "http.timeout_seconds": ["http.requests_per_second", "http.max_attempts"],
  "http.max_attempts": ["http.timeout_seconds", "http.requests_per_second"],
  "storage.data_root": ["cache.max_bytes"],
  "cache.max_bytes": ["storage.data_root"],
  "presentation.mode": ["presentation.color"],
  "presentation.color": ["presentation.mode"],
};
