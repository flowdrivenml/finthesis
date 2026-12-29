/** Everything that can be traded, searched and filtered on the server. */
import { Fragment, useEffect, useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { X } from "lucide-react";
import AddExchanges from "./AddExchanges";
import { api, post, type Workspace } from "./api";
import DetailPanel from "./DetailPanel";
import InstrumentDetails from "./InstrumentDetails";
import InstrumentOptions from "./InstrumentOptions";
import MarketList from "./MarketList";
import Predictions from "./Predictions";
import {
  NameCell,
  NothingOrGone,
  OwnPanel,
  PickedBar,
  Views,
  keyOf,
  useOwn,
  type One,
  type Own,
} from "./InstrumentOwn";
import MarketTabs, {
  Elsewhere,
  MARKETS,
  useRememberedMarket,
} from "./MarketTabs";
import Typed from "./Typed";
import WhatsNew from "./WhatsNew";
import {
  OPERATORS,
  STATUSES,
  TYPES,
  address,
  ago,
  base,
  called,
  canonical,
  chosen,
  fromPercent,
  older,
  read,
  title,
  toPercent,
  unitOf,
  type Catalogue,
  type Field,
  type Job,
  type List,
  type Row,
  type View,
} from "./instruments";
import "./Instruments.css";

// The table's columns after the instrument's name. The older list, kept under its
// own name, held only what was added to these three.
const COLUMNS = "instrument-table";
const ADDED = "instrument-columns";
const FIRST = ["exchange", "type", "status"];

function list(name: string): string[] | null {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(name) ?? "null");
    return Array.isArray(saved)
      ? saved.filter((x) => typeof x === "string").map(canonical)
      : null;
  } catch {
    return null;
  }
}
const remembered = () =>
  list(COLUMNS) ?? [...new Set([...FIRST, ...(list(ADDED) ?? [])])];

export default function Instruments(workspace: Workspace) {
  const market = useRememberedMarket();
  // Kept here, so that what is ticked stays through every page, filter and list.
  const own = useOwn(workspace);
  return market === "predictions" ? (
    <Predictions navigate={workspace.navigate} />
  ) : market === "crypto" ? (
    <Crypto own={own} />
  ) : (
    <MarketList key={market} market={market} own={own} />
  );
}

