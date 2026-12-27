import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { usePersistentState } from "./persistence";
import {
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  CloudDownload,
  Columns3,
  Copy,
  FilePlus2,
  Filter,
  RefreshCw,
  Search,
  Settings2,
  X,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { Indicator, MarketSetup, useMarketStatus } from "./InventoryStatus";
import { Maintenance } from "./InventoryPolicies";
import { Facts, Confirm, useReview, title } from "./InventoryReview";
import {
  EXCHANGE_LABELS,
  exchangeLabel,
  formatDecimal,
  formatExactOrDash,
  formatNsDate,
  formatPercent,
  formatPrice,
  formatRelativeTime,
  formatUtcTimestamp,
  isActiveStatus,
  marketLabel,
  statusLabel,
} from "./format";
import "./Inventory.css";

type Page = components["schemas"]["InventoryPage"];
type Row = Record<string, string>;
type Tab = "instruments" | "rankings" | "exchanges" | "specifications";

const EXCHANGES = ["bybit", "binance", "okx", "bitget", "gateio"];
const CATEGORIES = ["linear", "spot", "inverse"];
const INSTRUMENT_TYPES = ["spot", "perpetual", "future"];
const PAGE_SIZE = 25;

type ColumnDef = {
  key: string;
  label: string;
  sort?: string;
  numeric?: boolean;
  defaultVisible?: boolean;
};

const INSTRUMENT_COLUMNS: ColumnDef[] = [
  { key: "symbol", label: "Instrument", sort: "symbol", defaultVisible: true },
  {
    key: "exchange",
    label: "Exchange",
    sort: "exchange",
    defaultVisible: true,
  },
  {
    key: "market_category",
    label: "Market category",
    sort: "market_category",
    defaultVisible: true,
  },
  {
    key: "instrument_type",
    label: "Instrument type",
    sort: "instrument_type",
    defaultVisible: true,
  },
  {
    key: "last_price",
    label: "Last price",
    sort: "last_price",
    numeric: true,
    defaultVisible: true,
  },
  {
    key: "turnover_24h",
    label: "24h turnover",
    sort: "turnover",
    numeric: true,
    defaultVisible: true,
  },
  {
    key: "status",
    label: "Trading status",
    sort: "status",
    defaultVisible: true,
  },
  { key: "base_asset", label: "Base asset" },
  { key: "quote_asset", label: "Quote asset" },
  { key: "settlement_asset", label: "Settlement asset" },
  {
    key: "volume_24h_base",
    label: "Volume (base)",
    sort: "volume",
    numeric: true,
  },
  {
    key: "open_interest",
    label: "Open interest",
    sort: "open_interest",
    numeric: true,
  },
  {
    key: "funding_rate",
    label: "Funding rate",
    sort: "funding_rate",
    numeric: true,
  },
  { key: "tick_size", label: "Tick size", numeric: true },
  { key: "qty_step", label: "Quantity step", numeric: true },
  { key: "min_qty", label: "Min quantity", numeric: true },
  { key: "contract_value", label: "Contract value", numeric: true },
  { key: "launch_time_ns", label: "Launch date" },
  { key: "expiry_ns", label: "Expiration date" },
  {
    key: "source_observed_at",
    label: "Observation timestamp",
    sort: "observed",
  },
  { key: "stale", label: "Data freshness", sort: "fetched" },
];

const DEFAULT_COLS = INSTRUMENT_COLUMNS.filter((c) => c.defaultVisible).map(
  (c) => c.key,
);

const actionable = (row: Row) =>
  !!(
    row.symbol &&
    row.exchange &&
    row.instrument_type &&
    row.market_category &&
    EXCHANGES.includes(row.exchange) &&
    CATEGORIES.includes(row.market_category)
  );

const identityKey = (row: Row) =>
  [row.exchange, row.market_category, row.instrument_type, row.symbol].join(
    "|",
  );

function renderInstrumentCell(row: Row, key: string) {
  switch (key) {
    case "exchange":
      return exchangeLabel(row.exchange);
    case "market_category":
      return marketLabel(row.market_category);
    case "instrument_type":
      return marketLabel(row.instrument_type);
    case "last_price":
      return (
        <span title={row.last_price || undefined}>
          {formatPrice(row.last_price)}
        </span>
      );
    case "turnover_24h": {
      if (!row.turnover_24h) return "—";
      const unit = row.turnover_denomination
        ? ` ${row.turnover_denomination}`
        : "";
      const est =
        row.turnover_estimated === "True" || row.turnover_estimated === "true";
      return (
        <span
          title={`Exact: ${row.turnover_24h}${unit}${est ? " (estimated)" : ""}`}
        >
          {formatDecimal(row.turnover_24h, { compact: true })}
          {unit && <span className="muted">{unit}</span>}
          {est && <span className="badge-est">Est.</span>}
        </span>
      );
    }
    case "status":
      return (
        <span
          className={
            isActiveStatus(row.status) ? "status-active" : "status-inactive"
          }
          title={row.status || undefined}
        >
          {statusLabel(row.status)}
        </span>
      );
    case "volume_24h_base":
      return row.volume_24h_base ? (
        <span title={row.volume_24h_base}>
          {formatDecimal(row.volume_24h_base, { compact: true })}
          {row.base_asset && <span className="muted"> {row.base_asset}</span>}
        </span>
      ) : (
        "—"
      );
    case "open_interest":
      return row.open_interest ? (
        <span title={row.open_interest}>
          {formatDecimal(row.open_interest, { compact: true })}
          {row.open_interest_unit && (
            <span className="muted"> {row.open_interest_unit}</span>
          )}
        </span>
      ) : (
        "—"
      );
    case "funding_rate":
      return (
        <span title={row.funding_rate || undefined}>
          {formatPercent(row.funding_rate)}
        </span>
      );
    case "tick_size":
    case "qty_step":
    case "min_qty":
      return formatExactOrDash(row[key]);
    case "contract_value":
      return row.contract_value ? (
        <span>
          {row.contract_value}
          {row.contract_value_asset && (
            <span className="muted"> {row.contract_value_asset}</span>
          )}
        </span>
      ) : (
        "—"
      );
    case "launch_time_ns":
    case "expiry_ns":
      return formatNsDate(row[key]);
    case "source_observed_at":
      return row.source_observed_at ? (
        <span title={formatUtcTimestamp(row.source_observed_at)}>
          {formatRelativeTime(row.source_observed_at)}
        </span>
      ) : (
        "—"
      );
    case "stale": {
      if (!row.observation_id) return <span className="muted">Missing</span>;
      const isStale = row.stale === "True" || row.stale === "true";
      return (
        <span className={isStale ? "status-stale" : "status-active"}>
          {isStale ? "Stale" : "Fresh"}
        </span>
      );
    }
    default:
      return row[key] || "—";
  }
}

function Pager({
  offset,
  pageSize = PAGE_SIZE,
  more,
  go,
}: {
  offset: number;
  pageSize?: number;
  more: boolean;
  go: (offset: number) => void;
}) {
  return (
    <div className="row">
      <button
        type="button"
        aria-label="Previous page"
        disabled={!offset}
        onClick={() => go(Math.max(0, offset - pageSize))}
      >
        <ChevronLeft size={16} />
      </button>
      <span className="muted">Page {1 + Math.floor(offset / pageSize)}</span>
      <button
        type="button"
        aria-label="Next page"
        disabled={!more}
        onClick={() => go(offset + pageSize)}
      >
        <ChevronRight size={16} />
      </button>
    </div>
  );
}

function Declaration() {
  const [entity, kind] = useState("exchange");
  const [declaration, edit] = useState("");
  const [saved, record] = useState<Row>();
  const { step, close, review, busy, error } = useReview();
  const draft = { entity, declaration };
  const validate = useMutation({
    mutationFn: () => post<Row>("/inventory/catalogue/validate", draft),
  });
  if (step) return <Confirm step={step} back={close} done={record} />;
  if (saved)
    return (
      <section className="panel pad stack">
        <p role="status">Registration checked against the selected registry.</p>
        <Facts data={saved} />
        <button
          onClick={() => {
            record(undefined);
            edit("");
            validate.reset();
          }}
        >
          Another declaration
        </button>
      </section>
    );
  return (
    <section className="panel pad stack">
      <h2>Register a declaration</h2>
      <p>
        Paste a declaration in TOML. Check its fields before reviewing the
        registry changes.{" "}
        <a
          href="https://flowdrivenml.github.io/finthesis/examples/catalogue/"
          target="_blank"
          rel="noreferrer"
        >
          Examples ↗
        </a>
      </p>
      <label>
        Declaration type
        <select
          value={entity}
          onChange={(e) => {
            kind(e.target.value);
            validate.reset();
          }}
        >
          <option value="exchange">Exchange</option>
          <option value="instrument">Instrument</option>
          <option value="specs">Specification</option>
        </select>
      </label>
      <textarea
        className="mono"
        aria-label="Declaration TOML"
        rows={8}
        required
        maxLength={32768}
        value={declaration}
        onChange={(e) => {
          edit(e.target.value);
          validate.reset();
        }}
      />
      <div className="row">
        <button
          disabled={!declaration || validate.isPending || busy}
          onClick={() => validate.mutate()}
        >
          Validate declaration
        </button>
        <button
          disabled={!declaration || busy}
          className="primary"
          onClick={() => review(draft, "Confirm registration")}
        >
          Review declaration
        </button>
      </div>
      {validate.data && (
        <>
          <h3 role="status">Valid declaration</h3>
          <Facts data={validate.data} />
        </>
      )}
      {(error || validate.error) && (
        <p role="alert">{(error ?? validate.error)?.message}</p>
      )}
    </section>
  );
}

type MenuState = { row: Row; trigger: HTMLElement };
type Destination = { rows: Row[]; family: string };

function InstrumentMenu({
  menu,
  onDestination,
  onCopy,
  close,
}: {
  menu: MenuState;
  onDestination: (destination: Destination) => void;
  onCopy: (symbol: string) => void;
  close: (restoreFocus: boolean) => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const [position, setPosition] = useState<{ x: number; y: number } | null>(
    null,
  );
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const margin = 8;
    const trigger = menu.trigger.getBoundingClientRect();
    const x = Math.max(
      margin,
      Math.min(trigger.left, window.innerWidth - rect.width - margin),
    );
    const y =
      trigger.bottom + 4 + rect.height <= window.innerHeight - margin
        ? trigger.bottom + 4
        : Math.max(margin, trigger.top - rect.height - 4);
    setPosition({ x, y });
  }, [menu.trigger]);
  useEffect(() => {
    if (position) first.current?.focus();
  }, [position]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close(true);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const buttons =
          root.current?.querySelectorAll<HTMLButtonElement>("button");
        if (!buttons?.length) return;
        const index = Array.from(buttons).indexOf(
          document.activeElement as HTMLButtonElement,
        );
        const next =
          buttons[
            (index + (e.key === "ArrowDown" ? 1 : -1) + buttons.length) %
              buttons.length
          ];
        next?.focus();
      }
    };
    const onPointer = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) close(false);
    };
    const dismiss = () => close(false);
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("scroll", dismiss, true);
    window.addEventListener("resize", dismiss);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("scroll", dismiss, true);
      window.removeEventListener("resize", dismiss);
    };
  }, [close]);
  const go = (family: string) => {
    close(false);
    onDestination({ rows: [menu.row], family });
  };
  return (
    <div
      ref={root}
      className="instrument-menu"
      role="menu"
      aria-label={menu.row.symbol + " actions"}
      style={
        position
          ? { left: position.x, top: position.y }
          : { visibility: "hidden" }
      }
    >
      <p className="instrument-menu-head">
        <strong>{menu.row.symbol}</strong>
        <span>
          {exchangeLabel(menu.row.exchange)} ·{" "}
          {marketLabel(menu.row.market_category)}
        </span>
      </p>
      <button ref={first} role="menuitem" onClick={() => go("acquisition")}>
        Add to acquisition recipe
      </button>
      <button role="menuitem" onClick={() => go("pipeline")}>
        Add to pipeline
      </button>
      <button
        role="menuitem"
        onClick={() => {
          onCopy(menu.row.symbol);
          close(true);
        }}
      >
        Copy symbol
      </button>
    </div>
  );
}

