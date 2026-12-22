import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  Minus,
  Plus,
  Search,
  X,
} from "lucide-react";
import { api } from "./api";
import type { Row } from "./model";
import { ErrorNotice } from "./OperationControls";
import { humanizeEnum } from "./settingsPresentation";
import "./WorkflowPicker.css";

type Market = {
  exchange: string;
  instrument_type: string;
  market_category: string;
  symbol: string;
};
type Capability = Omit<Market, "symbol"> & { data_type: string; scope: string };
type Request = Omit<Capability, "scope"> & {
  scope: { kind: string; identifier: string };
};
type Item = { key: string; label: string; request?: Request; row?: Row };
type View = "Markets" | "Raw" | "Normalized" | "Merged";
type Props = {
  scope: string;
  view: View;
  onApply: (
    keys: string[],
    requests: Request[],
    mode: "append" | "replace" | "whole" | "derived",
  ) => void;
  canAppend?: boolean;
  single?: boolean;
  derived?: boolean;
  existing?: { identity: string; data_type: string }[];
  onCancel?: () => void;
};
type Page = { rows: (Market | Row)[]; more: boolean };

// Selections are scoped to one tab, registry and draft. A changed row key is
// rejected by the server before it resolves file or publication identities.
const baskets = new Map<string, Item[]>();

function requestItem(source: Capability, symbol: string): Item {
  const { exchange, instrument_type, market_category, data_type, scope } =
    source;
  const request = {
    exchange,
    instrument_type,
    market_category,
    data_type,
    scope: { kind: scope, identifier: symbol },
  };
  return {
    key: JSON.stringify(request),
    label: [exchange, market_category, instrument_type, symbol, data_type].join(
      " · ",
    ),
    request,
  };
}

function Custom({
  capabilities,
  add,
}: {
  capabilities: Capability[];
  add: (item: Item) => void;
}) {
  const [index, choose] = useState(0);
  const [value, setValue] = useState("");
  const source = capabilities[index];
  return (
    <details>
      <summary>Choose an archive scope directly</summary>
      <p className="muted">
        Supported combinations come from the archive adapters. Use Map on a
        saved acquisition recipe to check availability.
      </p>
      <div className="row">
        <label>
          Archive source
          <select
            value={index}
            onChange={(e) => choose(Number(e.target.value))}
          >
            {capabilities.map((entry, i) => (
              <option value={i} key={i}>
                {[
                  entry.exchange,
                  entry.market_category,
                  entry.instrument_type,
                  entry.data_type,
                  entry.scope,
                ].join(" · ")}
              </option>
            ))}
          </select>
        </label>
        <label>
          {source?.scope ?? "Identifier"}
          <input
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder="BTCUSDT"
          />
        </label>
        <button
          disabled={!value.trim() || !source}
          onClick={() => add(requestItem(source, value.trim()))}
        >
          <Plus />
          Add request
        </button>
      </div>
    </details>
  );
}

function PasteSymbols({
  items,
  selected,
  add,
}: {
  items: Item[];
  selected: Item[];
  add: (item: Item) => void;
}) {
  const [text, setText] = useState("");
  const [report, setReport] = useState<string | null>(null);
  const resolve = () => {
    const symbols = [...new Set(text.split(/[\s,]+/).filter(Boolean))];
    const matched: Item[] = [];
    const unknown: string[] = [];
    const ambiguous: string[] = [];
    for (const symbol of symbols) {
      const candidates = items.filter((item) =>
        item.label.toUpperCase().includes(symbol.toUpperCase()),
      );
      const distinct = new Map(candidates.map((c) => [c.key, c]));
      if (distinct.size === 1) matched.push([...distinct.values()][0]);
      else if (distinct.size > 1) ambiguous.push(symbol);
      else unknown.push(symbol);
    }
    matched.forEach(add);
    setReport(
      [
        matched.length ? `${matched.length} matched and added` : null,
        ambiguous.length
          ? `Ambiguous (not added): ${ambiguous.join(", ")}`
          : null,
        unknown.length ? `Unknown on this page: ${unknown.join(", ")}` : null,
      ]
        .filter(Boolean)
        .join(" · ") || "No symbols entered.",
    );
  };
  return (
    <details>
      <summary>Paste symbols</summary>
      <p className="muted">
        Separate symbols with commas, spaces, or new lines. Symbols are resolved
        against the current page; ambiguous symbols are never guessed.
      </p>
      <label>
        Symbols
        <textarea
          aria-label="Paste symbols"
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={3}
        />
      </label>
      <div className="row">
        <button onClick={resolve} disabled={!text.trim()}>
          Resolve symbols
        </button>
        <span className="muted">{selected.length} selected</span>
      </div>
      {report && <p role="status">{report}</p>}
    </details>
  );
}

