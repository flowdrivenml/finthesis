/** Everything that can be traded, searched and filtered on the server. */
import { Fragment, useEffect, useRef, useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { X } from "lucide-react";
import AddExchanges from "./AddExchanges";
import { api, post, type Workspace } from "./api";
import InstrumentDetails from "./InstrumentDetails";
import InstrumentOptions from "./InstrumentOptions";
import InstrumentPicker from "./InstrumentPicker";
import WhatsNew from "./WhatsNew";
import {
  OPERATORS,
  STATUSES,
  TYPES,
  address,
  ago,
  chosen,
  older,
  read,
  say,
  title,
  type Field,
  type Job,
  type List,
  type Row,
  type View,
} from "./instruments";
import "./Instruments.css";

const COLUMNS = "instrument-columns";

function remembered(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(COLUMNS) ?? "[]");
    return Array.isArray(saved)
      ? saved.filter((x) => typeof x === "string")
      : [];
  } catch {
    return [];
  }
}

/** A box that changes the page a moment after typing stops. */
function Typed({
  value,
  change,
  ...props
}: Omit<React.InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> & {
  value: string;
  change: (value: string) => void;
}) {
  const [text, setText] = useState(value);
  const sent = useRef(value);
  const later = useRef(change);
  later.current = change;
  // Back, Forward and Clear all change the box from outside.
  useEffect(() => {
    if (value !== sent.current) setText((sent.current = value));
  }, [value]);
  useEffect(() => {
    if (text === sent.current) return;
    const timer = setTimeout(() => later.current((sent.current = text)), 300);
    return () => clearTimeout(timer);
  }, [text]);
  return (
    <input {...props} value={text} onChange={(e) => setText(e.target.value)} />
  );
}

export default function Instruments({ navigate }: Workspace) {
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
  const select = (selected: View["selected"]) =>
    go({ selected, page: view.page });

  // Filtered details are shown as columns too.
  const shown = [
    ...new Set([...columns, ...view.filters.map((filter) => filter.key)]),
  ];
  const query = chosen(view);
  query.set("sort", view.sort);
  if (view.descending) query.set("descending", "true");
  query.set("page", String(view.page));
  for (const key of shown) query.append("column", key);

  const news = view.tab === "new";
  const list = useQuery({
    queryKey: ["instruments", query.toString()],
    queryFn: ({ signal }) => api<List>("/instruments?" + query, signal),
    placeholderData: keepPreviousData,
  });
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
  const field = (key: string) => fields.data?.find((f) => f.key === key);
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
  const heading = (key: string, text: string) => (
    <th
      key={key}
      aria-sort={
        view.sort !== key
          ? undefined
          : view.descending
            ? "descending"
            : "ascending"
      }
    >
      <button
        onClick={() =>
          go({ sort: key, descending: view.sort === key && !view.descending })
        }
      >
        {text}
        {view.sort === key && (view.descending ? " ↓" : " ↑")}
      </button>
    </th>
  );
  const columnName = (key: string) => {
    const found = field(key);
    if (!found) return key;
    return found.exchange
      ? `${found.label} (${labels[found.exchange] ?? found.exchange})`
      : found.label;
  };

  const rows = (row: Row) => {
    const group = `${row.exchange}~${row.coin}`;
    if (row.options != null) {
      const open = opened.includes(group);
      const within = chosen(view);
      within.set("exchange", row.exchange);
      within.set("coin", row.coin ?? "");
      within.delete("type");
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
            <td>{labels[row.exchange]}</td>
            <td>Option</td>
            <td>—</td>
            {shown.map((key) => (
              <td key={key}>—</td>
            ))}
          </tr>
          {open && (
            <tr className="in-group">
              <td colSpan={4 + shown.length}>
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
        <td>
          <button className="in-name" aria-current={current || undefined}>
            {row.name}
            <span className="muted mono">{row.symbol}</span>
          </button>
        </td>
        <td>{labels[row.exchange]}</td>
        <td>{title(row.type)}</td>
        <td>{row.status ? title(row.status) : "—"}</td>
        {shown.map((key) => (
          <td key={key}>{say(key, row.values?.[key])}</td>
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
                ...(news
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
                const name = columnName(filter.key);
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
                    <Typed
                      aria-label={"Value of " + name}
                      type={kind === "date" ? "date" : "text"}
                      inputMode={kind === "number" ? "decimal" : undefined}
                      value={filter.value}
                      change={(value) => setFilter(index, { value })}
                    />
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
            {picker && (
              <InstrumentPicker
                label={picker === "filter" ? "Add a filter" : "Choose columns"}
                fields={fields.data ?? []}
                exchanges={labels}
                ticked={picker === "columns" ? columns : undefined}
                close={() => setPicker(null)}
                pick={(key) => {
                  if (picker === "columns")
                    return remember(
                      columns.includes(key)
                        ? columns.filter((x) => x !== key)
                        : [...columns, key],
                    );
                  setPicker(null);
                  const kind = field(key)?.kind ?? "text";
                  go({
                    filters: [
                      ...view.filters,
                      { key, op: OPERATORS[kind][0][0], value: "" },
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
                <div className="panel table-wrap">
                  <table aria-label="Instruments">
                    <thead>
                      <tr>
                        {heading("name", "Instrument")}
                        {heading("exchange", "Exchange")}
                        {heading("type", "Type")}
                        {heading("status", "Status")}
                        {shown.map((key) => heading(key, columnName(key)))}
                      </tr>
                    </thead>
                    <tbody>{data.rows.map(rows)}</tbody>
                  </table>
                  {!data.rows.length && (
                    <p className="pad muted">Nothing matches these filters.</p>
                  )}
                </div>
                {data.left_out > 0 && (
                  <p className="muted">
                    {data.left_out.toLocaleString()} more left out, because the
                    exchange does not give this detail.
                  </p>
                )}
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
              {view.selected && (
                <InstrumentDetails
                  key={view.selected.join()}
                  selected={view.selected}
                  fields={fields.data ?? []}
                  show={select}
                />
              )}
            </div>
          </>
        )
      )}
    </div>
  );
}