function Crypto({ own }: { own: Own }) {
  const { navigate } = own.workspace;
  const view = read(location.search);
  const client = useQueryClient();
  const [columns, setColumns] = useState(remembered);
  const [picker, setPicker] = useState<"filter" | "columns" | null>(null);
  const [opened, setOpened] = useState<string[]>([]);
  const [adding, setAdding] = useState(false);

  const go = (change: Partial<View>, replace = false) => {
    // Any change to what is chosen starts again at the first page.
    const next = address({ ...read(location.search), page: 1, ...change });
    if (replace) history.replaceState(null, "", next);
    navigate(next);
  };
  const select = (selected: View["selected"]) => {
    own.close();
    go({ selected, page: view.page });
  };

  // Filtered details are shown as columns too.
  const shown = [
    ...new Set([...columns, ...view.filters.map((filter) => base(filter.key))]),
  ];
  const query = chosen(view);
  query.set("sort", view.sort);
  if (view.descending) query.set("descending", "true");
  query.set("page", String(view.page));
  if (view.only) query.set("view", view.only);
  for (const key of shown) query.append("column", key);

  const news = view.tab === "new";
  const list = useQuery({
    queryKey: ["instruments", query.toString()],
    queryFn: ({ signal }) => api<List>("/instruments?" + query, signal),
    placeholderData: keepPreviousData,
  });
  const about = new URLSearchParams();
  for (const part of view.selected ?? []) about.append("show", part);
  // Asked for with the page, so that the panel opens at once.
  const catalogue = useQuery({
    queryKey: ["instrument-catalogue", about.toString()],
    queryFn: ({ signal }) =>
      api<Catalogue>("/instruments/catalogue?" + about, signal),
    placeholderData: keepPreviousData,
  });
  const [tip, setTip] = useState<{ text: string; x: number; y: number }>();
  const fields = useQuery({
    queryKey: ["instrument-fields"],
    queryFn: ({ signal }) => api<Field[]>("/instruments/fields", signal),
  });
  const coins = useQuery({
    queryKey: ["instrument-coins", view.coin],
    queryFn: ({ signal }) =>
      api<string[]>(
        "/instruments/coins?" + new URLSearchParams({ search: view.coin }),
        signal,
      ),
  });
  const job = useQuery({
    queryKey: ["instrument-refresh"],
    queryFn: ({ signal }) => api<Job>("/instruments/refresh", signal),
    refetchInterval: (state) => (state.state.data?.running ? 1000 : false),
  });
  // A refresh this page has seen. After a reload, the saved notice says what failed.
  const [watched, setWatched] = useState(false);
  if (job.data?.running && !watched) setWatched(true);
  const progress = watched ? (job.data?.exchanges ?? []) : [];
  const settled = progress.map((item) => item.state).join();
  useEffect(() => {
    // Each exchange's result is shown as soon as it is saved.
    void client.invalidateQueries({
      predicate: ({ queryKey }) =>
        String(queryKey[0]).startsWith("instrument") &&
        queryKey[0] !== "instrument-refresh",
    });
  }, [settled, client]);
  const start = useMutation({
    mutationFn: (exchanges: string[]) =>
      post<Job>("/instruments/refresh", { exchanges }),
    onSuccess: (value) => {
      setWatched(true);
      client.setQueryData(["instrument-refresh"], value);
    },
  });
  const stop = useMutation({
    mutationFn: () => post<Job>("/instruments/refresh/stop"),
    onSuccess: (value) => client.setQueryData(["instrument-refresh"], value),
  });

  const data = list.data;
  const exchanges = data?.exchanges ?? [];
  const labels = Object.fromEntries(exchanges.map((e) => [e.name, e.label]));
  const saved = exchanges.filter((e) => e.count > 0);
  const running = !!job.data?.running;
  const words = catalogue.data?.fields ?? [];
  const word = (key: string) => words.find((w) => w.key === base(key));
  // An exchange's own field, saved by its name, is compared as it is written.
  const field = (key: string) =>
    key.includes(":") ? fields.data?.find((f) => f.key === key) : word(key);
  const refreshed = view.exchange
    ? saved.filter((e) => e.name === view.exchange)
    : saved;
  // The oldest of the lists on show.
  const updated = refreshed
    .flatMap((e) => (e.updated ? [e.updated] : []))
    .sort()[0];
  const failed = exchanges.filter((e) => e.failed?.length);
  const first = data && !saved.length;

  const remember = (next: string[]) => {
    setColumns(next);
    localStorage.setItem(COLUMNS, JSON.stringify(next));
  };
  const setFilter = (index: number, change: Partial<View["filters"][0]>) =>
    go(
      {
        filters: read(location.search).filters.map((filter, i) =>
          i === index ? { ...filter, ...change } : filter,
        ),
      },
      "value" in change,
    );
  const choice = (
    name: "exchange" | "type" | "quote" | "settle" | "status",
    label: string,
    options: [string, string][],
  ) => (
    <label>
      {label}
      <select
        value={view[name]}
        onChange={(e) => go({ [name]: e.target.value })}
      >
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
  const explain = (event: React.SyntheticEvent<Element>, text: string) => {
    const at = event.currentTarget.getBoundingClientRect();
    setTip({ text, x: Math.min(at.left, innerWidth - 280), y: at.bottom + 4 });
  };
  const columnName = (key: string) =>
    ({ name: "Instrument", exchange: "Exchange", type: "Type" })[key] ??
    (key === "status"
      ? "Status"
      : words.length
        ? called(key, words, labels)
        : // Until the plain names arrive.
          (fields.data?.find((f) => f.key === key)?.label ?? "…"));
  const heading = (key: string) => {
    const sorted = base(view.sort) === key;
    const meaning = word(key)?.about;
    const text = columnName(key);
    return (
      <th
        key={key}
        aria-sort={
          !sorted ? undefined : view.descending ? "descending" : "ascending"
        }
        onMouseEnter={(e) => meaning && explain(e, meaning)}
        onMouseLeave={() => setTip(undefined)}
      >
        <span className="in-head">
          <button
            id={"in-head-" + key}
            onFocus={(e) => meaning && explain(e, meaning)}
            onBlur={() => setTip(undefined)}
            onClick={() =>
              go({ sort: key, descending: sorted && !view.descending })
            }
          >
            {text}
            {sorted && (view.descending ? " ↓" : " ↑")}
          </button>
          {meaning && key !== "name" && (
            <button
              className="in-what"
              aria-label="Explain this column"
              aria-describedby={"in-head-" + key}
              onClick={(e) => (tip ? setTip(undefined) : explain(e, meaning))}
              onBlur={() => setTip(undefined)}
              onKeyDown={(e) => e.key === "Escape" && setTip(undefined)}
            >
              ?
            </button>
          )}
        </span>
      </th>
    );
  };
  const cell = (row: Row, key: string) => {
    if (key === "exchange") return labels[row.exchange];
    if (key === "type") return row.options != null ? "Option" : title(row.type);
    if (row.options != null) return "—";
    if (key === "status") return row.status ? title(row.status) : "—";
    return row.shown?.[key] ?? "—";
  };

  const oneOf = (row: Row): One => ({
    exchange: row.exchange,
    section: row.section ?? "",
    symbol: row.symbol ?? "",
    name: row.type === "spot" ? row.name : `${row.name} ${row.type}`,
    where: labels[row.exchange] ?? row.exchange,
    type: row.type,
    data: row.data,
  });
  const here = new Set(
    data?.rows.flatMap((row) => (row.symbol ? [keyOf(oneOf(row))] : [])),
  );
  const rows = (row: Row) => {
    const group = `${row.exchange}~${row.coin}`;
    if (row.options != null) {
      const open = opened.includes(group);
      const within = chosen(view);
      within.set("exchange", row.exchange);
      within.set("coin", row.coin ?? "");
      within.delete("type");
      if (view.only) within.set("view", view.only);
      return (
        <Fragment key={group}>
          <tr>
            <td>
              <button
                className="in-name"
                aria-expanded={open}
                onClick={() =>
                  setOpened(
                    open
                      ? opened.filter((x) => x !== group)
                      : [...opened, group],
                  )
                }
              >
                {row.name}
                <span className="muted">
                  {row.options.toLocaleString()}{" "}
                  {row.options === 1 ? "option" : "options"}
                </span>
              </button>
            </td>
            {shown.map((key) => (
              <td key={key}>{cell(row, key)}</td>
            ))}
          </tr>
          {open && (
            <tr className="in-group">
              <td colSpan={1 + shown.length}>
                <InstrumentOptions query={within.toString()} show={select} />
              </td>
            </tr>
          )}
        </Fragment>
      );
    }
    const current =
      view.selected?.join() === [row.exchange, row.section, row.symbol].join();
    const open = () => select([row.exchange, row.section!, row.symbol!]);
    return (
      <tr
        key={`${row.exchange}~${row.section}~${row.symbol}`}
        className={current ? "in-current" : ""}
        onClick={open}
      >
        <NameCell own={own} one={oneOf(row)} current={current} show={open}>
          {row.name}
          <span className="muted mono">{row.symbol}</span>
          {row.follows && <span className="muted">Follows {row.follows}</span>}
        </NameCell>
        {shown.map((key) => (
          <td key={key}>{cell(row, key)}</td>
        ))}
      </tr>
    );
  };

  return (
    <div className="stack in-page">
      <div className="between">
        <h1>Instruments</h1>
        <div className="row">
          {updated && (
            <span className="muted">Last updated {ago(updated)}</span>
          )}
          <button aria-expanded={adding} onClick={() => setAdding(!adding)}>
            Add exchanges
          </button>
          {!first && (
            <button
              className="primary"
              disabled={running || start.isPending}
              onClick={() => start.mutate(view.exchange ? [view.exchange] : [])}
            >
              {running ? "Refreshing…" : "Refresh"}
            </button>
          )}
        </div>
      </div>
      <MarketTabs market="crypto" search={view.search} navigate={navigate} />
      {updated && older(updated) && (
        <p className="muted in-stale">This list is more than a day old.</p>
      )}
      {(start.error ?? list.error) && (
        <p role="alert">{(start.error ?? list.error)!.message}</p>
      )}
      {adding && (
        <AddExchanges
          navigate={navigate}
          running={running || start.isPending}
          add={(exchanges) => {
            setAdding(false);
            start.mutate(exchanges);
          }}
          close={() => setAdding(false)}
        />
      )}
      {progress.length > 0 && (
        <section className="panel pad" aria-label="Refresh" aria-live="polite">
          <ul className="in-job">
            {progress.map((item) => (
              <li key={item.exchange} className={"in-" + item.state}>
                <strong>{item.label}</strong>{" "}
                {item.state === "working" ? "Getting the list…" : item.message}
              </li>
            ))}
          </ul>
          {running && <button onClick={() => stop.mutate()}>Stop</button>}
        </section>
      )}
      {!progress.length && failed.length > 0 && (
        <p role="alert">
          The last refresh of {failed.map((e) => e.label).join(", ")} did not
          finish. The older list is still there.{" "}
          {failed.flatMap((e) => e.failed ?? []).join(" ")}
        </p>
      )}
      {first ? (
        <section className="panel pad stack in-first">
          <p>
            Get the list of instruments from each exchange. This is free and
            needs no account.
          </p>
          <button
            className="primary"
            disabled={running || start.isPending}
            onClick={() => start.mutate([])}
          >
            {running ? "Getting the list…" : "Get the list"}
          </button>
        </section>
      ) : (
        data && (
          <>
            <div role="group" aria-label="View" className="row">
              <button aria-pressed={!news} onClick={() => go({ tab: "" })}>
                All instruments
              </button>
              <button aria-pressed={news} onClick={() => go({ tab: "new" })}>
                What’s new
              </button>
              {!news && (
                <Views only={view.only} change={(only) => go({ only })} />
              )}
            </div>
            <Typed
              type="search"
              aria-label="Search a coin or symbol"
              placeholder="Search a coin or symbol"
              value={view.search}
              change={(search) => go({ search }, true)}
            />
            <div className="in-filters">
              {choice("exchange", "Exchange", [
                ["", "All exchanges"],
                ...saved.map((e): [string, string] => [e.name, e.label]),
              ])}
              {choice("type", "Type", [
                ["", "All types"],
                ...TYPES.map((t): [string, string] => [t, title(t)]),
              ])}
              <label>
                Coin
                <Typed
                  list="instrument-coins"
                  placeholder="All coins"
                  value={view.coin}
                  change={(coin) =>
                    go({ coin: coin.trim().toUpperCase() }, true)
                  }
                />
                <datalist id="instrument-coins">
                  {coins.data?.map((coin) => (
                    <option key={coin} value={coin} />
                  ))}
                </datalist>
              </label>
              {choice("quote", "Quoted in", [
                ["", "Any"],
                ...data.quotes.map((q): [string, string] => [q, q]),
              ])}
              {choice("settle", "Settled in", [
                ["", "Any"],
                ...data.settles.map((q): [string, string] => [q, q]),
              ])}
              {choice("status", "Status", [
                ...(news || view.only
                  ? ([["open", "Any"]] as [string, string][])
                  : ([
                      ["open", "Not expired or delisted"],
                      ["any", "Any"],
                    ] as [string, string][])),
                ...STATUSES.map((s): [string, string] => [s, title(s)]),
              ])}
            </div>
            <div className="row">
              {view.filters.map((filter, index) => {
                const found = field(filter.key);
                const kind = found?.kind ?? "text";
                const name = columnName(base(filter.key));
                const meaning = filter.key.includes(":")
                  ? undefined
                  : word(filter.key);
                const percent = meaning?.show === "percent";
                const units = meaning?.units ?? [];
                const asked = data.needs_unit?.some(
                  (n) => n.key === filter.key,
                );
                return (
                  <div
                    className="row in-chip"
                    role="group"
                    aria-label={name}
                    key={index + filter.key}
                  >
                    <span>{name}</span>
                    <select
                      aria-label={"Compare " + name}
                      value={filter.op}
                      onChange={(e) => setFilter(index, { op: e.target.value })}
                    >
                      {OPERATORS[kind].map(([value, text]) => (
                        <option key={value} value={value}>
                          {text}
                        </option>
                      ))}
                    </select>
                    {meaning?.show === "yes/no" ? (
                      <select
                        aria-label={"Value of " + name}
                        value={filter.value}
                        onChange={(e) =>
                          setFilter(index, { value: e.target.value })
                        }
                      >
                        <option value="">Choose</option>
                        <option value="yes">Yes</option>
                        <option value="no">No</option>
                      </select>
                    ) : (
                      <span className="in-value">
                        <Typed
                          aria-label={"Value of " + name}
                          type={kind === "date" ? "date" : "text"}
                          inputMode={kind === "number" ? "decimal" : undefined}
                          value={
                            percent ? toPercent(filter.value) : filter.value
                          }
                          change={(value) =>
                            setFilter(index, {
                              value: percent ? fromPercent(value) : value,
                            })
                          }
                        />
                        {percent && "%"}
                      </span>
                    )}
                    {(asked || unitOf(filter.key)) && (
                      <select
                        aria-label={"Unit of " + name}
                        value={unitOf(filter.key)}
                        onChange={(e) =>
                          setFilter(index, {
                            key: e.target.value
                              ? `${base(filter.key)}@${e.target.value}`
                              : base(filter.key),
                          })
                        }
                      >
                        <option value="">Which unit?</option>
                        {units.map((unit) => (
                          <option key={unit} value={unit}>
                            {unit}
                          </option>
                        ))}
                      </select>
                    )}
                    <button
                      className="icon"
                      aria-label={"Remove " + name}
                      onClick={() =>
                        go({
                          filters: view.filters.filter((_, i) => i !== index),
                        })
                      }
                    >
                      <X />
                    </button>
                  </div>
                );
              })}
              <button
                aria-expanded={picker === "filter"}
                onClick={() => setPicker(picker === "filter" ? null : "filter")}
              >
                Add a filter
              </button>
              <button
                hidden={news}
                aria-expanded={picker === "columns"}
                onClick={() =>
                  setPicker(picker === "columns" ? null : "columns")
                }
              >
                Choose columns
              </button>
              {chosen(view).size > 0 && (
                <button
                  onClick={() =>
                    go({
                      search: "",
                      exchange: "",
                      type: "",
                      coin: "",
                      quote: "",
                      settle: "",
                      status: "open",
                      filters: [],
                    })
                  }
                >
                  Clear all
                </button>
              )}
              <span className="muted in-count" role="status" hidden={news}>
                {data.total.toLocaleString()} instruments
              </span>
            </div>
            {data.needs_unit?.map((need) => (
              <p key={need.key} role="status" className="in-units">
                {need.label} is counted in different units, which are not
                compared.{" "}
                {base(view.sort) === base(need.key) && !unitOf(view.sort) ? (
                  <label>
                    Sort by the amounts in{" "}
                    <select
                      value=""
                      onChange={(e) =>
                        go({ sort: `${need.key}@${e.target.value}` })
                      }
                    >
                      <option value="">Which unit?</option>
                      {need.units.map((unit) => (
                        <option key={unit} value={unit}>
                          {unit}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : (
                  "Choose one to use this filter."
                )}
              </p>
            ))}
            {picker && (
              <DetailPanel
                label={picker === "filter" ? "Add a filter" : "Choose columns"}
                catalogue={catalogue.data}
                failed={catalogue.error?.message}
                exchanges={labels}
                show={about}
                columns={picker === "columns" ? columns : undefined}
                change={remember}
                close={() => setPicker(null)}
                pick={({ key, kind, show }) => {
                  setPicker(null);
                  go({
                    filters: [
                      ...view.filters,
                      {
                        key,
                        op: OPERATORS[kind][0][0],
                        value: show === "yes/no" ? "yes" : "",
                      },
                    ],
                  });
                }}
              />
            )}
            <div className="in-columns">
              <div className="stack" hidden={!news}>
                {news && (
                  <WhatsNew
                    query={chosen(view).toString()}
                    period={view.period}
                    change={(period) => go({ period, page: view.page })}
                    show={select}
                  />
                )}
              </div>
              <div className="stack" hidden={news}>
                <PickedBar own={own} here={here} />
                {own.error && <p role="alert">{own.error.message}</p>}
                <div className="panel table-wrap">
                  <table aria-label="Instruments">
                    <thead>
                      <tr>
                        {heading("name")}
                        {shown.map(heading)}
                      </tr>
                    </thead>
                    <tbody>{data.rows.map(rows)}</tbody>
                  </table>
                  {!data.rows.length && (
                    <p className="pad muted">Nothing matches these filters.</p>
                  )}
                </div>
                <NothingOrGone
                  only={view.only}
                  own={own}
                  here={(exchange) => !MARKETS.includes(exchange)}
                  empty={!data.total}
                />
                {data.left_out > 0 && (
                  <p className="muted">
                    {data.left_out.toLocaleString()} more left out, because the
                    exchange does not give this detail, or counts it in a unit
                    that cannot be compared.
                  </p>
                )}
                <Elsewhere
                  market="crypto"
                  search={view.search}
                  navigate={navigate}
                />
                {data.pages > 1 && (
                  <div className="row">
                    <button
                      disabled={data.page <= 1}
                      onClick={() => go({ page: data.page - 1 })}
                    >
                      Previous
                    </button>
                    <span className="muted">
                      Page {data.page} of {data.pages}
                    </span>
                    <button
                      disabled={data.page >= data.pages}
                      onClick={() => go({ page: data.page + 1 })}
                    >
                      Next
                    </button>
                  </div>
                )}
              </div>
              <OwnPanel own={own} here={here} />
              {view.selected && !own.panel && (
                <InstrumentDetails
                  own={own}
                  key={view.selected.join()}
                  selected={view.selected}
                  fields={fields.data ?? []}
                  show={select}
                  navigate={navigate}
                />
              )}
            </div>
          </>
        )
      )}
      {tip && (
        <div
          role="tooltip"
          className="in-tip"
          style={{ left: tip.x, top: tip.y }}
        >
          {tip.text}
        </div>
      )}
    </div>
  );
}
