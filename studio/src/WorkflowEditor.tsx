import Profiles from "./Profiles";
import { PinButton } from "./PinButton";
import { Bindings } from "./WorkflowBindings";
import { Composer, type Form, type RecipeRequest } from "./WorkflowComposer";
import { Picker } from "./WorkflowPicker";
import { humanizeEnum, settingLabel } from "./settingsPresentation";
import {
  activePreset,
  describeDuration,
  estimateArchives,
  formatPeriodDate,
  presetRange,
  readInterval,
  startOfUtcDay,
  toDatetimeLocal,
} from "./period";
import { Library, Archived } from "./WorkflowLibrary";
import Imports from "./Imports";
import { useEffect, useRef, useState } from "react";
import {
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  ExternalLink,
  History,
  Save,
  Workflow,
  ChevronRight,
  RefreshCw,
  Download,
  Layers,
  GitMerge,
  ArrowLeftRight,
  Trash2,
} from "lucide-react";
import { ApiError, api, post, type Workspace } from "./api";
import { ExecuteConsole } from "./ExecutionConsole";
import {
  title,
  ErrorNotice,
  type Nav,
  type Operation,
  type Request,
} from "./OperationControls";
type Family = {
  family: string;
  actions: string[];
  recipes: string[];
  template: string | null;
};
type Source = { text: string; version: string };

const guides: Record<string, string> = {
  acquisition: "acquisition",
  registration: "acquisition/external-data",
  import: "acquisition/external-data",
  normalize: "normalization",
  merge: "merge",
  convert: "conversion",
  pipeline: "pipeline",
};
const DATA_TYPE_LABELS: Record<string, string> = {
  trades: "Trades",
  order_book_l2: "Depth",
};

function formatMemory(mb: string): string {
  const value = Number(mb);
  if (Number.isFinite(value) && value >= 1024 && value % 1024 === 0)
    return `${value / 1024} GiB`;
  return `${mb} MiB`;
}

type StageDef = {
  name: string;
  icon: typeof Download;
  line1: string;
  line2: string;
  prefixes: string[];
};