function readUnsavedDraft(family: string): string | null {
  try {
    const record = JSON.parse(
      sessionStorage.getItem("finthesis:unsaved-draft") ?? "null",
    ) as { family?: string; recipe?: string } | null;
    return record?.family === family && record.recipe ? record.recipe : null;
  } catch {
    return null;
  }
}

function DestinationDialog({
  destination,
  navigate,
  close,
}: {
  destination: Destination;
  navigate: Workspace["navigate"];
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [dataChoice, setDataChoice] = useState<
    "trades" | "order_book_l2" | "both"
  >(() => {
    // The type chosen on a data source page, if the reader came from one.
    return new URLSearchParams(location.search).get("data") === "order_book_l2"
      ? "order_book_l2"
      : "trades";
  });
  const [target, setTarget] = useState<"new" | "draft" | "existing">("new");
  const [existing, setExisting] = useState("");
  const workflows = useQuery({
    queryKey: ["workflows"],
    queryFn: ({ signal }) =>
      api<{ family: string; recipes: string[] }[]>("/workflows", signal),
  });
  const recipes =
    workflows.data?.find((item) => item.family === destination.family)
      ?.recipes ?? [];
  const unsaved = readUnsavedDraft(destination.family);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const dataTypes: ("trades" | "order_book_l2")[] =
    dataChoice === "both" ? ["trades", "order_book_l2"] : [dataChoice];
  const confirm = () => {
    const { rows, family } = destination;
    const uniqueRows = [
      ...new Map(rows.map((r) => [identityKey(r), r])).values(),
    ];
    const toAppend = (row: Row, data_type: string) => ({
      exchange: row.exchange,
      market_category: row.market_category,
      instrument_type: row.instrument_type,
      identifier: row.symbol,
      data_type,
    });
    if (target === "new") {
      const [first, ...rest] = uniqueRows;
      const identity = {
        exchange: first.exchange,
        market_category: first.market_category,
        instrument_type: first.instrument_type,
        instrument: first.symbol,
      };
      const appends = [
        ...dataTypes.slice(1).map((data_type) => toAppend(first, data_type)),
        ...rest.flatMap((row) =>
          dataTypes.map((data_type) => toAppend(row, data_type)),
        ),
      ];
      navigate(
        "/workflows?" +
          new URLSearchParams({
            family,
            ...identity,
            data_type: dataTypes[0],
            ...(appends.length
              ? {
                  append: JSON.stringify(appends),
                  nonce: Math.random().toString(36).slice(2),
                }
              : {}),
          }),
      );
      return;
    }
    const recipe = target === "draft" ? unsaved : existing;
    if (!recipe) return;
    const appends = uniqueRows.flatMap((row) =>
      dataTypes.map((data_type) => toAppend(row, data_type)),
    );
    navigate(
      "/workflows?" +
        new URLSearchParams({
          family,
          recipe,
          append: JSON.stringify(appends.length === 1 ? appends[0] : appends),
          nonce: Math.random().toString(36).slice(2),
        }),
    );
  };
  return (
    <dialog
      ref={dialog}
      className="destination-dialog"
      aria-label={`Add ${destination.rows.length > 1 ? destination.rows.length + " instruments" : destination.rows[0].symbol} to ${destination.family}`}
      onClose={close}
    >
      <div className="destination-head">
        <div>
          <h2>
            {destination.rows.length > 1
              ? destination.rows.length + " instruments"
              : destination.rows[0].symbol}
          </h2>
          <p>
            {destination.rows.length > 1
              ? destination.rows.map((row) => row.symbol).join(", ")
              : exchangeLabel(destination.rows[0].exchange) +
                " · " +
                marketLabel(destination.rows[0].market_category) +
                " · " +
                marketLabel(destination.rows[0].instrument_type)}
          </p>
        </div>
        <button
          className="icon destination-close"
          aria-label="Close"
          onClick={() => dialog.current?.close()}
        >
          ×
        </button>
      </div>
      <div className="destination-section">
        <span className="destination-label" id="data-type-label">
          Data type
        </span>
        <div
          className="segmented"
          role="radiogroup"
          aria-labelledby="data-type-label"
        >
          {(
            [
              ["trades", "Trades"],
              ["order_book_l2", "Depth"],
              ["both", "Both"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={dataChoice === value}
              className={dataChoice === value ? "selected" : ""}
              onClick={() => setDataChoice(value)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <fieldset className="destination-section">
        <legend className="destination-label">Destination</legend>
        <label className="destination-option">
          <input
            type="radio"
            name="destination"
            checked={target === "new"}
            onChange={() => setTarget("new")}
          />
          Create new {destination.family === "pipeline" ? "pipeline" : "recipe"}
        </label>
        {unsaved && (
          <label className="destination-option">
            <input
              type="radio"
              name="destination"
              checked={target === "draft"}
              onChange={() => setTarget("draft")}
            />
            Add to current draft
          </label>
        )}
        {recipes.length > 0 && (
          <label className="destination-option">
            <input
              type="radio"
              name="destination"
              checked={target === "existing"}
              onChange={() => setTarget("existing")}
            />
            Add to existing{" "}
            {destination.family === "pipeline" ? "pipeline" : "recipe"}
          </label>
        )}
      </fieldset>
      {target === "existing" && (
        <label className="destination-select">
          <span className="destination-label">Select</span>
          <select
            value={existing}
            onChange={(e) => setExisting(e.target.value)}
          >
            <option value="">
              Select a{" "}
              {destination.family === "pipeline" ? "pipeline" : "recipe"}
            </option>
            {recipes.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      <p className="muted destination-note">
        Changes remain unsaved until explicitly saved.
      </p>
      <div className="destination-actions">
        <button onClick={() => dialog.current?.close()}>Cancel</button>
        <button
          className="primary"
          disabled={target === "existing" && !existing}
          onClick={confirm}
        >
          Add {dataTypes.length > 1 ? "2 requests" : "request"}
        </button>
      </div>
    </dialog>
  );
}

type InstrumentFilters = {
  exchanges: string[];
  markets: string[];
  instrument_type: string;
  base_asset: string;
  quote_asset: string;
  settlement_asset: string;
  status: string;
  active_only: boolean;
  availability: string;
  freshness: string;
  symbols: string;
  turnover_denomination: string;
  min_turnover: string;
  max_turnover: string;
};

const EMPTY_FILTERS: InstrumentFilters = {
  exchanges: [],
  markets: [],
  instrument_type: "",
  base_asset: "",
  quote_asset: "",
  settlement_asset: "",
  status: "",
  active_only: false,
  availability: "",
  freshness: "",
  symbols: "",
  turnover_denomination: "",
  min_turnover: "",
  max_turnover: "",
};

function toggleList(list: string[], item: string): string[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

function RankingsView({
  navigate,
  onOpenMenu,
  selected,
  onToggleSelect,
  onClearSelection,
  onDestination,
}: {
  navigate: Workspace["navigate"];
  onOpenMenu: (row: Row, trigger: HTMLElement) => void;
  selected: Map<string, Row>;
  onToggleSelect: (
    row: Row,
    index: number,
    shift: boolean,
    rows: Row[],
  ) => void;
  onClearSelection: () => void;
  onDestination: (dest: Destination) => void;
}) {
  const [policyFilter, setPolicyFilter] = usePersistentState(
    "markets:ranking:policy",
    "",
  );
  const [snapshotId, setSnapshotId] = useState("");
  const [limitChoice, setLimitChoice] = usePersistentState<string>(
    "markets:ranking:limit",
    "25",
  );
  const [customLimit, setCustomLimit] = useState("25");
  const [searchDraft, setSearchDraft] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [showExcluded, setShowExcluded] = useState(false);
  const { step, close, review, busy, error: reviewError } = useReview();

  const snapshotsQuery = useQuery({
    queryKey: ["inventory", "ranking-snapshots"],
    queryFn: ({ signal }) =>
      api<Row[]>("/inventory/rankings/snapshots?limit=100", signal),
  });

  const policies = useMemo(() => {
    const names = new Set<string>();
    for (const s of snapshotsQuery.data ?? []) {
      if (s.policy_name) names.add(s.policy_name);
    }
    return [...names].sort();
  }, [snapshotsQuery.data]);

  const activePolicy = useMemo(() => {
    if (policyFilter && policies.includes(policyFilter)) return policyFilter;
    if (policies.includes("turnover")) return "turnover";
    return policies[0] ?? "";
  }, [policyFilter, policies]);

  const policySnapshots = useMemo(
    () =>
      (snapshotsQuery.data ?? []).filter(
        (s) => !activePolicy || s.policy_name === activePolicy,
      ),
    [snapshotsQuery.data, activePolicy],
  );

  const activeSnapshot = useMemo(() => {
    if (snapshotId) {
      const match = policySnapshots.find((s) => s.id === snapshotId);
      if (match) return match;
    }
    return policySnapshots[0];
  }, [policySnapshots, snapshotId]);

  const limit = useMemo(() => {
    if (limitChoice === "custom") {
      const parsed = Number(customLimit);
      return Number.isInteger(parsed) && parsed >= 1 && parsed <= 200
        ? parsed
        : 25;
    }
    return Number(limitChoice) || 25;
  }, [limitChoice, customLimit]);

  const entriesUrl = activeSnapshot
    ? "/inventory/rankings?" +
      new URLSearchParams({
        snapshot: activeSnapshot.id,
        offset: String(offset),
        limit: String(limit),
        excluded: String(showExcluded),
        ...(searchQuery ? { search: searchQuery } : {}),
      })
    : "";

  const entriesQuery = useQuery({
    queryKey: ["inventory", entriesUrl],
    enabled: !!activeSnapshot,
    queryFn: ({ signal }) => api<Page>(entriesUrl, signal),
  });

  if (step) {
    return (
      <Confirm
        step={step}
        back={close}
        done={() => {
          void snapshotsQuery.refetch();
        }}
      />
    );
  }

  const isVolume = activeSnapshot?.metric === "volume";
  const rows = entriesQuery.data?.rows ?? [];

  // Group rows by base asset when viewing a volume ranking so different base
  // assets are never collapsed into an invalid global ranking.
  const grouped = isVolume
    ? rows.reduce<Record<string, Row[]>>((acc, row) => {
        const key = row.base_asset || "Unknown";
        (acc[key] ??= []).push(row);
        return acc;
      }, {})
    : null;

  const isPreset = activePolicy === "turnover" || activePolicy === "volume";

  const renderTable = (tableRows: Row[], groupLabel?: string) => (
    <div key={groupLabel ?? "all"} className="stack">
      {groupLabel && (
        <h3 className="ranking-group-heading">
          {groupLabel}{" "}
          <span className="muted">({tableRows.length} entries)</span>
        </h3>
      )}
      <div className="panel table-wrap">
        <table>
          <thead>
            <tr>
              <th className="check-col"></th>
              <th>Rank</th>
              <th>Instrument</th>
              <th>Exchange</th>
              <th>Market category</th>
              <th>Metric</th>
              <th className="num">Value</th>
              <th>Unit</th>
              <th>Observation time</th>
              <th>Eligibility</th>
            </tr>
          </thead>
          <tbody>
            {tableRows.map((r, i) => {
              const rank = isVolume ? r.group_rank : r.position;
              const value = isVolume ? r.score : (r.score ?? r.native_turnover);
              const unit = isVolume
                ? r.volume_unit || r.base_asset || "base"
                : activeSnapshot?.comparison_currency || r.native_unit || "—";
              const excluded = !rank;
              const est =
                r.turnover_estimated === "True" ||
                r.turnover_estimated === "true" ||
                r.volume_estimated === "True";
              return (
                <tr
                  key={r.instrument_reference || i}
                  className={excluded ? "muted" : ""}
                >
                  <td className="check-col">
                    {actionable(r) && (
                      <input
                        type="checkbox"
                        aria-label={"Select " + r.symbol}
                        checked={selected.has(identityKey(r))}
                        onClick={(e) =>
                          onToggleSelect(r, i, e.shiftKey, tableRows)
                        }
                        onChange={() => {}}
                      />
                    )}
                  </td>
                  <td className="mono">{rank ?? "—"}</td>
                  <td>
                    {actionable(r) ? (
                      <button
                        className="sym-btn"
                        aria-haspopup="menu"
                        onClick={(e) => onOpenMenu(r, e.currentTarget)}
                      >
                        {r.symbol}
                      </button>
                    ) : (
                      r.symbol || r.instrument_reference
                    )}
                  </td>
                  <td>{exchangeLabel(r.exchange)}</td>
                  <td>{marketLabel(r.market_category)}</td>
                  <td>{isVolume ? "24h volume" : "24h turnover"}</td>
                  <td
                    className="num"
                    title={value ? `Exact: ${value}` : undefined}
                  >
                    {value ? formatDecimal(value, { compact: true }) : "—"}
                    {est && <span className="badge-est">Est.</span>}
                  </td>
                  <td>{unit}</td>
                  <td
                    title={
                      r.source_observed_at
                        ? formatUtcTimestamp(r.source_observed_at)
                        : undefined
                    }
                  >
                    {r.source_observed_at
                      ? formatRelativeTime(r.source_observed_at)
                      : "—"}
                  </td>
                  <td>
                    {excluded ? (
                      <span
                        className="status-stale"
                        title={r.exclusion_reason || undefined}
                      >
                        Excluded
                        {r.exclusion_reason ? `: ${r.exclusion_reason}` : ""}
                      </span>
                    ) : (
                      <span className="status-active">Eligible</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );

  return (
    <div className="stack">
      <div className="ranking-toolbar panel pad">
        <div className="row ranking-controls">
          <label className="inline-label">
            Ranking
            <select
              aria-label="Ranking selector"
              value={activePolicy}
              onChange={(e) => {
                setPolicyFilter(e.target.value);
                setSnapshotId("");
                setOffset(0);
              }}
            >
              {!policies.length && <option value="">None published</option>}
              {policies.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-label">
            Snapshot
            <select
              aria-label="Historical snapshot"
              value={activeSnapshot?.id ?? ""}
              disabled={!policySnapshots.length}
              onChange={(e) => {
                setSnapshotId(e.target.value);
                setOffset(0);
              }}
            >
              {policySnapshots.map((s, idx) => (
                <option key={s.id} value={s.id}>
                  {idx === 0 ? "Latest · " : ""}
                  {formatUtcTimestamp(s.created_at)}
                  {s.partial_universe === "True" ||
                  s.partial_universe === "true"
                    ? " (partial)"
                    : ""}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-label">
            Limit
            <select
              aria-label="Result limit"
              value={limitChoice}
              onChange={(e) => {
                setLimitChoice(e.target.value);
                setOffset(0);
              }}
            >
              <option value="10">Top 10</option>
              <option value="25">Top 25</option>
              <option value="50">Top 50</option>
              <option value="100">Top 100</option>
              <option value="custom">Custom</option>
            </select>
          </label>
          {limitChoice === "custom" && (
            <input
              type="number"
              min={1}
              max={200}
              aria-label="Custom result limit"
              value={customLimit}
              style={{ width: 72 }}
              onChange={(e) => {
                setCustomLimit(e.target.value);
                setOffset(0);
              }}
            />
          )}
        </div>
        <div className="row">
          {activePolicy && (
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                review(
                  { action: "build", name: activePolicy },
                  "Recalculate ranking",
                )
              }
              title="Generate a ranking snapshot from stored observations"
            >
              <RefreshCw size={14} /> Recalculate
            </button>
          )}
          {isPreset && (
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                review(
                  { action: "update", name: activePolicy },
                  "Refresh market data",
                )
              }
              title="Contact providers to update observations and publish"
            >
              <CloudDownload size={14} /> Refresh market data
            </button>
          )}
          <button
            type="button"
            className="icon"
            title="Ranking rules settings"
            aria-label="Ranking settings"
            onClick={() =>
              navigate(
                "/configuration?section=rankings" +
                  (activePolicy
                    ? "&policy=" + encodeURIComponent(activePolicy)
                    : ""),
              )
            }
          >
            <Settings2 size={16} />
          </button>
        </div>
      </div>

      {reviewError && <p role="alert">{reviewError.message}</p>}
      {snapshotsQuery.error && (
        <p role="alert">{snapshotsQuery.error.message}</p>
      )}
      {entriesQuery.error && <p role="alert">{entriesQuery.error.message}</p>}

      {!snapshotsQuery.isLoading && !activeSnapshot ? (
        <div className="panel pad stack">
          <h2>No published rankings yet</h2>
          <p className="muted">
            Configure ranking rules in Configuration or run a preset refresh to
            publish your first ranking snapshot.
          </p>
          <div className="row">
            <button
              className="primary"
              onClick={() => navigate("/configuration?section=rankings")}
            >
              <Settings2 size={14} /> Open ranking rules
            </button>
          </div>
        </div>
      ) : activeSnapshot ? (
        <>
          <div className="between">
            <div className="row">
              <form
                className="row"
                onSubmit={(e) => {
                  e.preventDefault();
                  setOffset(0);
                  setSearchQuery(searchDraft.trim());
                }}
              >
                <input
                  aria-label="Search inventory"
                  placeholder="Filter symbol…"
                  value={searchDraft}
                  onChange={(e) => setSearchDraft(e.target.value)}
                />
                <button type="submit">
                  <Search size={14} /> Search
                </button>
              </form>
              <label className="inventory-check">
                <input
                  type="checkbox"
                  checked={showExcluded}
                  onChange={(e) => {
                    setShowExcluded(e.target.checked);
                    setOffset(0);
                  }}
                />
                Show excluded
              </label>
            </div>
            <div className="row">
              <span className="muted">
                {activeSnapshot.included_count} ranked /{" "}
                {activeSnapshot.universe_count} universe
                {isVolume ? " · Grouped by base asset" : ""}
              </span>
              <Pager
                offset={offset}
                pageSize={limit}
                more={!!entriesQuery.data?.more}
                go={setOffset}
              />
            </div>
          </div>

          {selected.size > 0 && (
            <div className="selection-bar" role="status">
              <strong>{selected.size} selected</strong>
              <button
                onClick={() =>
                  onDestination({
                    rows: [...selected.values()],
                    family: "acquisition",
                  })
                }
              >
                Add to acquisition recipe
              </button>
              <button
                onClick={() =>
                  onDestination({
                    rows: [...selected.values()],
                    family: "pipeline",
                  })
                }
              >
                Add to pipeline
              </button>
              <button onClick={onClearSelection}>Clear selection</button>
            </div>
          )}

          {entriesQuery.isLoading ? (
            <p role="status">Loading ranking snapshot…</p>
          ) : !rows.length ? (
            <div className="panel pad">
              <p className="muted">No instruments match this filter.</p>
            </div>
          ) : grouped ? (
            Object.entries(grouped).map(([asset, groupRows]) =>
              renderTable(groupRows, asset),
            )
          ) : (
            renderTable(rows)
          )}

          <Maintenance snapshot={activeSnapshot.id} navigate={navigate} />
        </>
      ) : (
        <p role="status">Loading rankings…</p>
      )}
    </div>
  );
}

function Browser({
  navigate,
  initialTab,
}: {
  navigate: Workspace["navigate"];
  initialTab: Tab;
}) {
  const [tab, setTab] = usePersistentState<Tab>("markets:tab", initialTab);
  const [searchDraft, setSearchDraft] = useState("");
  const [searchQuery, setSearchQuery] = usePersistentState(
    "markets:search",
    "",
  );
  const [filters, setFilters] = usePersistentState<InstrumentFilters>(
    "markets:filters",
    EMPTY_FILTERS,
  );
  const [showFilters, setShowFilters] = useState(false);
  const [showCols, setShowCols] = useState(false);
  const [visibleCols, setVisibleCols] = usePersistentState<string[]>(
    "markets:columns",
    DEFAULT_COLS,
  );
  const [sort, setSort] = usePersistentState("markets:sort", "identity");
  const [order, setOrder] = usePersistentState<"asc" | "desc" | "">(
    "markets:order",
    "",
  );
  const [offset, setOffset] = usePersistentState("markets:offset", 0);
  const [mode, setMode] = useState<"browse" | "sync" | "declare">("browse");
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [destination, setDestination] = useState<Destination | null>(null);
  const [selected, setSelected] = useState<Map<string, Row>>(() => new Map());
  const [lastIndex, setLastIndex] = useState(-1);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const paramTab = new URLSearchParams(location.search).get("tab");
    if (
      paramTab === "instruments" ||
      paramTab === "rankings" ||
      paramTab === "exchanges" ||
      paramTab === "specifications"
    ) {
      setTab(paramTab);
    }
  }, [setTab]);

  // Arriving from a data source: show that exchange's markets.
  useEffect(() => {
    const url = new URLSearchParams(location.search);
    const exchange = url.get("exchange");
    if (!exchange) return;
    const category = url.get("category");
    setFilters({
      ...EMPTY_FILTERS,
      exchanges: [exchange],
      markets: category ? [category] : [],
    });
    setOffset(0);
  }, [setFilters, setOffset]);

  const provider = useMarketStatus(true);

  const buildInstrumentParams = useCallback(
    (targetOffset: number, limit = PAGE_SIZE) => {
      const p = new URLSearchParams({
        offset: String(targetOffset),
        limit: String(limit),
        sort,
      });
      if (order) p.set("order", order);
      if (searchQuery) p.set("search", searchQuery);
      for (const ex of filters.exchanges) p.append("exchanges", ex);
      for (const mkt of filters.markets) p.append("markets", mkt);
      if (filters.instrument_type)
        p.set("instrument_type", filters.instrument_type);
      if (filters.base_asset) p.set("base_asset", filters.base_asset);
      if (filters.quote_asset) p.set("quote_asset", filters.quote_asset);
      if (filters.settlement_asset)
        p.set("settlement_asset", filters.settlement_asset);
      if (filters.status) p.set("status", filters.status);
      if (filters.active_only) p.set("active_only", "true");
      if (filters.availability) p.set("availability", filters.availability);
      if (filters.freshness) p.set("freshness", filters.freshness);
      if (filters.symbols) p.set("symbols", filters.symbols);
      if (filters.turnover_denomination)
        p.set("turnover_denomination", filters.turnover_denomination);
      if (filters.min_turnover) p.set("min_turnover", filters.min_turnover);
      if (filters.max_turnover) p.set("max_turnover", filters.max_turnover);
      return p;
    },
    [filters, order, searchQuery, sort],
  );

  const queryPath = useMemo(() => {
    if (tab === "instruments")
      return "/inventory/markets?" + buildInstrumentParams(offset);
    if (tab === "exchanges") {
      const p = new URLSearchParams({
        entity: "exchange",
        offset: String(offset),
        search: searchQuery,
      });
      return "/inventory/catalogue?" + p;
    }
    if (tab === "specifications") {
      const p = new URLSearchParams({
        current: "true",
        offset: String(offset),
        search: searchQuery,
      });
      return "/inventory/evidence?" + p;
    }
    return "";
  }, [tab, buildInstrumentParams, offset, searchQuery]);

  const results = useQuery({
    queryKey: ["inventory", queryPath],
    staleTime: 0,
    enabled: mode === "browse" && tab !== "rankings" && !!queryPath,
    refetchInterval:
      provider.data?.active && tab === "instruments" ? 2000 : false,
    queryFn: ({ signal }) => api<Page>(queryPath, signal),
  });

  const handleToggleSelect = useCallback(
    (row: Row, index: number, shift: boolean, rows: Row[]) => {
      setSelected((current) => {
        const next = new Map(current);
        if (shift && lastIndex >= 0) {
          const [from, to] = [
            Math.min(lastIndex, index),
            Math.max(lastIndex, index),
          ];
          for (let i = from; i <= to; i++) {
            const candidate = rows[i];
            if (candidate && actionable(candidate))
              next.set(identityKey(candidate), candidate);
          }
        } else if (next.has(identityKey(row))) {
          next.delete(identityKey(row));
        } else {
          next.set(identityKey(row), row);
        }
        return next;
      });
      setLastIndex(index);
    },
    [lastIndex],
  );

  async function selectAllMatching() {
    const collected = new Map<string, Row>();
    for (let cursor = 0; cursor < 500; cursor += 100) {
      const params = buildInstrumentParams(cursor, 100);
      const data = await api<Page>("/inventory/markets?" + params);
      for (const row of data.rows) {
        if (actionable(row)) collected.set(identityKey(row), row);
      }
      if (!data.more) break;
    }
    setSelected(collected);
  }

  const closeMenu = useCallback((restoreFocus: boolean) => {
    setMenu((current) => {
      if (restoreFocus && current) current.trigger.focus();
      return null;
    });
  }, []);

  const copySymbol = useCallback((symbol: string) => {
    void navigator.clipboard.writeText(symbol).then(() => {
      setNotice(`Copied ${symbol}`);
      setTimeout(() => setNotice(""), 2000);
    });
  }, []);

  const activeFilterChips = useMemo(() => {
    const chips: { label: string; clear: () => void }[] = [];
    for (const ex of filters.exchanges) {
      chips.push({
        label: `Exchange: ${exchangeLabel(ex)}`,
        clear: () =>
          setFilters((f) => ({
            ...f,
            exchanges: f.exchanges.filter((v) => v !== ex),
          })),
      });
    }
    for (const mkt of filters.markets) {
      chips.push({
        label: `Market: ${marketLabel(mkt)}`,
        clear: () =>
          setFilters((f) => ({
            ...f,
            markets: f.markets.filter((v) => v !== mkt),
          })),
      });
    }
    if (filters.instrument_type)
      chips.push({
        label: `Type: ${marketLabel(filters.instrument_type)}`,
        clear: () => setFilters((f) => ({ ...f, instrument_type: "" })),
      });
    if (filters.base_asset)
      chips.push({
        label: `Base: ${filters.base_asset}`,
        clear: () => setFilters((f) => ({ ...f, base_asset: "" })),
      });
    if (filters.quote_asset)
      chips.push({
        label: `Quote: ${filters.quote_asset}`,
        clear: () => setFilters((f) => ({ ...f, quote_asset: "" })),
      });
    if (filters.settlement_asset)
      chips.push({
        label: `Settlement: ${filters.settlement_asset}`,
        clear: () => setFilters((f) => ({ ...f, settlement_asset: "" })),
      });
    if (filters.status)
      chips.push({
        label: `Status: ${filters.status}`,
        clear: () => setFilters((f) => ({ ...f, status: "" })),
      });
    if (filters.active_only)
      chips.push({
        label: "Active only",
        clear: () => setFilters((f) => ({ ...f, active_only: false })),
      });
    if (filters.availability)
      chips.push({
        label: `Data: ${filters.availability}`,
        clear: () => setFilters((f) => ({ ...f, availability: "" })),
      });
    if (filters.freshness)
      chips.push({
        label: `Freshness: ${filters.freshness}`,
        clear: () => setFilters((f) => ({ ...f, freshness: "" })),
      });
    if (filters.symbols)
      chips.push({
        label: `Symbols: ${filters.symbols}`,
        clear: () => setFilters((f) => ({ ...f, symbols: "" })),
      });
    if (filters.turnover_denomination)
      chips.push({
        label: `Turnover unit: ${filters.turnover_denomination}`,
        clear: () =>
          setFilters((f) => ({
            ...f,
            turnover_denomination: "",
            min_turnover: "",
            max_turnover: "",
          })),
      });
    if (filters.min_turnover)
      chips.push({
        label: `Min turnover: ${filters.min_turnover}`,
        clear: () => setFilters((f) => ({ ...f, min_turnover: "" })),
      });
    if (filters.max_turnover)
      chips.push({
        label: `Max turnover: ${filters.max_turnover}`,
        clear: () => setFilters((f) => ({ ...f, max_turnover: "" })),
      });
    return chips;
  }, [filters, setFilters]);

  const activeColumns = INSTRUMENT_COLUMNS.filter((c) =>
    visibleCols.includes(c.key),
  );

  function switchSort(field: string) {
    setOffset(0);
    if (sort === field) {
      setOrder(order === "asc" ? "desc" : "asc");
    } else {
      setSort(field);
      setOrder(
        [
          "turnover",
          "last_price",
          "volume",
          "open_interest",
          "funding_rate",
          "observed",
          "fetched",
        ].includes(field)
          ? "desc"
          : "asc",
      );
    }
  }

  function switchTab(next: Tab) {
    setTab(next);
    setMode("browse");
    setOffset(0);
    setMenu(null);
    setSearchDraft("");
    setSearchQuery("");
  }

  return (
    <div className="stack market-browser">
      <header className="between">
        <h1>Markets</h1>
        <div className="row">
          {provider.data && (
            <Indicator status={provider.data} navigate={navigate} />
          )}
          <button
            type="button"
            title="Refresh view from local registry"
            onClick={() => {
              void provider.refetch();
              void results.refetch();
            }}
          >
            <RefreshCw size={14} /> Refresh
          </button>
          <button
            type="button"
            aria-pressed={mode === "sync"}
            onClick={() => setMode(mode === "sync" ? "browse" : "sync")}
          >
            <CloudDownload size={14} /> Sync markets
          </button>
          <button
            type="button"
            aria-pressed={mode === "declare"}
            onClick={() => setMode(mode === "declare" ? "browse" : "declare")}
          >
            <FilePlus2 size={14} /> Add declaration
          </button>
        </div>
      </header>

      <div className="market-tabs" role="tablist" aria-label="Markets sections">
        {(
          [
            ["instruments", "Instruments"],
            ["rankings", "Rankings"],
            ["exchanges", "Exchanges"],
            ["specifications", "Specifications"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            aria-selected={mode === "browse" && tab === id}
            aria-pressed={mode === "browse" && tab === id}
            onClick={() => switchTab(id)}
          >
            {label}
          </button>
        ))}
      </div>
      {new URLSearchParams(location.search).has("data") && (
        <p role="status">
          Choose one or more markets, then “Add to acquisition recipe”. If the
          list is empty, select “Sync markets” first.{" "}
          {new URLSearchParams(location.search).get("data") === "order_book_l2"
            ? "Order book (L2)"
            : "Trades"}{" "}
          is filled in. Nothing downloads until you review and start it.
        </p>
      )}

      {notice && (
        <span className="muted" role="status">
          {notice}
        </span>
      )}
      {provider.error && <p role="alert">{provider.error.message}</p>}

      {mode === "sync" ? (
        <MarketSetup status={provider.data} navigate={navigate} />
      ) : mode === "declare" ? (
        <Declaration />
      ) : tab === "rankings" ? (
        <RankingsView
          navigate={navigate}
          onOpenMenu={(row, trigger) => setMenu({ row, trigger })}
          selected={selected}
          onToggleSelect={handleToggleSelect}
          onClearSelection={() => setSelected(new Map())}
          onDestination={setDestination}
        />
      ) : tab === "instruments" ? (
        <>
          <div className="between market-toolbar">
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                setOffset(0);
                setSearchQuery(searchDraft.trim());
              }}
            >
              <input
                aria-label="Search inventory"
                placeholder="Symbol or exchange…"
                value={searchDraft}
                maxLength={128}
                onChange={(e) => setSearchDraft(e.target.value)}
              />
              <button type="submit">
                <Search size={14} /> Search
              </button>
            </form>
            <div className="row">
              <button
                type="button"
                aria-expanded={showFilters}
                onClick={() => setShowFilters((v) => !v)}
              >
                <Filter size={14} /> Filters
                {activeFilterChips.length > 0 && (
                  <span className="count-badge">
                    {activeFilterChips.length}
                  </span>
                )}
              </button>
              <div className="columns-popover-wrap">
                <button
                  type="button"
                  aria-expanded={showCols}
                  onClick={() => setShowCols((v) => !v)}
                >
                  <Columns3 size={14} /> Columns
                </button>
                {showCols && (
                  <div className="columns-popover panel pad stack">
                    <div className="between">
                      <strong>Visible columns</strong>
                      <button
                        type="button"
                        onClick={() => setVisibleCols(DEFAULT_COLS)}
                      >
                        Reset
                      </button>
                    </div>
                    <div className="columns-list">
                      {INSTRUMENT_COLUMNS.map((col) => (
                        <label key={col.key} className="inventory-check">
                          <input
                            type="checkbox"
                            disabled={col.key === "symbol"}
                            checked={visibleCols.includes(col.key)}
                            onChange={() =>
                              setVisibleCols((curr) =>
                                toggleList(curr, col.key),
                              )
                            }
                          />
                          {col.label}
                        </label>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              <Pager
                offset={offset}
                more={!!results.data?.more}
                go={(next) => {
                  setOffset(next);
                  setMenu(null);
                }}
              />
            </div>
          </div>

          {showFilters && (
            <section className="panel pad stack market-filter-panel">
              <div className="filter-grid">
                <fieldset className="policy-checks">
                  <legend>Exchanges</legend>
                  <div className="row">
                    {EXCHANGES.map((ex) => (
                      <label key={ex} className="inventory-check">
                        <input
                          type="checkbox"
                          checked={filters.exchanges.includes(ex)}
                          onChange={() => {
                            setOffset(0);
                            setFilters((f) => ({
                              ...f,
                              exchanges: toggleList(f.exchanges, ex),
                            }));
                          }}
                        />
                        {EXCHANGE_LABELS[ex]}
                      </label>
                    ))}
                  </div>
                </fieldset>
                <fieldset className="policy-checks">
                  <legend>Market category</legend>
                  <div className="row">
                    {CATEGORIES.map((mkt) => (
                      <label key={mkt} className="inventory-check">
                        <input
                          type="checkbox"
                          checked={filters.markets.includes(mkt)}
                          onChange={() => {
                            setOffset(0);
                            setFilters((f) => ({
                              ...f,
                              markets: toggleList(f.markets, mkt),
                            }));
                          }}
                        />
                        {marketLabel(mkt)}
                      </label>
                    ))}
                  </div>
                </fieldset>
              </div>
              <div className="filter-inputs">
                <label>
                  Instrument type
                  <select
                    value={filters.instrument_type}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        instrument_type: e.target.value,
                      }));
                    }}
                  >
                    <option value="">Any</option>
                    {INSTRUMENT_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {marketLabel(t)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Base asset
                  <input
                    placeholder="BTC"
                    value={filters.base_asset}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({ ...f, base_asset: e.target.value }));
                    }}
                  />
                </label>
                <label>
                  Quote asset
                  <input
                    placeholder="USDT"
                    value={filters.quote_asset}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        quote_asset: e.target.value,
                      }));
                    }}
                  />
                </label>
                <label>
                  Settlement asset
                  <input
                    placeholder="USDT"
                    value={filters.settlement_asset}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        settlement_asset: e.target.value,
                      }));
                    }}
                  />
                </label>
                <label>
                  Multiple symbols
                  <input
                    placeholder="BTCUSDT, ETHUSDT"
                    value={filters.symbols}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({ ...f, symbols: e.target.value }));
                    }}
                  />
                </label>
                <label>
                  Data availability
                  <select
                    value={filters.availability}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        availability: e.target.value,
                      }));
                    }}
                  >
                    <option value="">Any</option>
                    <option value="available">With observations</option>
                    <option value="missing">Missing observations</option>
                  </select>
                </label>
                <label>
                  Observation freshness
                  <select
                    value={filters.freshness}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({ ...f, freshness: e.target.value }));
                    }}
                  >
                    <option value="">Any</option>
                    <option value="fresh">Fresh (&lt; 1 hour)</option>
                    <option value="stale">Stale (&gt;= 1 hour)</option>
                    <option value="missing">Missing</option>
                  </select>
                </label>
                <label>
                  Turnover unit
                  <input
                    placeholder="USDT (required for range)"
                    value={filters.turnover_denomination}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        turnover_denomination: e.target.value.toUpperCase(),
                      }));
                    }}
                  />
                </label>
                <label>
                  Min turnover
                  <input
                    type="number"
                    min="0"
                    disabled={!filters.turnover_denomination}
                    placeholder="e.g. 1000000"
                    value={filters.min_turnover}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        min_turnover: e.target.value,
                      }));
                    }}
                  />
                </label>
                <label>
                  Max turnover
                  <input
                    type="number"
                    min="0"
                    disabled={!filters.turnover_denomination}
                    placeholder="Optional"
                    value={filters.max_turnover}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        max_turnover: e.target.value,
                      }));
                    }}
                  />
                </label>
              </div>
              <div className="between">
                <label className="inventory-check">
                  <input
                    type="checkbox"
                    checked={filters.active_only}
                    onChange={(e) => {
                      setOffset(0);
                      setFilters((f) => ({
                        ...f,
                        active_only: e.target.checked,
                      }));
                    }}
                  />
                  Active instruments only
                </label>
                <button
                  type="button"
                  onClick={() => {
                    setOffset(0);
                    setFilters(EMPTY_FILTERS);
                    setSearchDraft("");
                    setSearchQuery("");
                  }}
                >
                  Clear filters
                </button>
              </div>
            </section>
          )}

          {activeFilterChips.length > 0 && (
            <div
              className="filter-chips"
              role="list"
              aria-label="Active filters"
            >
              {activeFilterChips.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  className="filter-chip"
                  onClick={() => {
                    setOffset(0);
                    chip.clear();
                  }}
                >
                  {chip.label} <X size={12} />
                </button>
              ))}
              <button
                type="button"
                className="filter-chip-clear"
                onClick={() => {
                  setOffset(0);
                  setFilters(EMPTY_FILTERS);
                }}
              >
                Clear filters
              </button>
            </div>
          )}

          {results.isLoading && <p role="status">Reading registry…</p>}
          {results.error && <p role="alert">{results.error.message}</p>}
          {results.data &&
            (!results.data.rows.length ? (
              !offset && !searchQuery && !activeFilterChips.length ? (
                <div className="panel pad stack">
                  <h2>Build your local market catalogue</h2>
                  <p className="muted">
                    Start with Bybit linear contracts or choose another exchange
                    and market. Existing datasets remain available offline.
                  </p>
                  <div className="row">
                    <button className="primary" onClick={() => setMode("sync")}>
                      <CloudDownload size={14} /> Load missing metadata
                    </button>
                    <button onClick={() => setMode("declare")}>
                      Declare your own instruments
                    </button>
                  </div>
                </div>
              ) : (
                <div className="panel pad">
                  <h2>No matching instruments</h2>
                  <p className="muted">
                    Adjust your filters or sync additional markets.
                  </p>
                </div>
              )
            ) : (
              <>
                {selected.size > 0 && (
                  <div className="selection-bar" role="status">
                    <strong>{selected.size} selected</strong>
                    <button
                      onClick={() =>
                        setDestination({
                          rows: [...selected.values()],
                          family: "acquisition",
                        })
                      }
                    >
                      Add to acquisition recipe
                    </button>
                    <button
                      onClick={() =>
                        setDestination({
                          rows: [...selected.values()],
                          family: "pipeline",
                        })
                      }
                    >
                      Add to pipeline
                    </button>
                    <button onClick={() => void selectAllMatching()}>
                      Select all matching
                    </button>
                    <button onClick={() => setSelected(new Map())}>
                      Clear selection
                    </button>
                  </div>
                )}
                <div className="panel table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th className="check-col">
                          <input
                            type="checkbox"
                            aria-label="Select visible page"
                            checked={
                              results.data.rows.length > 0 &&
                              results.data.rows.every((r) =>
                                selected.has(identityKey(r)),
                              )
                            }
                            onChange={(e) => {
                              setSelected((current) => {
                                const next = new Map(current);
                                for (const r of results.data.rows) {
                                  if (!actionable(r)) continue;
                                  if (e.target.checked)
                                    next.set(identityKey(r), r);
                                  else next.delete(identityKey(r));
                                }
                                return next;
                              });
                            }}
                          />
                        </th>
                        {activeColumns.map((col) => (
                          <th
                            key={col.key}
                            className={col.numeric ? "num" : undefined}
                          >
                            {col.sort ? (
                              <button
                                type="button"
                                className="th-sort"
                                onClick={() => switchSort(col.sort!)}
                              >
                                {col.label}
                                {sort === col.sort &&
                                  (order === "asc" ? (
                                    <ArrowUp size={12} />
                                  ) : (
                                    <ArrowDown size={12} />
                                  ))}
                              </button>
                            ) : (
                              col.label
                            )}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {results.data.rows.map((r, i) => (
                        <tr key={r.reference || identityKey(r)}>
                          <td className="check-col">
                            <input
                              type="checkbox"
                              aria-label={"Select " + r.symbol}
                              disabled={!actionable(r)}
                              checked={selected.has(identityKey(r))}
                              onClick={(e) =>
                                handleToggleSelect(
                                  r,
                                  i,
                                  e.shiftKey,
                                  results.data.rows,
                                )
                              }
                              onChange={() => {}}
                            />
                          </td>
                          {activeColumns.map((col) => (
                            <td
                              key={col.key}
                              className={col.numeric ? "num" : undefined}
                            >
                              {col.key === "symbol" && actionable(r) ? (
                                <span className="sym-cell">
                                  <button
                                    className="sym-btn"
                                    aria-haspopup="menu"
                                    aria-expanded={menu?.row === r}
                                    title={r.reference}
                                    onClick={(e) =>
                                      menu?.row === r
                                        ? setMenu(null)
                                        : setMenu({
                                            row: r,
                                            trigger: e.currentTarget,
                                          })
                                    }
                                  >
                                    {r.symbol}
                                  </button>
                                  <button
                                    type="button"
                                    className="icon copy-inline"
                                    aria-label={`Copy ${r.symbol}`}
                                    title={`Copy ${r.symbol}`}
                                    onClick={() => copySymbol(r.symbol)}
                                  >
                                    <Copy size={12} />
                                  </button>
                                </span>
                              ) : (
                                renderInstrumentCell(r, col.key)
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ))}
        </>
      ) : (
        <>
          <div className="between">
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                setOffset(0);
                setSearchQuery(searchDraft.trim());
              }}
            >
              <input
                aria-label="Search inventory"
                placeholder={
                  tab === "exchanges"
                    ? "Search exchanges…"
                    : "Search specifications…"
                }
                value={searchDraft}
                onChange={(e) => setSearchDraft(e.target.value)}
              />
              <button type="submit">
                <Search size={14} /> Search
              </button>
            </form>
            <Pager offset={offset} more={!!results.data?.more} go={setOffset} />
          </div>
          {results.isLoading && <p role="status">Reading registry…</p>}
          {results.error && <p role="alert">{results.error.message}</p>}
          {results.data &&
            (!results.data.rows.length ? (
              <div className="panel pad">
                <p className="muted">No matching records.</p>
              </div>
            ) : (
              <div className="panel table-wrap">
                <table>
                  <thead>
                    <tr>
                      {(tab === "exchanges"
                        ? ["code", "name", "id"]
                        : [
                            "symbol",
                            "exchange",
                            "market_category",
                            "tick_size",
                            "qty_step",
                            "fetched_at",
                          ]
                      ).map((key) => (
                        <th key={key}>{title(key)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {results.data.rows.map((r, i) => (
                      <tr key={i}>
                        {(tab === "exchanges"
                          ? ["code", "name", "id"]
                          : [
                              "symbol",
                              "exchange",
                              "market_category",
                              "tick_size",
                              "qty_step",
                              "fetched_at",
                            ]
                        ).map((key) => (
                          <td key={key}>
                            {key === "exchange"
                              ? exchangeLabel(r[key])
                              : key === "market_category"
                                ? marketLabel(r[key])
                                : key === "fetched_at"
                                  ? formatUtcTimestamp(r[key])
                                  : (r[key] ?? "—")}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
        </>
      )}

      {menu && (
        <InstrumentMenu
          menu={menu}
          onDestination={setDestination}
          onCopy={copySymbol}
          close={closeMenu}
        />
      )}
      {destination && (
        <DestinationDialog
          destination={destination}
          navigate={navigate}
          close={() => setDestination(null)}
        />
      )}
    </div>
  );
}

export default function Inventory({ navigate }: Workspace) {
  return <Browser initialTab="instruments" navigate={navigate} />;
}