type MarketRow = {
  exchange: string;
  instrument_type: string;
  market_category: string;
  symbol: string;
  base_asset?: string;
  quote_asset?: string;
  status?: string;
};

function MarketsView({
  capabilities,
  existing,
  onApply,
  onCancel,
}: {
  capabilities: ReturnType<typeof useQuery<Capability[]>>;
  existing: { identity: string; data_type: string }[];
  onApply: (
    keys: string[],
    requests: Request[],
    mode: "append" | "replace" | "whole" | "derived",
  ) => void;
  onCancel?: () => void;
}) {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [exchange, setExchange] = useState("");
  const [market, setMarket] = useState("");
  const [kind, setKind] = useState("");
  const [base, setBase] = useState("");
  const [quote, setQuote] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [dataChoice, setDataChoice] = useState<
    "trades" | "order_book_l2" | "both"
  >("both");
  const [selected, setSelected] = useState<Map<string, MarketRow>>(new Map());
  const anchorRef = useRef<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(search), 300);
    return () => clearTimeout(timer);
  }, [search]);
  useEffect(() => {
    setOffset(0);
  }, [debounced, exchange, market, kind, base, quote, status]);
  const args = new URLSearchParams({
    search: debounced,
    offset: String(offset),
  });
  if (exchange) args.set("exchange", exchange);
  if (market) args.set("market", market);
  if (kind) args.set("instrument_type", kind);
  if (base) args.set("base_asset", base);
  if (quote) args.set("quote_asset", quote);
  if (status) args.set("status", status);
  const results = useQuery({
    queryKey: [
      "composer-markets",
      debounced,
      exchange,
      market,
      kind,
      base,
      quote,
      status,
      offset,
    ],
    queryFn: ({ signal }) =>
      api<{ rows: MarketRow[]; more: boolean }>(
        "/inventory/markets?" + args,
        signal,
      ),
  });
  const rows = results.data?.rows ?? [];
  const identityOf = (row: MarketRow) =>
    [row.exchange, row.market_category, row.instrument_type, row.symbol].join(
      "|",
    );
  const supported = (row: MarketRow) =>
    new Set(
      (capabilities.data ?? [])
        .filter(
          (c) =>
            c.exchange === row.exchange &&
            c.market_category === row.market_category &&
            c.instrument_type === row.instrument_type,
        )
        .map((c) => c.data_type),
    );
  const existingTypes = (row: MarketRow) =>
    new Set(
      existing
        .filter((e) => e.identity === identityOf(row))
        .map((e) => e.data_type),
    );
  const distinct = (key: "exchange" | "market_category" | "instrument_type") =>
    [...new Set((capabilities.data ?? []).map((c) => c[key]))].sort();
  const toggle = (row: MarketRow, shift: boolean) => {
    const id = identityOf(row);
    setSelected((current) => {
      const next = new Map(current);
      if (shift && anchorRef.current) {
        const ids = rows.map(identityOf);
        const from = ids.indexOf(anchorRef.current);
        const to = ids.indexOf(id);
        if (from >= 0 && to >= 0) {
          for (const r of rows.slice(
            Math.min(from, to),
            Math.max(from, to) + 1,
          )) {
            if (next.has(identityOf(r))) next.delete(identityOf(r));
            else next.set(identityOf(r), r);
          }
          return next;
        }
      }
      if (next.has(id)) next.delete(id);
      else next.set(id, row);
      return next;
    });
    anchorRef.current = id;
  };
  const apply = () => {
    const requests: Request[] = [];
    const keys: string[] = [];
    for (const row of selected.values()) {
      const types =
        dataChoice === "both" ? ["trades", "order_book_l2"] : [dataChoice];
      const have = existingTypes(row);
      for (const data_type of types) {
        if (!supported(row).has(data_type) || have.has(data_type)) continue;
        requests.push({
          exchange: row.exchange,
          instrument_type: row.instrument_type,
          market_category: row.market_category,
          data_type,
          scope: { kind: "instrument", identifier: row.symbol },
        });
        keys.push(identityOf(row) + "|" + data_type);
      }
    }
    if (!requests.length) {
      setNotice("All selected requests are already included or unsupported.");
      return;
    }
    onApply(keys, requests, "append");
  };
  const selectPage = () => {
    setSelected((current) => {
      const next = new Map(current);
      const allSelected = rows.every((r) => next.has(identityOf(r)));
      for (const r of rows) {
        if (allSelected) next.delete(identityOf(r));
        else next.set(identityOf(r), r);
      }
      return next;
    });
  };
  return (
    <div className="stack wf-picker">
      <div className="between">
        <h3>Add instruments</h3>
        {onCancel && (
          <button aria-label="Close instrument picker" onClick={onCancel}>
            <X />
          </button>
        )}
      </div>
      <div className="row wf-filters">
        <label className="row">
          <Search />
          Search
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Symbol or exchange"
          />
        </label>
        <label>
          Exchange
          <select
            value={exchange}
            onChange={(e) => setExchange(e.target.value)}
          >
            <option value="">All</option>
            {distinct("exchange").map((v) => (
              <option key={v} value={v}>
                {humanizeEnum(v)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Market
          <select value={market} onChange={(e) => setMarket(e.target.value)}>
            <option value="">All</option>
            {distinct("market_category").map((v) => (
              <option key={v} value={v}>
                {humanizeEnum(v)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Type
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All</option>
            {distinct("instrument_type").map((v) => (
              <option key={v} value={v}>
                {humanizeEnum(v)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Base asset
          <input
            value={base}
            onChange={(e) => setBase(e.target.value)}
            placeholder="BTC"
          />
        </label>
        <label>
          Quote asset
          <input
            value={quote}
            onChange={(e) => setQuote(e.target.value)}
            placeholder="USDT"
          />
        </label>
        <label>
          Status
          <input
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            placeholder="active"
          />
        </label>
        <button
          onClick={() => {
            setSearch("");
            setExchange("");
            setMarket("");
            setKind("");
            setBase("");
            setQuote("");
            setStatus("");
          }}
        >
          Clear filters
        </button>
      </div>
      <div className="row" role="group" aria-label="Data types">
        <span className="muted">Data types:</span>
        {(["trades", "order_book_l2", "both"] as const).map((choice) => (
          <button
            key={choice}
            aria-pressed={dataChoice === choice}
            className={dataChoice === choice ? "primary" : undefined}
            onClick={() => setDataChoice(choice)}
          >
            {choice === "trades"
              ? "Trades"
              : choice === "order_book_l2"
                ? "Depth"
                : "Both"}
          </button>
        ))}
      </div>
      <ErrorNotice error={results.error || capabilities.error} />
      <div className="wf-results">
        <table className="wf-results-table">
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  aria-label="Select current page"
                  checked={
                    rows.length > 0 &&
                    rows.every((r) => selected.has(identityOf(r)))
                  }
                  onChange={selectPage}
                />
              </th>
              <th>Symbol</th>
              <th>Exchange</th>
              <th>Market category</th>
              <th>Instrument type</th>
              <th>Base asset</th>
              <th>Quote asset</th>
              <th>Available data types</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const id = identityOf(row);
              const types = supported(row);
              const have = existingTypes(row);
              const fullyIncluded =
                have.has("trades") && have.has("order_book_l2");
              return (
                <tr
                  key={id}
                  className={selected.has(id) ? "selected" : undefined}
                  onClick={(e) => {
                    if (!fullyIncluded) toggle(row, e.shiftKey);
                  }}
                >
                  <td>
                    <input
                      type="checkbox"
                      aria-label={
                        "Select " + row.symbol + " on " + row.exchange
                      }
                      checked={selected.has(id)}
                      disabled={fullyIncluded}
                      onChange={() => toggle(row, false)}
                      onClick={(e) => e.stopPropagation()}
                    />
                  </td>
                  <td className="wf-symbol">
                    {row.symbol}
                    {fullyIncluded && (
                      <span className="muted"> · Included</span>
                    )}
                    {!fullyIncluded && have.size > 0 && (
                      <span className="muted">
                        {" "}
                        ·{" "}
                        {[...have]
                          .map((t) => (t === "trades" ? "Trades" : "Depth"))
                          .join(" + ")}{" "}
                        included
                      </span>
                    )}
                  </td>
                  <td>{humanizeEnum(row.exchange)}</td>
                  <td>{humanizeEnum(row.market_category)}</td>
                  <td>{humanizeEnum(row.instrument_type)}</td>
                  <td>{row.base_asset ?? "—"}</td>
                  <td>{row.quote_asset ?? "—"}</td>
                  <td>
                    {[
                      types.has("trades") && "Trades",
                      types.has("order_book_l2") && "Depth",
                    ]
                      .filter(Boolean)
                      .join(" + ") || "—"}
                  </td>
                  <td>{row.status ?? "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!results.isFetching && rows.length === 0 && (
          <p className="muted">No instruments match these filters.</p>
        )}
        {results.isFetching && <p role="status">Loading instruments…</p>}
      </div>
      <div className="between wf-picker-footer">
        <div className="row">
          <button
            aria-label="Previous page"
            disabled={!offset}
            onClick={() => setOffset((o) => Math.max(0, o - 25))}
          >
            <ChevronLeft />
          </button>
          <span className="muted">Page {1 + offset / 25}</span>
          <button
            aria-label="Next page"
            disabled={!results.data?.more}
            onClick={() => setOffset((o) => o + 25)}
          >
            <ChevronRight />
          </button>
          <span aria-live="polite">{selected.size} selected</span>
          {selected.size > 0 && (
            <button onClick={() => setSelected(new Map())}>
              Clear selection
            </button>
          )}
        </div>
        <button className="primary" disabled={!selected.size} onClick={apply}>
          Add selected instruments
        </button>
      </div>
      {notice && <p role="alert">{notice}</p>}
    </div>
  );
}

export function Picker({
  scope,
  view,
  onApply,
  canAppend = false,
  single = false,
  derived = false,
  existing = [],
  onCancel,
}: Props) {
  const key = scope + "/" + view;
  const [selected, update] = useState<Item[]>(() => baskets.get(key) ?? []);
  const [search, searchFor] = useState("");
  const [offset, go] = useState(0);
  const markets = view === "Markets";
  const size = markets ? 25 : 20;
  const capabilities = useQuery({
    queryKey: ["composer-capabilities"],
    queryFn: ({ signal }) =>
      api<Capability[]>("/composer/capabilities", signal),
    enabled: markets,
    staleTime: Infinity,
  });
  const args = new URLSearchParams({ search, offset: String(offset) });
  if (!markets) args.set("stage", view);
  const page = useQuery({
    queryKey: ["composer", scope, view, search, offset],
    queryFn: ({ signal }) =>
      api<Page>(
        (markets ? "/inventory/markets?" : "/datasets?") + args,
        signal,
      ),
    enabled: !markets,
  });
  if (markets) {
    return (
      <MarketsView
        capabilities={capabilities}
        existing={existing}
        onApply={onApply}
        onCancel={onCancel}
      />
    );
  }
  const items =
    page.data?.rows.flatMap<Item>((row) => {
      if ("key" in row)
        return [
          {
            key: row.key,
            row,
            label: [
              row.publication && "Publication " + row.publication,
              row.exchange,
              row.market_category,
              row.symbol,
              row.data_type,
              row.file_count && row.file_count + " files",
              row.state,
            ]
              .filter(Boolean)
              .join(" · "),
          },
        ];
      return (capabilities.data ?? [])
        .filter(
          (source) =>
            source.exchange === row.exchange &&
            source.instrument_type === row.instrument_type &&
            source.market_category === row.market_category &&
            source.scope === "instrument",
        )
        .map((source) => requestItem(source, row.symbol));
    }) ?? [];
  function save(list: Item[]) {
    update(list);
    if (list.length) baskets.set(key, list);
    else baskets.delete(key);
  }
  function add(item: Item) {
    if (single) save([item]);
    else if (!selected.some((i) => i.key === item.key))
      save([...selected, item]);
  }
  function remove(item: Item) {
    save(selected.filter((i) => i.key !== item.key));
  }
  function apply(mode: "append" | "replace" | "whole" | "derived") {
    const keys = selected.map((item) => item.key);
    onApply(
      single ? [selected[0].row?.publication ?? "", selected[0].key] : keys,
      selected.flatMap((item) => (item.request ? [item.request] : [])),
      mode,
    );
  }
  return (
    <div className="stack">
      <div className="between">
        <label className="row">
          <Search />
          Search {view.toLowerCase()}
          <input
            type="search"
            maxLength={128}
            value={search}
            onChange={(event) => {
              go(0);
              searchFor(event.target.value);
            }}
          />
        </label>
        <div className="row">
          <button
            aria-label="Previous input page"
            disabled={!offset}
            onClick={() => go(offset - size)}
          >
            <ChevronLeft />
          </button>
          <span className="muted">Page {1 + offset / size}</span>
          <button
            aria-label="Next input page"
            disabled={!page.data?.more}
            onClick={() => go(offset + size)}
          >
            <ChevronRight />
          </button>
        </div>
      </div>
      <ErrorNotice error={page.error || capabilities.error} />
      <div className="wf-items">
        {page.isFetching && <span role="status">Reading inventory…</span>}
        {items.map((item) => (
          <label key={item.key}>
            <input
              type={single ? "radio" : "checkbox"}
              checked={selected.some((i) => i.key === item.key)}
              onChange={(e) => (e.target.checked ? add(item) : remove(item))}
            />
            {item.label}
          </label>
        ))}
        {!page.isFetching && items.length === 0 && (
          <p className="muted">
            {markets
              ? "No supported instrument requests on this page. Synchronize Markets or choose a source directly."
              : "No matching " + view.toLowerCase() + " inputs on this page."}
          </p>
        )}
      </div>
      {markets && capabilities.data && (
        <Custom capabilities={capabilities.data} add={add} />
      )}
      {markets && <PasteSymbols items={items} selected={selected} add={add} />}
      <div className="between">
        <h3 aria-live="polite">{selected.length} selected</h3>
        {selected.length > 0 && (
          <button onClick={() => save([])}>Clear selection</button>
        )}
      </div>
      {selected.length > 0 && (
        <>
          <div className="wf-basket">
            {selected.map((item) => (
              <button
                key={item.key}
                aria-label={"Remove " + item.label}
                onClick={() => remove(item)}
              >
                <X />
                {item.label}
              </button>
            ))}
          </div>
          <div className="row">
            {derived && (
              <button className="primary" onClick={() => apply("derived")}>
                Approve selected publications
              </button>
            )}
            {canAppend && (
              <button className="primary" onClick={() => apply("append")}>
                <Plus />
                Append to draft
              </button>
            )}
            <button onClick={() => apply("replace")}>
              {single
                ? "Use publication"
                : markets
                  ? "Replace requests"
                  : "Replace with exact inputs"}
            </button>
            {view === "Normalized" && (
              <button onClick={() => apply("whole")}>
                Use whole publications
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

export function InputList({
  items,
  remove,
  children,
}: {
  items: string[];
  remove: (index: number) => void;
  children: ReactNode;
}) {
  if (!items.length) return null;
  return (
    <div className="stack">
      <h3>{children}</h3>
      <div className="wf-basket">
        {items.map((item, index) => (
          <button
            disabled={items.length === 1}
            key={index}
            aria-label={"Remove configured " + item}
            onClick={() => remove(index)}
          >
            <Minus />
            {item}
          </button>
        ))}
      </div>
    </div>
  );
}
