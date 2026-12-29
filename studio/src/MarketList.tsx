/** The stocks, ETFs, indices or forex tab. Filtering and paging are the server's. */
import { useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post } from "./api";
import type { components } from "./schema";
import DetailPanel from "./DetailPanel";
import MarketDetailsPanel from "./MarketDetails";
import {
  NameCell,
  NothingOrGone,
  OwnPanel,
  PickedBar,
  Views,
  keyOf,
  type One,
  type Own,
} from "./InstrumentOwn";
import MarketTabs, { Elsewhere } from "./MarketTabs";
import MultiChoice from "./MultiChoice";
import Typed from "./Typed";
import {
  date,
  older,
  ownPart,
  type Catalogue,
  type MarketList as List,
  type Row,
} from "./instruments";
import "./Instruments.css";

type Props = { market: string; own: Own };

const NAMES: Record<string, string> = {
  stocks: "Stocks",
  etfs: "ETFs",
  indices: "Indices",
  forex: "Forex",
};
const HINTS: Record<string, string> = {
  stocks: "Apple, ASML, 7203.T…",
  etfs: "S&P 500, SPY…",
  indices: "Nasdaq, ^GSPC…",
  forex: "EUR/USD…",
};
const FIRST: Record<string, string[]> = {
  stocks: ["country", "listed_in_country", "sector", "currency"],
  etfs: ["category", "listed_in_country", "family", "currency"],
  indices: ["category", "currency"],
  forex: ["base", "quote"],
};
const CHOSEN = ["country", "listed_in_country", "sector", "category"].concat([
  "family",
  "currency",
  "base",
  "quote",
]);

function remembered(market: string): string[] {
  try {
    const saved: unknown = JSON.parse(
      localStorage.getItem("instrument-columns-" + market) ?? "null",
    );
    if (Array.isArray(saved)) return saved.filter((x) => typeof x === "string");
  } catch {
    // An unreadable choice is as if nothing was chosen.
  }
  return FIRST[market];
}

