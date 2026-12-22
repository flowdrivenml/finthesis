import { useState, type ReactNode } from "react";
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

export function Picker({
  scope,
  view,
  onApply,
  canAppend = false,
  single = false,
  derived = false,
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
  });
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
