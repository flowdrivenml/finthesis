import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { usePersistentState } from "./persistence";
import {
  ChevronLeft,
  ChevronRight,
  CloudDownload,
  FilePlus2,
  Search,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { Indicator, MarketSetup, useMarketStatus } from "./InventoryStatus";
import { Policies, Maintenance } from "./InventoryPolicies";
import { Facts, Confirm, useReview, title } from "./InventoryReview";
import "./Inventory.css";

type Page = components["schemas"]["InventoryPage"];
type Row = Record<string, string>;
const exchanges = ["bybit", "binance", "okx", "bitget", "gateio"];
const categories = ["linear", "spot", "inverse"];
const columns = {
  Markets: [
    "symbol",
    "exchange",
    "market_category",
    "instrument_type",
    "last_price",
    "turnover_24h",
    "turnover_denomination",
    "fetched_at",
  ],
  Rankings: [
    "policy_name",
    "created_at",
    "included_count",
    "universe_count",
    "partial_universe",
  ],
  Entries: [
    "symbol",
    "exchange",
    "base_asset",
    "position",
    "native_turnover",
    "native_unit",
    "conversion_method",
  ],
  Exchanges: ["code", "name", "id"],
  Specifications: [
    "symbol",
    "exchange",
    "market_category",
    "tick_size",
    "qty_step",
    "fetched_at",
  ],
  Instruments: [
    "symbol",
    "exchange",
    "market_category",
    "instrument_type",
    "base_asset",
    "quote_asset",
    "status",
  ],
};
type View = keyof typeof columns;

function Pager({
  offset,
  more,
  go,
}: {
  offset: number;
  more: boolean;
  go: (offset: number) => void;
}) {
  return (
    <div className="row">
      <button
        aria-label="Previous page"
        disabled={!offset}
        onClick={() => go(offset - 25)}
      >
        <ChevronLeft />
      </button>
      <span className="muted">Page {1 + offset / 25}</span>
      <button
        aria-label="Next page"
        disabled={!more}
        onClick={() => go(offset + 25)}
      >
        <ChevronRight />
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
        Paste a catalogue declaration in TOML. Check its fields before reviewing
        the registry changes.{" "}
        <a
          href="https://flowdrivenml.github.io/finthesis/examples/catalogue/"
          target="_blank"
          rel="noreferrer"
        >
          Catalogue examples ↗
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

const common = ["base_asset", "quote_asset", "instrument_type"];
const listed = ["exchange", "status", "settlement_asset", ...common];
const filters: Record<View, string[]> = {
  Markets: ["market", "symbol", "match", "availability", ...listed],
  Instruments: ["market_category", "instrument", ...listed],
  Entries: [...common, "excluded", "conversion"],
  Rankings: ["currency", "universe"],
  Specifications: [],
  Exchanges: [],
};
const sorts: Record<View, string[]> = {
  Markets: [
    "identity",
    "turnover",
    "observed",
    "measured",
    "symbol",
    "exchange",
    "fetched",
  ],
  Instruments: ["identity", "symbol", "exchange", "type", "status", "id"],
  Exchanges: ["code", "name", "id"],
  Entries: ["rank", "symbol", "reference", "observed"],
  Rankings: ["created", "policy", "currency", "ranked", "universe", "id"],
  Specifications: [],
};
const options: Record<string, string[]> = {
  market: categories,
  market_category: [...categories, "equity", "option"],
  availability: ["available", "missing"],
  excluded: ["true", "false"],
  universe: ["partial", "complete"],
  instrument_type: ["spot", "perpetual", "future"],
  order: ["asc", "desc"],
};
function Filters({ view, apply }: { view: View; apply: (value: Row) => void }) {
  if (!sorts[view].length) return null;
  return (
    <details className="panel pad inventory-filter">
      <summary>Filters and ordering</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const values: Row = {};
          for (const [key, value] of new FormData(e.currentTarget))
            if (String(value).trim()) values[key] = String(value).trim();
          apply(values);
        }}
      >
        {[...filters[view], "sort", "order"].map((field) => {
          const choices =
            field === "sort"
              ? sorts[view]
              : field === "instrument_type" && view === "Instruments"
                ? [...options.instrument_type, "equity", "option"]
                : options[field];
          const label =
            field === "conversion"
              ? "Entry rank or reference"
              : field === "match"
                ? "Symbol pattern (* or ?)"
                : field === "excluded"
                  ? "Include exclusions"
                  : title(field);
          return (
            <label key={field}>
              {label}
              {choices ? (
                <select name={field}>
                  <option value="">
                    {field === "order" || field === "sort" ? "Default" : "Any"}
                  </option>
                  {choices.map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </select>
              ) : (
                <input name={field} maxLength={128} />
              )}
            </label>
          );
        })}
        <button className="primary">Apply filters</button>
        <button type="reset" onClick={() => apply({})}>
          Reset filters
        </button>
      </form>
    </details>
  );
}
const actionable = (row: Row) =>
  !!(
    row.symbol &&
    row.exchange &&
    row.instrument_type &&
    row.market_category &&
    exchanges.includes(row.exchange) &&
    categories.includes(row.market_category)
  );

type MenuState = { row: Row; trigger: HTMLElement };

function InstrumentMenu({
  menu,
  onDestination,
  close,
}: {
  menu: MenuState;
  onDestination: (destination: Destination) => void;
  close: (restoreFocus: boolean) => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const [position, setPosition] = useState<{ x: number; y: number } | null>(
    null,
  );
  // Measure the rendered menu and clamp it inside the viewport, flipping
  // above the trigger when there is not enough room below.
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
          {menu.row.exchange} · {menu.row.market_category}
        </span>
      </p>
      <button ref={first} role="menuitem" onClick={() => go("acquisition")}>
        Add to acquisition recipe
      </button>
      <button role="menuitem" onClick={() => go("pipeline")}>
        {" "}
        Add to pipeline
      </button>
    </div>
  );
}

type Destination = { rows: Row[]; family: string };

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
  >("trades");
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
    const toAppend = (row: Row, data_type: string) => ({
      exchange: row.exchange,
      market_category: row.market_category,
      instrument_type: row.instrument_type,
      identifier: row.symbol,
      data_type,
    });
    if (target === "new") {
      const [first, ...rest] = rows;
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
    const appends = rows.flatMap((row) =>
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
              : destination.rows[0].exchange +
                " · " +
                destination.rows[0].market_category +
                " · " +
                destination.rows[0].instrument_type}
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

function Browser({
  catalogue,
  navigate,
}: {
  catalogue: boolean;
  navigate: Workspace["navigate"];
}) {
  const scope = "inventory:" + (catalogue ? "catalogue" : "markets");
  const [view, setView] = usePersistentState<View>(
    scope + ":view",
    catalogue ? "Instruments" : "Markets",
  );
  const [draft, setDraft] = useState("");
  const [query, search] = usePersistentState(scope + ":query", "");
  const [applied, filter] = usePersistentState<Row>(scope + ":applied", {});
  const provider = useMarketStatus(!catalogue);
  const [offset, setOffset] = usePersistentState(scope + ":offset", 0);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [destination, setDestination] = useState<Destination | null>(null);
  const [snapshot, pin] = useState("");
  const [mode, show] = useState<"browse" | "write" | "policies">("browse");
  const [selected, setSelected] = useState<Map<string, Row>>(() => new Map());
  const [lastIndex, setLastIndex] = useState(-1);
  const identityKey = (row: Row) =>
    [row.exchange, row.market_category, row.instrument_type, row.symbol].join(
      "|",
    );
  function toggleSelect(row: Row, index: number, shift: boolean) {
    setSelected((current) => {
      const next = new Map(current);
      if (shift && lastIndex >= 0 && results.data) {
        const [from, to] = [
          Math.min(lastIndex, index),
          Math.max(lastIndex, index),
        ];
        for (let i = from; i <= to; i++) {
          const candidate = results.data.rows[i];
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
  }
  async function selectAllMatching() {
    const params = new URLSearchParams({ search: query });
    for (const [field, value] of Object.entries(applied))
      params.set(field, value);
    if (catalogue)
      params.set("entity", view === "Exchanges" ? "exchange" : "instrument");
    const collected = new Map<string, Row>();
    for (let offset = 0; offset < 500; offset += 50) {
      params.set("offset", String(offset));
      const data = await api<{ rows: Row[]; more: boolean }>(
        "/inventory?" + params,
      );
      for (const row of data.rows)
        if (actionable(row)) collected.set(identityKey(row), row);
      if (!data.more) break;
    }
    setSelected(collected);
  }
  function page(next: number) {
    setOffset(next);
    setMenu(null);
  }
  function openMenu(row: Row, trigger: HTMLElement) {
    setMenu({ row, trigger });
  }
  const closeMenu = useCallback((restoreFocus: boolean) => {
    setMenu((current) => {
      if (restoreFocus && current) current.trigger.focus();
      return null;
    });
  }, []);
  function switchView(next: View, id = "") {
    page(0);
    setView(next);
    filter({});
    setDraft("");
    search("");
    pin(id);
    show("browse");
  }
  const args = new URLSearchParams({ search: query, offset: String(offset) });
  if (catalogue)
    args.set("entity", view === "Exchanges" ? "exchange" : "instrument");
  const specifications = view === "Specifications";
  if (specifications) {
    args.delete("entity");
    args.set("current", "true");
  }
  for (const [field, value] of Object.entries(applied)) args.set(field, value);
  if (snapshot) args.set("snapshot", snapshot);
  const path =
    "/inventory/" +
    (specifications
      ? "evidence"
      : catalogue
        ? "catalogue"
        : view === "Markets"
          ? "markets"
          : "rankings") +
    "?" +
    args;
  const results = useQuery({
    queryKey: ["inventory", path],
    staleTime: 0,
    enabled: mode === "browse",
    refetchInterval: provider.data?.active && view === "Markets" ? 2000 : false,
    queryFn: ({ signal }) => api<Page>(path, signal),
  });
  const tabs: View[] = catalogue
    ? ["Instruments", "Exchanges", "Specifications"]
    : ["Markets", "Rankings"];
  return (
    <div className="stack market-browser">
      <header className="between">
        <h1>{catalogue ? "Catalogue" : "Markets"}</h1>
        <button
          aria-pressed={mode === "write"}
          onClick={() => show(mode === "write" ? "browse" : "write")}
        >
          {catalogue ? <FilePlus2 /> : <CloudDownload />}
          {catalogue ? "Add declaration" : "Update market"}
        </button>
      </header>
      <div className="row">
        {tabs.map((v) => (
          <button
            key={v}
            aria-pressed={
              mode === "browse" &&
              (v === view || (v === "Rankings" && view === "Entries"))
            }
            onClick={() => switchView(v)}
          >
            {v === "Markets" ? "Observations" : v}
          </button>
        ))}
        {!catalogue && (
          <button
            aria-pressed={mode === "policies"}
            onClick={() => show("policies")}
          >
            Policies
          </button>
        )}
      </div>
      {provider.error && <p role="alert">{provider.error.message}</p>}
      {provider.data && (
        <Indicator status={provider.data} navigate={navigate} />
      )}
      {mode === "write" ? (
        catalogue ? (
          <Declaration />
        ) : (
          <MarketSetup status={provider.data} navigate={navigate} />
        )
      ) : mode === "policies" ? (
        <Policies navigate={navigate} />
      ) : (
        <>
          {(view === "Rankings" || view === "Entries") && (
            <Maintenance
              key={snapshot}
              snapshot={snapshot}
              navigate={navigate}
            />
          )}
          <Filters
            key={view}
            view={view}
            apply={(value) => {
              page(0);
              filter(value);
            }}
          />
          {!!Object.keys(applied).length && (
            <p className="muted">
              {Object.entries(applied)
                .map(([field, value]) => title(field) + " · " + value)
                .join(" / ")}
            </p>
          )}
          <div className="between">
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                page(0);
                search(draft.trim());
              }}
            >
              <input
                aria-label="Search inventory"
                placeholder={
                  view === "Rankings"
                    ? "Policy or snapshot ID"
                    : view === "Entries"
                      ? "Symbol · use * or ?"
                      : catalogue
                        ? "Search catalogue"
                        : "Symbol or exchange"
                }
                value={draft}
                maxLength={128}
                onChange={(e) => setDraft(e.target.value)}
              />
              <button>
                <Search /> Search
              </button>
            </form>
            <Pager go={page} offset={offset} more={!!results.data?.more} />
          </div>
          {view === "Markets" && (
            <p className="muted">
              Stored observations · Turnover uses the native unit. A dash means
              no value was recorded.
            </p>
          )}
          {results.isLoading && <p role="status">Reading registry…</p>}
          {results.error && <p role="alert">{results.error.message}</p>}
          {results.data &&
            (!results.data.rows.length ? (
              view === "Markets" &&
              !offset &&
              !query &&
              !Object.keys(applied).length ? (
                <div className="panel pad stack">
                  <h2>Build your local market catalogue</h2>
                  <p>
                    Start with Bybit linear contracts or choose another exchange
                    and market. Existing datasets remain available offline.
                  </p>
                  <div className="row">
                    <button className="primary" onClick={() => show("write")}>
                      <CloudDownload /> Load missing metadata
                    </button>
                    <button onClick={() => navigate("/catalogue")}>
                      Declare your own instruments
                    </button>
                  </div>
                </div>
              ) : (
                <div className="panel pad">
                  <h2>No matches on this page</h2>
                  <p>
                    {view === "Markets"
                      ? "Sync a market to discover instruments or open Catalogue for manual declarations."
                      : view === "Rankings"
                        ? "Open Policies to publish from stored observations or refresh both presets."
                        : "Check your search and registry."}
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
                        {(view === "Markets" || view === "Instruments") && (
                          <th>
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
                                    if (e.target.checked)
                                      next.set(identityKey(r), r);
                                    else next.delete(identityKey(r));
                                  }
                                  return next;
                                });
                              }}
                            />
                          </th>
                        )}
                        {columns[view].map((key) => (
                          <th key={key}>{title(key)}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {results.data.rows.map((r, i) => (
                        <tr key={i}>
                          {(view === "Markets" || view === "Instruments") && (
                            <td>
                              <input
                                type="checkbox"
                                aria-label={"Select " + r.symbol}
                                checked={selected.has(identityKey(r))}
                                onClick={(e) => toggleSelect(r, i, e.shiftKey)}
                                onChange={() => {}}
                              />
                            </td>
                          )}
                          {columns[view].map((key: string, j: number) => (
                            <td key={key}>
                              {j === 0 && view === "Rankings" ? (
                                <button
                                  onClick={() => switchView("Entries", r.id)}
                                >
                                  {r[key]}
                                </button>
                              ) : j === 0 && actionable(r) ? (
                                <button
                                  aria-haspopup="menu"
                                  aria-expanded={menu?.row === r}
                                  onClick={(e) =>
                                    menu?.row === r
                                      ? setMenu(null)
                                      : openMenu(r, e.currentTarget)
                                  }
                                >
                                  {r[key]}
                                </button>
                              ) : (
                                (r[key] ?? "—")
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
          {menu && (
            <InstrumentMenu
              menu={menu}
              onDestination={setDestination}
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
        </>
      )}
    </div>
  );
}
export default function Inventory({ page, navigate }: Workspace) {
  return (
    <Browser key={page} catalogue={page === "catalogue"} navigate={navigate} />
  );
}