export default function MarketList({ market, own }: Props) {
  const { navigate } = own.workspace;
  const client = useQueryClient();
  const params = new URLSearchParams(location.search);
  const [columns, setColumns] = useState(() => remembered(market));
  const [picker, setPicker] = useState<"filter" | "columns" | null>(null);
  const search = params.get("search") ?? "";
  const sort = params.get("sort") ?? "";
  const descending = params.get("desc") === "1";
  const filters = params.getAll("f").map((item) => {
    const [key, op, ...value] = item.split("~");
    return { key, op, value: value.join("~") };
  });
  const selected = params.get("show") ?? "";

  const go = (change: (next: URLSearchParams) => void, replace = false) => {
    const next = new URLSearchParams(location.search);
    next.set("market", market);
    // Any change to what is chosen starts again at the first page.
    next.delete("page");
    change(next);
    const path = "/instruments?" + next;
    if (replace) history.replaceState(null, "", path);
    navigate(path);
  };
  const set = (name: string, value: string, replace = false) =>
    go((next) => {
      if (value) next.set(name, value);
      else next.delete(name);
    }, replace);
  const setAll = (name: string, values: string[]) =>
    go((next) => {
      next.delete(name);
      for (const value of values) next.append(name, value);
    });
  const setFilters = (next: typeof filters, replace = false) =>
    go((query) => {
      query.delete("f");
      for (const { key, op, value } of next)
        query.append("f", [key, op, value].join("~"));
    }, replace);
  const only = ownPart(params.get("view"));
  const show = (symbol: string) => {
    own.close();
    go((next) => {
      next.set("page", params.get("page") ?? "1");
      if (symbol) next.set("show", symbol);
      else next.delete("show");
    });
  };

  const shown = [...new Set([...columns, ...filters.map((f) => f.key)])];
  const query = new URLSearchParams(location.search);
  query.delete("market");
  query.delete("show");
  for (const key of shown) query.append("column", key);
  const list = useQuery({
    queryKey: ["instrument-market", market, query.toString()],
    queryFn: ({ signal }) =>
      api<List>(`/instruments/markets/${market}?${query}`, signal),
    placeholderData: keepPreviousData,
  });
  const get = useMutation({
    mutationFn: () =>
      post<{ ok: boolean; message: string }>("/instruments/markets/get", {
        market,
      }),
    onSuccess: () =>
      client.invalidateQueries({
        predicate: ({ queryKey }) =>
          String(queryKey[0]).startsWith("instrument"),
      }),
  });

  // Read from this computer: whether a Massive key is saved.
  const massive = useQuery({
    queryKey: ["source", "massive"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["SourceState"]>(
        "/get-data/more/massive",
        signal,
      ),
    enabled: market === "stocks" || market === "etfs",
  });

  const data = list.data;
  const failed = get.data && !get.data.ok ? get.data.message : "";
  const words = data?.columns ?? [];
  const label = (key: string) => words.find((c) => c.key === key)?.label ?? key;
  const catalogue: Catalogue = {
    topics: ["Basics"],
    sets: [],
    fields: words.map((column) => ({
      key: column.key,
      label: column.label,
      about: column.about,
      topic: "Basics",
      kind: "text",
      show: "text",
      exchange: "",
      coverage: "",
      originals: [],
      example: column.example,
      units: [],
      ccxt: false,
    })),
  };
  const preview: Row[] = (data?.rows ?? []).slice(0, 3).map((row) => ({
    exchange: market,
    section: "",
    symbol: row.symbol,
    name: row.name,
    coin: null,
    type: market,
    data: row.data,
    shown: row.shown,
  }));
  const oneOf = (row: List["rows"][0]): One => ({
    exchange: market,
    section: "",
    symbol: row.symbol,
    name: row.name,
    where: row.data === "order" ? "Alpaca" : NAMES[market],
    type: market,
    data: row.data,
  });
  const here = new Set(data?.rows.map((row) => keyOf(oneOf(row))));
  const save = (next: string[]) => {
    setColumns(next);
    localStorage.setItem("instrument-columns-" + market, JSON.stringify(next));
  };
  const heading = (key: string, text: string) => {
    const sorted = sort === key;
    return (
      <th
        key={key}
        title={words.find((c) => c.key === key)?.about}
        aria-sort={
          !sorted ? undefined : descending ? "descending" : "ascending"
        }
      >
        <button
          onClick={() =>
            go((next) => {
              next.set("sort", key);
              if (sorted && !descending) next.set("desc", "1");
              else next.delete("desc");
            })
          }
        >
          {text}
          {sorted && (descending ? " ↓" : " ↑")}
        </button>
      </th>
    );
  };

  return (
    <div className="stack in-page">
      <div className="between">
        <h1>Instruments</h1>
        <div className="row">
          {data?.updated && (
            <span className="muted">List from {date(data.updated)}</span>
          )}
          {data?.listed && (
            <button
              className="primary"
              disabled={get.isPending}
              onClick={() => get.mutate()}
            >
              {get.isPending ? "Refreshing…" : "Refresh"}
            </button>
          )}
        </div>
      </div>
      <MarketTabs market={market} search={search} navigate={navigate} />
      {data?.updated && older(data.updated) && (
        <p className="muted in-stale">This list is more than a day old.</p>
      )}
      {(list.error ?? get.error) && (
        <p role="alert">{(list.error ?? get.error)!.message}</p>
      )}
      {failed && <p role="alert">{failed} The older list is kept.</p>}
      {data && !data.listed && (
        <section className="panel pad stack in-first">
          <p>{data.get}</p>
          <button
            className="primary"
            disabled={get.isPending}
            onClick={() => get.mutate()}
          >
            {get.isPending ? "Getting the list…" : "Get the list"}
          </button>
        </section>
      )}
      {data?.listed && (
        <>
          <Views only={only} change={(value) => set("view", value)} />
          <div className="in-filters in-market-filters">
            <label>
              Search
              <Typed
                type="search"
                aria-label="Search a name, symbol or ISIN"
                placeholder={HINTS[market]}
                value={search}
                change={(value) => set("search", value, true)}
              />
            </label>
            {data.facets.map((facet) => (
              <MultiChoice
                key={facet.key}
                label={facet.label}
                values={facet.values}
                chosen={params.getAll(facet.key)}
                change={(values) => setAll(facet.key, values)}
                groups={
                  facet.key === "country" || facet.key === "listed_in_country"
                    ? data.continents
                    : undefined
                }
              />
            ))}
          </div>
          {(market === "stocks" || market === "etfs") && (
            <div>
              <label className="row">
                <input
                  type="checkbox"
                  checked={params.get("delisted") === "1"}
                  onChange={(e) => set("delisted", e.target.checked ? "1" : "")}
                />
                Include delisted {market === "stocks" ? "companies" : "funds"}
              </label>
              <p className="muted in-stale">
                Testing only on {market === "stocks" ? "companies" : "funds"}{" "}
                that still exist can make results look too good.
              </p>
            </div>
          )}
          {data.alpaca && (
            <label className="row">
              <input
                type="checkbox"
                checked={params.get("alpaca") === "1"}
                onChange={(e) => set("alpaca", e.target.checked ? "1" : "")}
              />
              Data with Alpaca
            </label>
          )}
          <div className="row">
            {filters.map((filter, index) => (
              <div
                className="row in-chip"
                role="group"
                aria-label={label(filter.key)}
                key={index + filter.key}
              >
                <span>{label(filter.key)}</span>
                <select
                  aria-label={"Compare " + label(filter.key)}
                  value={filter.op}
                  onChange={(e) =>
                    setFilters(
                      filters.map((f, i) =>
                        i === index ? { ...f, op: e.target.value } : f,
                      ),
                    )
                  }
                >
                  <option value="is">is</option>
                  <option value="contains">contains</option>
                </select>
                <Typed
                  aria-label={"Value of " + label(filter.key)}
                  value={filter.value}
                  change={(value) =>
                    setFilters(
                      filters.map((f, i) =>
                        i === index ? { ...f, value } : f,
                      ),
                      true,
                    )
                  }
                />
                <button
                  className="icon"
                  aria-label={"Remove " + label(filter.key)}
                  onClick={() =>
                    setFilters(filters.filter((_, i) => i !== index))
                  }
                >
                  <X />
                </button>
              </div>
            ))}
            <button onClick={() => setPicker("filter")}>Add a filter</button>
            <button onClick={() => setPicker("columns")}>Choose columns</button>
            {(search ||
              filters.length > 0 ||
              CHOSEN.some((key) => params.has(key)) ||
              params.has("alpaca")) && (
              <button
                onClick={() =>
                  go((next) => {
                    for (const key of [...CHOSEN, "search", "f", "alpaca"])
                      next.delete(key);
                  })
                }
              >
                Clear all
              </button>
            )}
            <span className="muted in-count" role="status">
              {data.total.toLocaleString()}{" "}
              {
                (market === "stocks"
                  ? ["company", "companies"]
                  : ["instrument", "instruments"])[data.total === 1 ? 0 : 1]
              }
            </span>
          </div>
          {picker && (
            <DetailPanel
              label={picker === "filter" ? "Add a filter" : "Choose columns"}
              catalogue={catalogue}
              exchanges={{}}
              show={new URLSearchParams()}
              columns={picker === "columns" ? columns : undefined}
              change={save}
              preview={preview}
              close={() => setPicker(null)}
              pick={({ key }) => {
                setPicker(null);
                setFilters([...filters, { key, op: "contains", value: "" }]);
              }}
            />
          )}
          <div className="in-columns">
            <div className="stack">
              <PickedBar own={own} here={here} />
              {own.error && <p role="alert">{own.error.message}</p>}
              <div className="panel table-wrap">
                <table aria-label={NAMES[market]}>
                  <thead>
                    <tr>
                      {heading("name", "Instrument")}
                      {shown.map((key) => heading(key, label(key)))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((row) => (
                      <tr
                        key={row.symbol}
                        className={selected === row.symbol ? "in-current" : ""}
                        onClick={() => show(row.symbol)}
                      >
                        <NameCell
                          own={own}
                          one={oneOf(row)}
                          current={selected === row.symbol}
                          show={() => show(row.symbol)}
                        >
                          {row.name}
                          <span className="muted mono">{row.symbol}</span>
                          {only && row.status === "delisted" && (
                            <span className="muted">Delisted</span>
                          )}
                          {row.from_alpaca && (
                            <span className="muted">From Alpaca</span>
                          )}
                          {row.massive && massive.data?.connected && (
                            <span className="muted">Massive: can be tried</span>
                          )}
                          {!!row.others && (
                            <span className="muted">
                              +{row.others}{" "}
                              {row.others === 1 ? "listing" : "listings"}
                            </span>
                          )}
                        </NameCell>
                        {shown.map((key) => (
                          <td key={key}>{row.shown?.[key] ?? "—"}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!data.rows.length && (
                  <p className="pad muted">Nothing matches these filters.</p>
                )}
              </div>
              <NothingOrGone
                only={only}
                own={own}
                here={(exchange) => exchange === market}
                empty={!data.total}
              />
              <Elsewhere market={market} search={search} navigate={navigate} />
              {data.pages > 1 && (
                <div className="row">
                  <button
                    disabled={data.page <= 1}
                    onClick={() => set("page", String(data.page - 1))}
                  >
                    Previous
                  </button>
                  <span className="muted">
                    Page {data.page} of {data.pages.toLocaleString()}
                  </span>
                  <button
                    disabled={data.page >= data.pages}
                    onClick={() => set("page", String(data.page + 1))}
                  >
                    Next
                  </button>
                </div>
              )}
            </div>
            <OwnPanel own={own} here={here} />
            {selected && !own.panel && (
              <MarketDetailsPanel
                own={own}
                key={selected}
                market={market}
                symbol={selected}
                show={show}
                navigate={navigate}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