function Stages({
  configured,
  fields,
  requests,
  update,
  busy,
  recipe,
  dirty,
  environment,
  stopAfterPrepare,
  onStopAfterPrepare,
  onEnableConversion,
}: {
  configured: boolean;
  fields: { key: string; value: string }[];
  requests: RecipeRequest[];
  update: FormMutation;
  busy: boolean;
  recipe: string;
  dirty: boolean;
  environment: string;
  stopAfterPrepare: boolean;
  onStopAfterPrepare: (value: boolean) => void;
  onEnableConversion: () => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const operations = useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) =>
      api<{ operations: Operation[] }>("/operations", signal),
    enabled: !!recipe && !dirty,
    refetchInterval: 4000,
  });
  const latest = (operations.data?.operations ?? [])
    .filter((op) => op.reference === recipe && op.environment === environment)
    .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))[0];
  const stageStates = new Map<string, string>();
  const progressStages = (
    latest?.progress as
      { stages?: { name: string; state: string }[] } | undefined
  )?.stages;
  if (Array.isArray(progressStages)) {
    for (const stage of progressStages)
      stageStates.set(stage.name.toLowerCase(), stage.state);
  }
  const value = (key: string) => fields.find((f) => f.key === key)?.value;
  const instruments = groupRequests(requests);
  const requestCount = requests.length;
  const dataTypes = dataTypeLabels(requests);
  const workers = value("normalize.workers");
  const memory = value("normalize.memory_limit_mb");
  const normalizeFormatRaw =
    value("normalize.output_format") ?? value("normalize.format");
  const normalizeFormat = normalizeFormatRaw
    ? humanizeEnum(normalizeFormatRaw)
    : undefined;
  const mergeStrategyRaw =
    value("merge.strategy") ?? value("merge.partitioning");
  const mergeStrategy = mergeStrategyRaw
    ? humanizeEnum(mergeStrategyRaw)
    : undefined;
  const convertTargetRaw =
    value("conversion.target_format") ?? value("convert.target_format");
  const convertTarget = convertTargetRaw
    ? humanizeEnum(convertTargetRaw)
    : undefined;
  const hasPrefix = (prefixes: string[]) =>
    fields.some((f) => prefixes.some((prefix) => f.key.startsWith(prefix)));
  const all: StageDef[] = [
    {
      name: "Acquire",
      icon: Download,
      line1: `${instruments.length} instrument${instruments.length === 1 ? "" : "s"} · ${requestCount} request${requestCount === 1 ? "" : "s"}`,
      line2: dataTypes.join(" + ") || "No instruments yet",
      prefixes: [],
    },
    {
      name: "Normalize",
      icon: Layers,
      line1:
        workers || memory
          ? `${workers ? `${workers} workers` : ""}${workers && memory ? " · " : ""}${memory ? formatMemory(memory) : ""}`
          : "Global settings",
      line2: normalizeFormat ?? "",
      prefixes: ["normalize."],
    },
    {
      name: "Merge",
      icon: GitMerge,
      line1: mergeStrategy ?? "Global settings",
      line2: "Merged publication",
      prefixes: ["merge."],
    },
    {
      name: "Convert",
      icon: ArrowLeftRight,
      line1: configured ? (convertTarget ?? "Global settings") : "Disabled",
      line2: configured ? "" : "Optional stage",
      prefixes: ["convert.", "conversion."],
    },
  ];
  const stages = all;
  const active = stages.find((stage) => stage.name === open);
  return (
    <div>
      <div className="op-flow" role="list">
        {stages.map((stage, index) => {
          const Icon = stage.icon;
          const state = stageStates.get(stage.name.toLowerCase());
          return (
            <div className="op-stage" role="listitem" key={stage.name}>
              {index > 0 && <ChevronRight className="muted op-connector" />}
              <button
                className={
                  stage.name === "Convert" && !configured
                    ? "disabled"
                    : undefined
                }
                aria-expanded={open === stage.name}
                onClick={() => setOpen(open === stage.name ? null : stage.name)}
              >
                <span className="op-stage-head">
                  <Icon aria-hidden />
                  <h3>{stage.name}</h3>
                  {state && (
                    <span className="op-stage-state">{title(state)}</span>
                  )}
                </span>
                <small>{stage.line1}</small>
                {stage.line2 && <small className="muted">{stage.line2}</small>}
              </button>
            </div>
          );
        })}
      </div>
      {active && (
        <section
          className="panel pad stack op-stage-panel"
          aria-label={`${active.name} configuration`}
        >
          <h3>{active.name} configuration</h3>
          {active.name === "Normalize" && (
            <fieldset className="stack">
              <legend>Execution policy</legend>
              <label className="row">
                <input
                  type="radio"
                  name="normalize-policy"
                  checked={!stopAfterPrepare}
                  onChange={() => onStopAfterPrepare(false)}
                />
                Run full pipeline — acquire, normalize, merge, and convert when
                enabled.
              </label>
              <label className="row">
                <input
                  type="radio"
                  name="normalize-policy"
                  checked={stopAfterPrepare}
                  onChange={() => onStopAfterPrepare(true)}
                />
                Stop after normalization preparation — prepare normalization
                jobs only; do not execute normalization or later stages.
              </label>
            </fieldset>
          )}
          {active.name === "Acquire" ? (
            <>
              <p className="muted">
                Acquisition is configured in the instrument table. Add or remove
                instruments and choose data types there. One historical period
                applies to every request.
              </p>
              <div>
                <button
                  onClick={() => {
                    document
                      .getElementById("instruments")
                      ?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                >
                  View instruments
                </button>
              </div>
            </>
          ) : active.name === "Convert" && !configured ? (
            <>
              <p className="muted">
                Conversion is disabled. It runs after Merge only when a
                conversion section is present in the recipe.
              </p>
              <div>
                <button onClick={onEnableConversion}>Add conversion</button>
              </div>
            </>
          ) : (
            <>
              {hasPrefix(active.prefixes) ? (
                <div className="op-fields">
                  {fields
                    .filter((field) =>
                      active.prefixes.some((prefix) =>
                        field.key.startsWith(prefix),
                      ),
                    )
                    .map((field) => (
                      <label key={field.key + field.value}>
                        <span className="muted">
                          {settingLabel(field.key)}{" "}
                          <span className="op-override">Recipe override</span>
                        </span>
                        <input
                          defaultValue={field.value}
                          disabled={busy}
                          onKeyDown={(event) => {
                            if (event.key === "Enter")
                              event.currentTarget.blur();
                          }}
                          onBlur={(event) => {
                            if (event.target.value !== field.value)
                              update.mutate({
                                changes: { [field.key]: event.target.value },
                              });
                          }}
                        />
                      </label>
                    ))}
                </div>
              ) : (
                <p className="muted">
                  Global settings — no recipe-specific overrides. Effective
                  values come from global configuration; editing them here would
                  not change global configuration.
                </p>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}

// Keep unsaved work scoped to this tab, without persisting recipe content to disk.
const drafts = new Map<string, Source>();
export type AppendRequest = {
  exchange: string;
  instrument_type: string;
  market_category: string;
  identifier: string;
  data_type: "trades" | "order_book_l2";
};

const UNSAVED_DRAFT_KEY = "finthesis:unsaved-draft";

function recordUnsavedDraft(family: string, recipe: string, key: string) {
  try {
    if (recipe)
      sessionStorage.setItem(
        UNSAVED_DRAFT_KEY,
        JSON.stringify({ family, recipe, key }),
      );
    else if (sessionStorage.getItem(UNSAVED_DRAFT_KEY)?.includes(key))
      sessionStorage.removeItem(UNSAVED_DRAFT_KEY);
  } catch {
    // Session storage is a convenience only; drafts live in memory.
  }
}

type FormBody = {
  changes?: Record<string, string>;
  append?: AppendRequest | AppendRequest[];
  remove?: number[];
  composer?: { action: "add" | "replace"; requests: unknown[] };
};
type FormMutation = {
  mutate: (body: FormBody | ((current: Form) => FormBody | null)) => void;
};

type Capability = {
  exchange: string;
  instrument_type: string;
  market_category: string;
  data_type: string;
  scope: string;
};

function PasteSymbolsPanel({
  requests,
  update,
  busy,
  onClose,
}: {
  requests: RecipeRequest[];
  update: FormMutation;
  busy: boolean;
  onClose: () => void;
}) {
  const capabilities = useQuery({
    queryKey: ["composer-capabilities"],
    queryFn: ({ signal }) =>
      api<Capability[]>("/composer/capabilities", signal),
    staleTime: Infinity,
  });
  const [text, setText] = useState("");
  const [exchange, setExchange] = useState("");
  const [category, setCategory] = useState("");
  const [kind, setKind] = useState("");
  const [results, setResults] = useState<
    {
      identity: string;
      exchange: string;
      market_category: string;
      instrument_type: string;
      symbol: string;
      trades: boolean;
      depth: boolean;
      status: string;
    }[]
  >([]);
  const [unknown, setUnknown] = useState<string[]>([]);
  const [resolving, setResolving] = useState(false);
  const existing = new Set(
    requests.map((request) => request.identifier.toUpperCase()),
  );
  const resolve = async () => {
    const symbols = [...new Set(text.split(/[\s,]+/).filter(Boolean))];
    setResolving(true);
    const found: typeof results = [];
    const missing: string[] = [];
    for (const symbol of symbols) {
      let rows: {
        exchange: string;
        instrument_type: string;
        market_category: string;
        symbol: string;
      }[] = [];
      try {
        rows = (
          await api<{ rows: typeof rows }>(
            "/inventory/markets?search=" +
              encodeURIComponent(symbol) +
              "&offset=0",
          )
        ).rows;
      } catch {
        rows = [];
      }
      const matches = rows.filter(
        (row) =>
          row.symbol.toUpperCase() === symbol.toUpperCase() &&
          (!exchange || row.exchange === exchange) &&
          (!category || row.market_category === category) &&
          (!kind || row.instrument_type === kind),
      );
      if (!matches.length) missing.push(symbol);
      for (const row of matches) {
        const identity = [
          row.exchange,
          row.market_category,
          row.instrument_type,
          row.symbol,
        ].join("|");
        if (!found.some((r) => r.identity === identity))
          found.push({
            identity,
            ...row,
            trades: true,
            depth: false,
            status: existing.has(row.symbol.toUpperCase())
              ? "Already included"
              : "Matched",
          });
      }
    }
    setResults(found);
    setUnknown(missing);
    setResolving(false);
  };
  const addSelected = () => {
    const appends = results.flatMap((r) => [
      ...(r.trades
        ? [
            {
              exchange: r.exchange,
              market_category: r.market_category,
              instrument_type: r.instrument_type,
              identifier: r.symbol,
              data_type: "trades" as const,
            },
          ]
        : []),
      ...(r.depth
        ? [
            {
              exchange: r.exchange,
              market_category: r.market_category,
              instrument_type: r.instrument_type,
              identifier: r.symbol,
              data_type: "order_book_l2" as const,
            },
          ]
        : []),
    ]);
    if (appends.length) update.mutate({ append: appends });
    onClose();
  };
  const distinct = (key: "exchange" | "market_category" | "instrument_type") =>
    [...new Set((capabilities.data ?? []).map((c) => c[key]))].sort();
  return (
    <div className="panel pad stack">
      <div className="between">
        <h3>Paste symbols</h3>
        <button onClick={onClose}>Cancel</button>
      </div>
      <label>
        Symbols (comma, space, or newline separated)
        <textarea
          aria-label="Paste symbols"
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={3}
        />
      </label>
      <div className="row">
        <label>
          Exchange
          <select
            value={exchange}
            onChange={(e) => setExchange(e.target.value)}
          >
            <option value="">Any</option>
            {distinct("exchange").map((v) => (
              <option key={v} value={v}>
                {humanizeEnum(v)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Market category
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">Any</option>
            {distinct("market_category").map((v) => (
              <option key={v} value={v}>
                {humanizeEnum(v)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Instrument type
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">Any</option>
            {distinct("instrument_type").map((v) => (
              <option key={v} value={v}>
                {humanizeEnum(v)}
              </option>
            ))}
          </select>
        </label>
        <button disabled={!text.trim() || resolving || busy} onClick={resolve}>
          Resolve symbols
        </button>
      </div>
      {results.map((r) => (
        <div className="row" key={r.identity}>
          <strong>{r.symbol}</strong>
          <span className="muted">
            {humanizeEnum(r.exchange)} · {humanizeEnum(r.market_category)} ·{" "}
            {humanizeEnum(r.instrument_type)}
          </span>
          <span className="muted">{r.status}</span>
          <label className="row">
            <input
              type="checkbox"
              checked={r.trades}
              onChange={(e) =>
                setResults((rs) =>
                  rs.map((x) =>
                    x.identity === r.identity
                      ? { ...x, trades: e.target.checked }
                      : x,
                  ),
                )
              }
            />{" "}
            Trades
          </label>
          <label className="row">
            <input
              type="checkbox"
              checked={r.depth}
              onChange={(e) =>
                setResults((rs) =>
                  rs.map((x) =>
                    x.identity === r.identity
                      ? { ...x, depth: e.target.checked }
                      : x,
                  ),
                )
              }
            />{" "}
            Depth
          </label>
        </div>
      ))}
      {unknown.length > 0 && (
        <p className="muted">Unknown: {unknown.join(", ")}</p>
      )}
      {results.length > 0 && (
        <div>
          <button className="primary" disabled={busy} onClick={addSelected}>
            Add selected
          </button>
        </div>
      )}
    </div>
  );
}

type RequestGroup = {
  id: string;
  identity: Record<string, string>;
  indices: number[];
  trades?: number;
  depth?: number;
};

/** One row per instrument identity, built from the complete request list. */
function groupRequests(requests: RecipeRequest[]): RequestGroup[] {
  const groups = new Map<string, RequestGroup>();
  for (const request of requests) {
    const identity = {
      exchange: request.exchange,
      market_category: request.market_category,
      instrument_type: request.instrument_type,
      identifier: request.identifier,
      scope_kind: request.scope_kind,
    };
    const id = JSON.stringify(identity);
    const group: RequestGroup = groups.get(id) ?? {
      id,
      identity,
      indices: [],
    };
    groups.set(id, group);
    group.indices.push(request.index);
    if (request.data_type === "trades") group.trades = request.index;
    if (request.data_type === "order_book_l2") group.depth = request.index;
  }
  return [...groups.values()];
}

function dataTypeLabels(requests: RecipeRequest[]): string[] {
  return [...new Set(requests.map((request) => request.data_type))].map(
    (value) => DATA_TYPE_LABELS[value] ?? humanizeEnum(value),
  );
}

const PAGE = 100;

function RequestTable({
  requests,
  busy,
  update,
  onAdd,
  undoText,
  onUndo,
}: {
  requests: RecipeRequest[];
  busy: boolean;
  update: FormMutation;
  onAdd: () => void;
  undoText: string | null;
  onUndo: () => void;
}) {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState("");
  const [pasteOpen, setPasteOpen] = useState(false);
  const [editing, setEditing] = useState<{
    groupId: string;
    field: string;
  } | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const anchorRef = useRef<string | null>(null);
  const capabilities = useQuery({
    queryKey: ["composer-capabilities"],
    queryFn: ({ signal }) =>
      api<Capability[]>("/composer/capabilities", signal),
    staleTime: Infinity,
  });
  const groups = groupRequests(requests);
  const [shown, setShown] = useState(PAGE);
  const visible = search
    ? groups.filter((g) =>
        [
          g.identity.identifier,
          g.identity.exchange,
          g.identity.market_category,
          g.identity.instrument_type,
        ]
          .join(" ")
          .toLowerCase()
          .includes(search.toLowerCase()),
      )
    : groups;
  const requestCount = groups.reduce((n, g) => n + g.indices.length, 0);
  const removeGroup = (group: RequestGroup) => {
    update.mutate((current) => {
      const fresh = groupRequests(current.requests).find(
        (g) => g.id === group.id,
      );
      return fresh ? { remove: fresh.indices } : null;
    });
    setSelected(new Set());
  };
  const toggleType = (
    group: RequestGroup,
    type: "trades" | "order_book_l2",
    on: boolean,
  ) => {
    update.mutate((current) => {
      const fresh = groupRequests(current.requests).find(
        (g) => g.id === group.id,
      );
      if (!fresh) return null;
      const currentIndex = type === "trades" ? fresh.trades : fresh.depth;
      if (on && currentIndex === undefined) {
        return {
          append: {
            exchange: fresh.identity.exchange,
            market_category: fresh.identity.market_category,
            instrument_type: fresh.identity.instrument_type,
            identifier: fresh.identity.identifier,
            data_type: type,
          },
        };
      }
      if (!on && currentIndex !== undefined) return { remove: [currentIndex] };
      return null;
    });
  };
  const enableForSelected = (types: ("trades" | "order_book_l2")[]) => {
    update.mutate((current) => {
      const appends = groupRequests(current.requests)
        .filter((g) => selected.has(g.id))
        .flatMap((g) =>
          types
            .filter(
              (type) => (type === "trades" ? g.trades : g.depth) === undefined,
            )
            .map((type) => ({
              exchange: g.identity.exchange,
              market_category: g.identity.market_category,
              instrument_type: g.identity.instrument_type,
              identifier: g.identity.identifier,
              data_type: type,
            })),
        );
      return appends.length ? { append: appends } : null;
    });
  };
  const supported = (
    exchange: string,
    category: string,
    kind: string,
    dataType: string,
  ) =>
    (capabilities.data ?? []).some(
      (c) =>
        c.exchange === exchange &&
        c.market_category === category &&
        c.instrument_type === kind &&
        c.data_type === dataType,
    );
  const commitEdit = (group: RequestGroup, field: string, value: string) => {
    const current =
      group.identity[field === "scope.identifier" ? "identifier" : field] ?? "";
    if (value === current || !value.trim()) {
      setEditing(null);
      setEditError(null);
      return;
    }
    if (field !== "scope.identifier") {
      const next = { ...group.identity, [field]: value };
      const types = group.indices.map(
        (i) => requests.find((r) => r.index === i)?.data_type ?? "",
      );
      if (
        capabilities.data &&
        !types.some((t) =>
          supported(
            next.exchange,
            next.market_category,
            next.instrument_type,
            t,
          ),
        )
      ) {
        setEditError("That combination is not supported for this data type.");
        return;
      }
    }
    const changes: Record<string, string> = {};
    for (const index of group.indices)
      changes[`requests.${index}.${field}`] = value;
    setEditing(null);
    setEditError(null);
    update.mutate({ changes });
  };
  const editableCell = (
    group: RequestGroup,
    field: string,
    display: string,
  ) => {
    if (editing?.groupId === group.id && editing.field === field) {
      const current =
        group.identity[field === "scope.identifier" ? "identifier" : field] ??
        "";
      if (field === "scope.identifier") {
        return (
          <input
            autoFocus
            defaultValue={current}
            aria-label={"Edit instrument " + current}
            list="instrument-symbols"
            onKeyDown={(e) => {
              if (e.key === "Enter")
                commitEdit(group, field, e.currentTarget.value);
              if (e.key === "Escape") setEditing(null);
            }}
            onBlur={(e) => commitEdit(group, field, e.target.value)}
          />
        );
      }
      const options = [
        ...new Set(
          (capabilities.data ?? []).map(
            (c) =>
              c[field as "exchange" | "market_category" | "instrument_type"],
          ),
        ),
      ].sort();
      return (
        <select
          autoFocus
          defaultValue={current}
          aria-label={"Edit " + field + " for " + group.identity.identifier}
          onKeyDown={(e) => {
            if (e.key === "Escape") setEditing(null);
          }}
          onChange={(e) => commitEdit(group, field, e.target.value)}
        >
          {options.map((v) => (
            <option key={v} value={v}>
              {humanizeEnum(v)}
            </option>
          ))}
        </select>
      );
    }
    return (
      <button
        className="cell-edit"
        disabled={busy}
        onClick={() => {
          setEditing({ groupId: group.id, field });
          setEditError(null);
        }}
      >
        {display}
      </button>
    );
  };
  const toggleRow = (
    group: RequestGroup,
    event: React.ChangeEvent<HTMLInputElement>,
  ) => {
    const checked = event.target.checked;
    setSelected((current) => {
      const next = new Set(current);
      if ((event.nativeEvent as MouseEvent).shiftKey && anchorRef.current) {
        const ids = visible.map((g) => g.id);
        const from = ids.indexOf(anchorRef.current);
        const to = ids.indexOf(group.id);
        if (from >= 0 && to >= 0) {
          for (const id of ids.slice(
            Math.min(from, to),
            Math.max(from, to) + 1,
          )) {
            if (checked) next.add(id);
            else next.delete(id);
          }
        }
      } else if (checked) next.add(group.id);
      else next.delete(group.id);
      return next;
    });
    anchorRef.current = group.id;
  };
  return (
    <section className="stack" id="instruments">
      <div className="between">
        <h3>
          Instruments · {groups.length}{" "}
          <span className="muted">({requestCount} requests)</span>
        </h3>
        <div className="row">
          {undoText && <button onClick={onUndo}>Undo removal</button>}
          <button onClick={() => setPasteOpen((v) => !v)}>Paste symbols</button>
          <button className="primary" onClick={onAdd}>
            Add instruments
          </button>
        </div>
      </div>
      {groups.length > 10 && (
        <label className="row">
          Search instruments
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      )}
      {pasteOpen && (
        <PasteSymbolsPanel
          requests={requests}
          update={update}
          busy={busy}
          onClose={() => setPasteOpen(false)}
        />
      )}
      {selected.size > 0 && (
        <div className="row" aria-label="Selected instrument actions">
          <span className="muted">{selected.size} selected</span>
          <button disabled={busy} onClick={() => enableForSelected(["trades"])}>
            Enable Trades
          </button>
          <button
            disabled={busy}
            onClick={() => enableForSelected(["order_book_l2"])}
          >
            Enable Depth
          </button>
          <button
            disabled={busy}
            onClick={() => enableForSelected(["trades", "order_book_l2"])}
          >
            Enable Both
          </button>
          <button
            className="danger"
            disabled={busy}
            onClick={() =>
              update.mutate((current) => {
                const indices = groupRequests(current.requests)
                  .filter((g) => selected.has(g.id))
                  .flatMap((g) => g.indices);
                return indices.length ? { remove: indices } : null;
              })
            }
          >
            Remove selected
          </button>
          <button onClick={() => setSelected(new Set())}>
            Clear selection
          </button>
        </div>
      )}
      {!groups.length ? (
        <div className="panel pad stack">
          <p>No instruments selected.</p>
          <div className="row">
            <button className="primary" onClick={onAdd}>
              Add instruments
            </button>
            <button onClick={() => setPasteOpen(true)}>Paste symbols</button>
          </div>
        </div>
      ) : (
        <div className="panel table-wrap">
          <datalist id="instrument-symbols">
            {[...new Set(groups.map((g) => g.identity.identifier))].map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
          <table className="instruments-table">
            <thead>
              <tr>
                <th>
                  <input
                    type="checkbox"
                    aria-label="Select all instruments"
                    checked={
                      visible.length > 0 &&
                      visible.every((g) => selected.has(g.id))
                    }
                    onChange={(event) =>
                      setSelected(
                        event.target.checked
                          ? new Set(visible.map((g) => g.id))
                          : new Set(),
                      )
                    }
                  />
                </th>
                <th>Instrument</th>
                <th>Exchange</th>
                <th>Market category</th>
                <th>Instrument type</th>
                <th>Trades</th>
                <th>Depth</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {visible.slice(0, shown).map((group) => (
                <tr
                  key={group.id}
                  className={selected.has(group.id) ? "selected" : undefined}
                >
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Select " + group.identity.identifier}
                      checked={selected.has(group.id)}
                      onChange={(event) => toggleRow(group, event)}
                    />
                  </td>
                  <td className="instrument-symbol">
                    {editableCell(
                      group,
                      "scope.identifier",
                      group.identity.identifier,
                    )}
                  </td>
                  <td>
                    {editableCell(
                      group,
                      "exchange",
                      humanizeEnum(group.identity.exchange),
                    )}
                  </td>
                  <td>
                    {editableCell(
                      group,
                      "market_category",
                      humanizeEnum(group.identity.market_category),
                    )}
                  </td>
                  <td>
                    {editableCell(
                      group,
                      "instrument_type",
                      humanizeEnum(group.identity.instrument_type),
                    )}
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Trades for " + group.identity.identifier}
                      checked={group.trades !== undefined}
                      disabled={busy}
                      onChange={(event) =>
                        toggleType(group, "trades", event.target.checked)
                      }
                    />
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Depth for " + group.identity.identifier}
                      checked={group.depth !== undefined}
                      disabled={busy}
                      onChange={(event) =>
                        toggleType(group, "order_book_l2", event.target.checked)
                      }
                    />
                  </td>
                  <td>
                    <button
                      className="icon danger"
                      disabled={busy}
                      aria-label={"Remove " + group.identity.identifier}
                      onClick={() => removeGroup(group)}
                    >
                      <Trash2 />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {visible.length > shown && (
            <button onClick={() => setShown((n) => n + PAGE)}>
              Show more · {visible.length - shown} instruments not listed
            </button>
          )}
          {editError && <p role="alert">{editError}</p>}
        </div>
      )}
    </section>
  );
}

function PeriodEditor({
  fields,
  busy,
  update,
  onDraftState,
}: {
  fields: { key: string; value: string }[];
  busy: boolean;
  update: FormMutation;
  onDraftState: (pending: boolean, error: string | null) => void;
}) {
  const start = fields.find((f) => f.key === "interval.start")?.value ?? "";
  const end = fields.find((f) => f.key === "interval.end")?.value ?? "";
  const [startInput, setStartInput] = useState(() => toDatetimeLocal(start));
  const [endInput, setEndInput] = useState(() => toDatetimeLocal(end));
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setStartInput(toDatetimeLocal(start)), [start]);
  useEffect(() => setEndInput(toDatetimeLocal(end)), [end]);
  const now = new Date();
  const active = activePreset(start, end, now);
  const duration = describeDuration(start, end);
  // Both visible values are one draft. It is pending until the recipe shows it.
  const differs =
    startInput !== toDatetimeLocal(start) || endInput !== toDatetimeLocal(end);
  useEffect(() => onDraftState(differs, error), [differs, error]);
  const commit = () => {
    const draft = readInterval(startInput, endInput, start, end);
    setError(draft.error);
    if (draft.error !== null) return;
    if (draft.start !== start || draft.end !== end)
      update.mutate({
        changes: { "interval.start": draft.start, "interval.end": draft.end },
      });
  };
  const edit = (next: string, other: string, which: "start" | "end") => {
    (which === "start" ? setStartInput : setEndInput)(next);
    // An error already shown is re-evaluated, never merely dismissed.
    if (error)
      setError(
        readInterval(
          which === "start" ? next : other,
          which === "end" ? next : other,
          start,
          end,
        ).error,
      );
  };
  const future =
    end && Date.parse(end) > Date.parse(startOfUtcDay(now).toISOString());
  const input = (which: "start" | "end") => (
    <input
      type="datetime-local"
      step={1}
      aria-label={which === "start" ? "Period start" : "Period end"}
      aria-invalid={!!error}
      value={which === "start" ? startInput : endInput}
      disabled={busy}
      onChange={(event) =>
        edit(
          event.target.value,
          which === "start" ? endInput : startInput,
          which,
        )
      }
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
      }}
      onBlur={() =>
        setError(readInterval(startInput, endInput, start, end).error)
      }
    />
  );
  return (
    <section
      className="stack period-editor"
      // The interval is applied once focus leaves the whole period control.
      onBlur={(event) => {
        if (differs && !event.currentTarget.contains(event.relatedTarget))
          commit();
      }}
    >
      <div className="between">
        <h3>Historical period</h3>
        <span className="muted">UTC · start inclusive, end exclusive</span>
      </div>
      <div className="row period-dates">
        <label>
          Start
          {input("start")}
        </label>
        <label>
          End (exclusive)
          {input("end")}
        </label>
        <span className="muted period-duration" aria-live="polite">
          {differs
            ? "Not applied yet"
            : duration
              ? `${duration} · ${formatPeriodDate(start)} → ${formatPeriodDate(end)}`
              : "Invalid interval"}
        </span>
      </div>
      <div
        className="row period-presets"
        role="group"
        aria-label="Period presets"
      >
        {(["1D", "7D", "30D", "90D", "1Y", "YTD"] as const).map((preset) => (
          <button
            key={preset}
            aria-pressed={!differs && active === preset}
            className={!differs && active === preset ? "primary" : undefined}
            disabled={busy}
            onClick={() => {
              const range = presetRange(preset, new Date());
              setStartInput(toDatetimeLocal(range.start));
              setEndInput(toDatetimeLocal(range.end));
              setError(null);
              update.mutate({
                changes: {
                  "interval.start": range.start,
                  "interval.end": range.end,
                },
              });
            }}
          >
            {preset}
          </button>
        ))}
        <button
          aria-pressed={differs || active === "Custom"}
          className={differs || active === "Custom" ? "primary" : undefined}
          disabled
        >
          Custom
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {future && !error && (
        <p className="muted">
          End is after the current UTC day; incomplete current-day data may be
          unavailable.
        </p>
      )}
    </section>
  );
}

function timestampFromNanoseconds(value: string | undefined): string {
  if (!value || !/^-?\d+$/.test(value)) return "";
  try {
    const nanoseconds = BigInt(value);
    let seconds = nanoseconds / 1_000_000_000n;
    let fraction = nanoseconds % 1_000_000_000n;
    if (fraction < 0n) {
      seconds -= 1n;
      fraction += 1_000_000_000n;
    }
    const date = new Date(Number(seconds) * 1000);
    if (Number.isNaN(date.getTime())) return "";
    const base = date.toISOString().replace(/\.\d{3}Z$/, "");
    const decimal = fraction.toString().padStart(9, "0").replace(/0+$/, "");
    return `${base}${decimal ? `.${decimal}` : ""}Z`;
  } catch {
    return "";
  }
}

function ExecutionPreview({
  family,
  recipe,
  version,
  fields,
  requests,
  saved,
}: {
  family: string;
  recipe: string;
  version: string;
  fields: { key: string; value: string }[];
  requests: RecipeRequest[];
  saved: boolean;
}) {
  const groups = groupRequests(requests);
  const requestCount = requests.length;
  const identities = groups.map((group) => group.identity);
  const exchanges = [...new Set(identities.map((item) => item.exchange))];
  const name = (item: RequestGroup["identity"]) =>
    `${item.identifier}${item.scope_kind === "instrument" ? "" : ` (${humanizeEnum(item.scope_kind).toLowerCase()})`} · ${humanizeEnum(item.exchange)} · ${humanizeEnum(item.market_category)} ${humanizeEnum(item.instrument_type).toLowerCase()}`;
  const identityLine =
    identities.length === 1
      ? name(identities[0])
      : identities.length > 1
        ? `${identities.length} instruments · ${exchanges.map(humanizeEnum).join(", ")}`
        : "No market requests in this recipe";
  const types = dataTypeLabels(requests);
  const sharedStart = fields.find(
    (field) => field.key === "interval.start",
  )?.value;
  const sharedEnd = fields.find((field) => field.key === "interval.end")?.value;
  const numericStart = timestampFromNanoseconds(
    fields.find((field) =>
      ["start_ns", "interval.start_ns"].includes(field.key),
    )?.value,
  );
  const numericEnd = timestampFromNanoseconds(
    fields.find((field) => ["end_ns", "interval.end_ns"].includes(field.key))
      ?.value,
  );
  const start = sharedStart || numericStart;
  const end = sharedEnd || numericEnd;
  const duration = start && end ? describeDuration(start, end) : null;
  const interval = duration
    ? `${formatPeriodDate(start)} → ${formatPeriodDate(end)} · ${duration}`
    : "No historical interval";
  const startTime = start ? Date.parse(start) : Number.NaN;
  const endTime = end ? Date.parse(end) : Number.NaN;
  const days = (endTime - startTime) / 86_400_000;
  // Wider scopes expand to an unknown number of instruments at discovery.
  const archives = identities.every((item) => item.scope_kind === "instrument")
    ? estimateArchives(
        requests.map((request) => ({
          exchange: request.exchange,
          dataType: request.data_type,
        })),
        start,
        end,
      )
    : null;
  const estimate =
    archives === null
      ? "Archive count resolved during discovery"
      : `About ${archives} archive${archives === 1 ? "" : "s"} expected · confirmed at discovery`;
  return (
    <section className="panel pad stack" aria-label="Execution preview">
      <div className="between">
        <h3>Execution preview · {recipe}</h3>
        <span className="op-stage-state">
          {saved ? "Configuration saved" : "Draft · not saved"}
        </span>
      </div>
      <strong>{identityLine}</strong>
      {identities.length > 1 && (
        <details>
          <summary>All {identities.length} instruments</summary>
          <ul className="op-identities">
            {groups.map((group) => (
              <li key={group.id}>
                {name(group.identity)} ·{" "}
                {group.indices
                  .map((index) => requests[index - 1]?.data_type)
                  .map((type) => DATA_TYPE_LABELS[type ?? ""] ?? type)
                  .join(" + ")}
              </li>
            ))}
          </ul>
        </details>
      )}
      <span className={days > 7 ? "op-warning" : undefined}>
        {interval}
        {days > 7 && " · long interval, check the dates"}
      </span>
      {requestCount > 0 && (
        <span>
          {identities.length} instrument{identities.length === 1 ? "" : "s"} ·{" "}
          {types.join(" + ") ||
            `${requestCount} request${requestCount === 1 ? "" : "s"}`}{" "}
          · {requestCount} request{requestCount === 1 ? "" : "s"}
        </span>
      )}
      {requestCount > 0 && <span className="muted">{estimate}</span>}
      <span className="muted">
        {family} · revision {version.slice(0, 12)}
      </span>
    </section>
  );
}

function Editor({
  workflow,
  workspace,
  inventory,
  scope,
  recipe,
  source,
  navigate,
  append,
  actionSignal = null,
}: {
  workspace: Workspace;
  inventory: Family[];
  workflow: Family;
  scope: string;
  recipe: string;
  source: Source;
  append?: AppendRequest | AppendRequest[] | null;
  actionSignal?: { kind: string; n: number } | null;
} & Nav) {
  const family = workflow.family;
  const key = scope + "/" + family + "/" + recipe;
  const query = useQueryClient();
  const [draft, setDraft] = useState(drafts.get(key) ?? source);
  const [name, setName] = useState(recipe);
  const action = workflow.actions[0];
  // Each execution option has its own state; none is shared between behaviors.
  const [verifyLocal, setVerifyLocal] = useState(false);
  const [refresh, setRefresh] = useState(false);
  const [allowPartial, setAllowPartial] = useState(false);
  const [dryRun, setDryRun] = useState(false);
  const [stopAfterPrepare, setStopAfterPrepare] = useState(false);
  const [conversionFocus, setConversionFocus] = useState(0);
  const [rate, setRate] = useState("");
  const [limit, setLimit] = useState("100");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [undoText, setUndoText] = useState<string | null>(null);
  const [periodPending, setPeriodPending] = useState(false);
  const [periodError, setPeriodError] = useState<string | null>(null);
  const [periodReset, setPeriodReset] = useState(0);
  // A clean editor follows the saved recipe (for example after another tab saves).
  useEffect(() => {
    if (!drafts.has(key)) setDraft(source);
  }, [source.version]);
  const dirty = draft.text !== source.text;
  const stale = draft.version !== source.version;
  const draftRef = useRef(draft);
  const change = (text: string) => {
    const next = { text, version: draftRef.current.version };
    setDraft(next);
    if (text !== source.text) {
      drafts.set(key, next);
      recordUnsavedDraft(family, recipe, key);
    } else {
      drafts.delete(key);
      if (sessionStorage.getItem(UNSAVED_DRAFT_KEY)?.includes(key))
        sessionStorage.removeItem(UNSAVED_DRAFT_KEY);
    }
  };
  const editKey = ["recipe-edit", key];
  const editing = useIsMutating({ mutationKey: editKey }) > 0;
  // An edit started before navigating away still lands in this draft.
  useEffect(() => {
    if (!editing) setDraft(drafts.get(key) ?? source);
  }, [editing]);
  const [editFailure, setEditFailure] = useState<Error | null>(null);
  const [appendError, setAppendError] = useState<string | null>(null);
  const appliedAppend = useRef<string | null>(null);
  useEffect(() => {
    if (!dirty) return;
    const prevent = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [dirty]);
  const form = useQuery({
    queryKey: ["recipe-form", key, draft.text],
    queryFn: () =>
      post<Form>("/workflows/form", { text: draft.text, changes: {} }),
    enabled: true,
    placeholderData: (previous) => previous,
    retry: false,
    gcTime: 0,
  });
  draftRef.current = draft;
  const formRef = useRef<Form | null>(null);
  useEffect(() => {
    if (form.data) formRef.current = form.data;
  }, [form.data]);
  const updateChain = useRef<Promise<void>>(Promise.resolve());
  // Every change to the draft that needs the backend goes through here, in order.
  const update = useMutation({
    mutationKey: editKey,
    mutationFn: (body: FormBody | ((current: Form) => FormBody | null)) => {
      const run = updateChain.current.then(async () => {
        const base = draftRef.current.text;
        const current =
          formRef.current?.text === base
            ? formRef.current
            : await post<Form>("/workflows/form", { text: base, changes: {} });
        const resolved = typeof body === "function" ? body(current) : body;
        if (!resolved) return null;
        let text = current.text;
        if (resolved.composer)
          text = (
            await post<{ text: string }>("/composer/requests", {
              family,
              text,
              ...resolved.composer,
            })
          ).text;
        const next = await post<Form>("/workflows/form", {
          text,
          changes: resolved.changes ?? {},
          ...(resolved.append ? { append: resolved.append } : {}),
          ...(resolved.remove ? { remove: resolved.remove } : {}),
        });
        // Never replace text that changed while this request was in flight.
        if (draftRef.current.text !== base) return null;
        if (next.text !== base) {
          setUndoText(base);
          formRef.current = next;
          draftRef.current = { ...draftRef.current, text: next.text };
        }
        return next;
      });
      updateChain.current = run.then(
        () => undefined,
        () => undefined,
      );
      return run;
    },
    onMutate: () => setEditFailure(null),
    onError: (error, body) => {
      // A refused addition left the draft as it was, so nothing is half applied.
      if (typeof body !== "function" && body.append)
        setAppendError(error.message);
      else setEditFailure(error);
    },
    onSuccess: (next) => {
      if (!next) return;
      query.setQueryData(["recipe-form", key, next.text], next);
      change(next.text);
    },
  });
  useEffect(() => {
    if (!append || editing) return;
    if (appliedAppend.current === JSON.stringify(append)) return;
    appliedAppend.current = JSON.stringify(append);
    update.mutate(
      { append },
      {
        onSuccess: (next) => {
          if (next?.appended === 0)
            setAppendError("Already configured for the selected data types.");
        },
      },
    );
    // Runs once per append request; Editor remounts when append changes.
  }, [append, editing]);
  const save = useMutation({
    mutationFn: () =>
      post<{ version: string }>(
        "/workflows/" + family + "/" + encodeURIComponent(name) + "/save",
        draft,
      ),
    onSuccess: async (result) => {
      drafts.delete(key);
      recordUnsavedDraft(family, recipe, key);
      const next = { ...draft, version: result.version };
      query.setQueryData(["recipe", family, name], next);
      setDraft(next);
      await query.invalidateQueries({ queryKey: ["workflows"] });
      if (!recipe) navigate("/workflows?family=" + family + "&recipe=" + name);
    },
  });
  const hasDryRun =
    ["normalize", "merge", "convert"].includes(family) &&
    workflow.actions.includes("prepare");
  const limitError =
    family === "acquisition" &&
    limit !== "" &&
    !(Number.isInteger(Number(limit)) && +limit >= 1 && +limit <= 10000)
      ? "Result limit must be a whole number from 1 to 10000, or empty."
      : null;
  const rateError =
    family === "acquisition" &&
    rate !== "" &&
    !(Number.isFinite(Number(rate)) && +rate > 0)
      ? "Requests per second must be above zero, or empty."
      : null;
  const requestFor = (item: string): Request => {
    const request: Request = {
      family,
      reference: recipe,
      version: source.version,
      action: item,
    };
    if (family === "pipeline" && item === "run") {
      request.stop_after_prepare = stopAfterPrepare;
    }
    if (family === "acquisition" && item === "plan") {
      request.verify_local = verifyLocal;
      if (limit) request.limit = Number(limit);
    }
    if (family === "acquisition" && ["map", "download"].includes(item)) {
      request.refresh = refresh;
      if (rate) request.rate = Number(rate);
    }
    if (family === "normalize" && item === "run") {
      request.allow_partial = allowPartial;
    }
    if (hasDryRun && item === "prepare") {
      request.dry_run = dryRun;
    }
    return request;
  };
  const request = requestFor(action);
  const [composing, setComposing] = useState(false);
  const busy = save.isPending || editing || composing || form.isPlaceholderData;
  const conflict =
    stale ||
    (save.error instanceof ApiError && save.error.status === 409) ||
    (editFailure instanceof ApiError && editFailure.status === 409);
  const configurationState = save.isPending
    ? "Saving"
    : conflict
      ? "Configuration conflict"
      : save.isError
        ? "Save failed"
        : periodError || form.isError || editFailure
          ? "Invalid configuration"
          : periodPending || editing || composing || dirty || !recipe
            ? "Unsaved changes"
            : "Saved";
  const canExecute =
    !!recipe &&
    !!form.data &&
    configurationState === "Saved" &&
    !busy &&
    !form.isError &&
    !editFailure;
  return (
    <>
      {family === "pipeline" && (
        <Stages
          configured={/^\s*\[convert[.\]]/m.test(draft.text)}
          fields={form.data?.fields ?? []}
          requests={form.data?.requests ?? []}
          update={update}
          busy={busy}
          recipe={recipe}
          dirty={dirty}
          environment={workspace.context.environment}
          stopAfterPrepare={stopAfterPrepare}
          onStopAfterPrepare={setStopAfterPrepare}
          onEnableConversion={() => setConversionFocus((n) => n + 1)}
        />
      )}
      {form.data && (
        <Composer
          scope={key}
          family={family}
          inventory={inventory}
          testing={workspace.context.environment === "testing"}
          form={form.data}
          change={change}
          busy={busy}
          pending={setComposing}
          conversionFocus={conversionFocus}
        />
      )}
      {recipe && (
        <div className="row">
          <PinButton
            target={{
              kind: "recipe",
              key: family + "/" + recipe,
              project: "",
              label: recipe,
            }}
          />
        </div>
      )}
      {recipe && !dirty && !stale && form.data && (
        <Bindings
          key={source.version}
          scope={key}
          saved={{ family, name: recipe, version: source.version }}
          form={form.data}
          busy={busy}
          pending={setComposing}
          updated={(next) => {
            drafts.delete(key);
            query.setQueryData(["recipe", family, recipe], next);
            setDraft(next);
          }}
        />
      )}
      <div className="op-editor op-editor--single panel">
        <section className="pad stack">
          <div className="between">
            <h2>Recipe settings</h2>
            <a
              className="op-link row"
              target="_blank"
              rel="noreferrer"
              href={
                "https://flowdrivenml.github.io/finthesis/workflows/" +
                guides[family] +
                "/"
              }
            >
              Guide <ExternalLink />
            </a>
          </div>
          {!recipe && (
            <label>
              New recipe name
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="my_recipe"
                disabled={busy}
              />
            </label>
          )}
          {
            <>
              <ErrorNotice error={form.error || editFailure} />
              {appendError && <p role="alert">{appendError}</p>}
              {form.data && (
                <>
                  <RequestTable
                    requests={form.data.requests}
                    busy={busy}
                    update={update}
                    onAdd={() => setPickerOpen(true)}
                    undoText={undoText}
                    onUndo={() => {
                      if (undoText) change(undoText);
                      setUndoText(null);
                    }}
                  />
                  <PeriodEditor
                    key={periodReset}
                    fields={form.data.fields}
                    busy={busy}
                    update={update}
                    onDraftState={(pending, error) => {
                      setPeriodPending(pending);
                      setPeriodError(error);
                    }}
                  />
                  {pickerOpen && (
                    <Picker
                      view="Markets"
                      scope={key}
                      canAppend
                      existing={form.data.requests.map((r) => ({
                        identity: [
                          r.exchange,
                          r.market_category,
                          r.instrument_type,
                          r.identifier,
                        ].join("|"),
                        data_type: r.data_type,
                      }))}
                      onCancel={() => setPickerOpen(false)}
                      onApply={(_, requests, mode) =>
                        // The picker stays open, with its selection, on failure.
                        update.mutate(
                          {
                            composer: {
                              action: mode === "append" ? "add" : "replace",
                              requests,
                            },
                          },
                          { onSuccess: () => setPickerOpen(false) },
                        )
                      }
                    />
                  )}
                  <div className="op-fields">
                    {form.data.fields
                      .filter(
                        (field) =>
                          !field.key.startsWith("requests.") &&
                          !field.key.startsWith("interval.") &&
                          !(
                            family === "pipeline" &&
                            [
                              "normalize.",
                              "merge.",
                              "convert.",
                              "conversion.",
                            ].some((prefix) => field.key.startsWith(prefix))
                          ),
                      )
                      .map((field) => (
                        <label
                          key={draft.text.length + field.key + field.value}
                        >
                          <span className="muted">
                            {settingLabel(field.key)}
                          </span>
                          <input
                            defaultValue={field.value}
                            disabled={busy}
                            onKeyDown={(event) => {
                              if (event.key === "Enter")
                                event.currentTarget.blur();
                            }}
                            onBlur={(event) => {
                              if (event.target.value !== field.value)
                                update.mutate({
                                  changes: { [field.key]: event.target.value },
                                });
                            }}
                          />
                        </label>
                      ))}
                  </div>
                  {form.data.omittedFields > 0 && (
                    <p className="muted">
                      {form.data.omittedFields} further settings are not listed
                      here. Their saved values still apply.
                    </p>
                  )}
                </>
              )}
            </>
          }
        </section>
      </div>
      <div className="between save-bar">
        <span role="status">
          {configurationState === "Saving" ? "Saving…" : configurationState}
        </span>
        <div className="row">
          {(dirty || stale || periodPending || editFailure) && (
            <button
              disabled={busy}
              onClick={() => {
                drafts.delete(key);
                setDraft(source);
                setPeriodReset((n) => n + 1);
                setPeriodPending(false);
                setPeriodError(null);
                save.reset();
                update.reset();
                setEditFailure(null);
              }}
            >
              Discard
            </button>
          )}
          <button
            className="primary"
            disabled={
              busy ||
              periodPending ||
              !!periodError ||
              (!!recipe && !dirty) ||
              !!editFailure ||
              form.isError ||
              !form.data ||
              stale ||
              !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$/.test(name)
            }
            onClick={() => save.mutate()}
          >
            <Save /> Save recipe
          </button>
        </div>
      </div>
      <ErrorNotice error={save.error} />
      {!dirty && !stale && recipe && (
        <Library
          key={JSON.stringify(request)}
          request={request}
          workspace={workspace}
          saved={{ family, name: recipe, version: source.version }}
          actionSignal={actionSignal}
        />
      )}
      <section className="stack panel pad">
        <h2>Execute</h2>
        <div className="row">
          {family === "acquisition" && (
            <>
              <label>
                Result limit · Plan
                <input
                  type="number"
                  min={1}
                  max={10000}
                  placeholder="Default"
                  aria-invalid={!!limitError}
                  value={limit}
                  onChange={(event) => setLimit(event.target.value)}
                />
              </label>
              <label>
                Requests per second · Map, Download
                <input
                  type="number"
                  step="any"
                  min={0}
                  placeholder="Provider default"
                  aria-invalid={!!rateError}
                  value={rate}
                  onChange={(event) => setRate(event.target.value)}
                />
              </label>
              <label
                className="row"
                title="Check existing local files while planning"
              >
                <input
                  type="checkbox"
                  checked={verifyLocal}
                  onChange={(event) => setVerifyLocal(event.target.checked)}
                />
                Verify local archives · Plan only
              </label>
              <label
                className="row"
                title="Ask the provider again instead of using cached discovery"
              >
                <input
                  type="checkbox"
                  checked={refresh}
                  onChange={(event) => setRefresh(event.target.checked)}
                />
                Refresh provider metadata · Map, Download
              </label>
            </>
          )}
          {family === "normalize" && (
            <label className="row">
              <input
                type="checkbox"
                checked={allowPartial}
                onChange={(event) => setAllowPartial(event.target.checked)}
              />
              Allow partial registration · Run
            </label>
          )}
          {hasDryRun && (
            <label className="row">
              <input
                type="checkbox"
                checked={dryRun}
                onChange={(event) => setDryRun(event.target.checked)}
              />
              Dry run · Prepare only
            </label>
          )}
        </div>
        {(limitError || rateError) && (
          <p role="alert">{limitError ?? rateError}</p>
        )}
        {!!recipe && form.data && (
          <ExecutionPreview
            family={family}
            recipe={recipe}
            version={source.version}
            fields={form.data.fields}
            requests={form.data.requests}
            saved={configurationState === "Saved"}
          />
        )}
        <p
          className={
            configurationState === "Configuration conflict" ||
            configurationState === "Save failed"
              ? "op-warning"
              : "muted"
          }
          role={
            configurationState === "Configuration conflict" ||
            configurationState === "Save failed"
              ? "alert"
              : undefined
          }
        >
          {configurationState === "Saved"
            ? "Actions run the saved recipe shown above."
            : configurationState === "Configuration conflict"
              ? save.error instanceof ApiError && save.error.status === 409
                ? save.error.message
                : stale
                  ? "Another session changed this recipe. Refresh and reconcile the saved version; your local draft is preserved."
                  : editFailure instanceof ApiError
                    ? editFailure.message
                    : "This configuration conflicts with the saved recipe. Refresh and review it before retrying."
              : configurationState === "Save failed"
                ? "Save failed. Your draft is preserved; resolve the diagnostic and retry Save recipe before running."
                : configurationState === "Invalid configuration"
                  ? "Correct the invalid configuration before saving or running."
                  : configurationState === "Saving"
                    ? "Wait for the configuration save to finish."
                    : "Save the current recipe before running an action. Unsaved drafts never execute stale saved configuration."}
        </p>
        {!!recipe && (
          // Stays mounted while editing so a running operation keeps its monitor.
          <ExecuteConsole
            actions={workflow.actions}
            requestFor={requestFor}
            disabled={!canExecute || !!limitError || !!rateError}
          />
        )}
      </section>
    </>
  );
}

function Conversion({
  inventory,
  navigate,
  scope,
}: { inventory: Family[]; scope: string } & Nav) {
  const [kind, setKind] = useState("publication");
  const [ref, setRef] = useState("");
  const [target, setTarget] = useState("USD");
  const [name, setName] = useState("");
  const query = useQueryClient();
  const publication = kind === "publication";
  const file = useQuery({
    queryKey: ["recipe", kind, ref],
    queryFn: ({ signal }) =>
      api<Source>("/workflows/" + kind + "/" + encodeURIComponent(ref), signal),
    enabled: !publication && !!ref,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () =>
      post<{ name: string }>("/workflows/convert/create", {
        name,
        kind,
        reference: ref,
        target,
        version: publication ? "" : file.data?.version,
      }),
    onSuccess: async (result) => {
      await query.invalidateQueries({ queryKey: ["workflows"] });
      navigate("/workflows?family=convert&recipe=" + result.name);
    },
  });
  return (
    <section className="panel pad stack">
      <h2>Bind a conversion source</h2>
      <p className="muted">
        Choose a registered merge publication or an upstream recipe. This saves
        its fingerprint in a new TOML file. Review reference data before
        preparing the conversion.
      </p>
      <div className="row">
        <label className="stack">
          Source type
          <select
            value={kind}
            onChange={(event) => {
              setRef("");
              setKind(event.target.value);
              create.reset();
            }}
          >
            {["publication", "merge", "normalize", "acquisition"].map(
              (type) => (
                <option key={type} value={type}>
                  {title(type)}
                </option>
              ),
            )}
          </select>
        </label>
        {publication ? (
          <label className="stack">
            Registry publication ID
            <input
              placeholder="From Datasets"
              inputMode="numeric"
              value={ref}
              onChange={(event) => setRef(event.target.value)}
            />
          </label>
        ) : (
          <label className="stack">
            Source recipe
            <select
              value={ref}
              onChange={(event) => setRef(event.target.value)}
            >
              <option value="">Select a recipe</option>
              {inventory
                .find((item) => item.family === kind)
                ?.recipes.map((recipe) => (
                  <option key={recipe}>{recipe}</option>
                ))}
            </select>
          </label>
        )}
        <label className="stack">
          Target quote
          <input
            value={target}
            onChange={(event) => setTarget(event.target.value.toUpperCase())}
          />
        </label>
        <label className="stack">
          Conversion recipe name
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="my_conversion"
          />
        </label>
      </div>
      {publication && (
        <details className="wf-tools">
          <summary>Browse merged publications</summary>
          <Picker
            view="Merged"
            scope={scope + "/conversion"}
            single
            onApply={([selected]) => setRef(selected)}
          />
        </details>
      )}
      {!publication && file.data && (
        <details>
          <summary>
            Review {ref}.toml · {file.data.version.slice(0, 12)}
          </summary>
          <pre>{file.data.text}</pre>
        </details>
      )}
      <ErrorNotice error={create.error || file.error} />
      <div>
        <button
          disabled={
            create.isPending ||
            !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$/.test(name) ||
            !/^[A-Z0-9]{1,32}$/.test(target) ||
            (publication ? !/^[1-9][0-9]{0,18}$/.test(ref) : !file.data)
          }
          onClick={() => create.mutate()}
        >
          <Save /> Create conversion recipe
        </button>
      </div>
    </section>
  );
}

export function Workflows(props: Workspace) {
  const { navigate, context } = props;
  const url = new URLSearchParams(location.search);
  const inventory = useQuery({
    queryKey: ["workflows"],
    queryFn: ({ signal }) => api<Family[]>("/workflows", signal),
  });
  const family = url.get("family") || url.get("operation") || "pipeline";
  const workflow = inventory.data?.find((item) => item.family === family);
  const instrument =
    family === "acquisition" || family === "pipeline"
      ? url.get("instrument")
      : null;
  const recipe = instrument
    ? ""
    : (url.get("recipe") ?? workflow?.recipes[0] ?? "");
  const [actionSignal, setActionSignal] = useState<{
    kind: string;
    n: number;
  } | null>(null);
  const fireAction = (kind: string) =>
    setActionSignal((prev) => ({ kind, n: (prev?.n ?? 0) + 1 }));
  const scope = context.environment + "/" + context.registry;
  const dataType = url.get("data_type");
  const selection = instrument
    ? {
        "requests.1.exchange": url.get("exchange"),
        "requests.1.instrument_type": url.get("instrument_type"),
        "requests.1.market_category": url.get("market_category"),
        "requests.1.scope.identifier": instrument,
        ...(dataType === "trades" || dataType === "order_book_l2"
          ? { "requests.1.data_type": dataType }
          : {}),
      }
    : null;
  const validAppend = (item: unknown): item is AppendRequest => {
    if (!item || typeof item !== "object") return false;
    const candidate = item as Record<string, unknown>;
    return (
      typeof candidate.exchange === "string" &&
      candidate.exchange.length > 0 &&
      typeof candidate.instrument_type === "string" &&
      candidate.instrument_type.length > 0 &&
      typeof candidate.market_category === "string" &&
      candidate.market_category.length > 0 &&
      typeof candidate.identifier === "string" &&
      candidate.identifier.length > 0 &&
      (candidate.data_type === "trades" ||
        candidate.data_type === "order_book_l2")
    );
  };
  let append: AppendRequest | AppendRequest[] | null = null;
  try {
    const parsed = JSON.parse(url.get("append") ?? "null") as unknown;
    if (Array.isArray(parsed) && parsed.length && parsed.every(validAppend))
      append = parsed as AppendRequest[];
    else if (validAppend(parsed)) append = parsed;
  } catch {
    append = null;
  }
  // A new recipe created with both data types: the market draft carries the
  // first type; append the second as an unsaved edit on top of it.
  if (!append && instrument && url.get("data_types")) {
    const types = url
      .get("data_types")!
      .split(",")
      .filter((t) => t === "trades" || t === "order_book_l2");
    if (types.length === 2) {
      append = {
        exchange: url.get("exchange") ?? "",
        instrument_type: url.get("instrument_type") ?? "",
        market_category: url.get("market_category") ?? "",
        identifier: instrument,
        data_type: types[1] as AppendRequest["data_type"],
      };
    }
  }
  const market = useQuery({
    // Family distinguishes acquisition and pipeline templates: the same
    // instrument selection must never reuse another family's draft.
    queryKey: ["market-draft", family, scope, selection],
    queryFn: () => {
      if (
        !selection ||
        !Object.values(selection).every((value) => value && value.length <= 128)
      )
        throw new Error(
          "Return to Markets to select the exchange, instrument type and market category.",
        );
      return post<Form>("/workflows/form", {
        text: workflow?.template?.replace(
          /^# Working example.*$/m,
          "# Draft from instrument. Confirm eligibility and coverage.",
        ),
        changes: selection,
      });
    },
    enabled: !!instrument && !!workflow?.template,
    retry: false,
  });
  const identity = scope + "/" + JSON.stringify(selection);

  const file = useQuery({
    queryKey: ["recipe", family, recipe],
    queryFn: ({ signal }) =>
      api<Source>(
        "/workflows/" + family + "/" + encodeURIComponent(recipe),
        signal,
      ),
    enabled: !!workflow && !!recipe,
    retry: false,
  });
  const source = instrument
    ? market.data
      ? { text: market.data.text, version: "" }
      : null
    : recipe
      ? file.data
      : workflow?.template
        ? { text: workflow.template, version: "" }
        : null;
  const draftEntry = recipe
    ? drafts.get(scope + "/" + family + "/" + recipe)
    : undefined;
  const headerDirty =
    draftEntry !== undefined && file.data
      ? draftEntry.text !== file.data.text
      : false;
  return (
    <>
      <div className="between">
        <h1>Workflows</h1>
        <button onClick={() => navigate("/runs")}>
          <History />
          Runs
        </button>
      </div>
      <div className="row">
        {inventory.data?.map((item) => (
          <button
            key={item.family}
            aria-pressed={item === workflow}
            onClick={() => navigate("/workflows?family=" + item.family)}
          >
            {title(item.family)}
          </button>
        ))}
      </div>
      <ErrorNotice error={inventory.error || file.error || market.error} />
      {family === "normalize" && <Profiles context={context} />}
      {(family === "import" || family === "registration") && (
        <p>
          Bringing your own trades or depth file?{" "}
          <button type="button" onClick={() => navigate("/add-data")}>
            Use Add data
          </button>
        </p>
      )}
      {(family === "import" || family === "registration") && (
        <Imports key={family} {...props} />
      )}
      {workflow && (
        <>
          <div className="between">
            <div className="row">
              <label className="row">
                <Workflow /> Managed recipe
                <select
                  value={recipe}
                  disabled={
                    !workflow.template &&
                    family !== "convert" &&
                    !workflow.recipes.length
                  }
                  onChange={(event) =>
                    navigate(
                      "/workflows?family=" +
                        family +
                        "&recipe=" +
                        event.target.value,
                    )
                  }
                >
                  {!recipe && (workflow.template || family === "convert") && (
                    <option value="">Unsaved new recipe</option>
                  )}
                  {!workflow.template &&
                    family !== "convert" &&
                    !workflow.recipes.length && (
                      <option value="">No saved recipes</option>
                    )}
                  {workflow.recipes.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              {(workflow.template || family === "convert") && (
                <button
                  onClick={() =>
                    navigate("/workflows?family=" + family + "&recipe=")
                  }
                >
                  New recipe
                </button>
              )}
            </div>
            <div className="row recipe-toolbar-actions">
              <button
                disabled={!recipe || headerDirty}
                title={
                  !recipe
                    ? "Select a saved recipe first"
                    : headerDirty
                      ? "Save or discard unsaved changes first"
                      : "Duplicate the selected recipe"
                }
                onClick={() => fireAction("duplicate")}
              >
                Duplicate
              </button>
              <button
                disabled={!recipe || headerDirty}
                title={
                  !recipe
                    ? "Select a saved recipe first"
                    : headerDirty
                      ? "Save or discard unsaved changes first"
                      : "Archive the selected recipe"
                }
                onClick={() => fireAction("archive")}
              >
                Archive
              </button>
              <Archived key={family} family={family} workspace={props} />
              {recipe && (
                <details className="export-menu">
                  <summary>Export</summary>
                  <div className="export-menu-items">
                    <button onClick={() => fireAction("python")}>
                      View Python
                    </button>
                    <a
                      className="op-link"
                      href={
                        "data:text/plain;charset=utf-8," +
                        encodeURIComponent(file.data?.text ?? "")
                      }
                      download={recipe + ".toml"}
                    >
                      Export TOML
                    </a>
                  </div>
                </details>
              )}
              <button
                onClick={() => {
                  inventory.refetch();
                  if (recipe) file.refetch();
                }}
              >
                <RefreshCw />
                Refresh
              </button>
            </div>
          </div>

          {instrument && (
            <p className="op-warning">
              Draft from instrument · {instrument}. Review the dates and data
              type before saving.
            </p>
          )}
          {source ? (
            <Editor
              actionSignal={actionSignal}
              workspace={props}
              inventory={inventory.data ?? []}
              workflow={workflow}
              scope={identity}
              key={
                identity +
                family +
                "/" +
                recipe +
                JSON.stringify(append) +
                (url.get("nonce") ?? "")
              }
              recipe={recipe}
              source={source}
              append={append}
              navigate={navigate}
            />
          ) : (
            family === "convert" &&
            !recipe &&
            inventory.data && (
              <Conversion
                scope={scope}
                inventory={inventory.data}
                navigate={navigate}
              />
            )
          )}
        </>
      )}
    </>
  );
}
