/** Databento, with the person's own key. It costs money, so nothing is bought
    without a price on the button, and opening this page asks Databento nothing. */
import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { connectPath } from "./connect";
import type { components } from "./schema";

type Schema = components["schemas"];
type State = Schema["DatabentoState"];
type Order = Schema["DatabentoOrder"];
type Quote = Schema["DatabentoQuote"];

const KINDS: [string, string][] = [
  ["bars-1d", "Daily bars"],
  ["bars-1h", "Hourly bars"],
  ["bars-1m", "Minute bars"],
  ["bars-1s", "Second bars"],
  ["trades", "Every trade"],
  ["quotes", "Best price"],
  ["levels", "10 price levels"],
  ["orders", "Every order"],
  ["option-trades", "Option trades"],
];
// What Get data calls a kind, and the first choice here for it.
const FROM_GET_DATA: Record<string, string> = {
  bars: "bars-1d",
  "order-book": "levels",
};
const FUTURES = ["GLBX.", "IFEU.", "IFUS.", "NDEX.", "IFLL.", "XEUR.", "XCBF."];
const STATES: Record<Order["state"], string> = {
  sending: "Sending",
  unclear: "Unclear",
  ordered: "Waiting for Databento",
  downloading: "Downloading",
  done: "Done",
  failed: "Not done",
};

const dollars = (value: number) =>
  "$" +
  value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const size = (bytes: number) =>
  bytes >= 1e9
    ? `${(bytes / 1e9).toFixed(1)} GB`
    : `${Math.max(bytes / 1e6, 0.1).toFixed(1)} MB`;
const yesterday = () =>
  new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);

export default function Databento({ navigate, projects, project }: Workspace) {
  const params = new URLSearchParams(location.search);
  const asked = params.get("data") ?? "";
  const [data, setData] = useState(
    () =>
      KINDS.find(([id]) => id === (FROM_GET_DATA[asked] ?? asked))?.[0] ??
      "bars-1d",
  );
  const [dataset, setDataset] = useState("");
  const [name, setName] = useState("");
  const [form, setForm] = useState<"one" | "front" | "all">("front");
  const [first, setFirst] = useState(params.get("from") ?? yesterday());
  const [last, setLast] = useState(params.get("to") ?? first);
  const [picked, setPicked] = useState("");
  const client = useQueryClient();
  const state = useQuery({
    queryKey: ["databento"],
    queryFn: ({ signal }) => api<State>("/databento", signal),
    refetchInterval: (query) =>
      query.state.data?.orders.some((o) => o.running) ? 2000 : false,
  });
  const markets = useMutation({
    mutationFn: () => post<Schema["DatabentoMarkets"]>("/databento/markets"),
  });
  const span = useMutation({
    mutationFn: (code: string) =>
      post<Schema["DatabentoDates"]>("/databento/market", { dataset: code }),
  });
  const futures = FUTURES.some((prefix) => dataset.startsWith(prefix));
  const quote = useMutation({
    mutationFn: () =>
      post<Quote>("/databento/quote", {
        dataset,
        data,
        name: name.trim(),
        form: futures ? form : "one",
        first,
        last,
      }),
  });
  const refresh = () => client.invalidateQueries({ queryKey: ["databento"] });
  const buy = useMutation({
    mutationFn: (seen: Quote) =>
      post<Order>("/databento/buy", { quote: seen.id, price: seen.price }),
    // The price is gone once used, so that a later click buys nothing.
    onSettled: () => {
      quote.reset();
      void refresh();
    },
  });
  // The second click of a double click comes before the button can be disabled.
  const sent = useRef("");
  const buyOnce = (seen: Quote) => {
    if (sent.current === seen.id) return;
    sent.current = seen.id;
    buy.mutate(seen);
  };
  const act = useMutation({
    mutationFn: (path: string) => post<State>(path),
    onSuccess: (value) => client.setQueryData(["databento"], value),
  });
  const limit = useMutation({
    mutationFn: (value: number | null) =>
      post<State>("/databento/limit", { limit: value }),
    onSuccess: (value) => client.setQueryData(["databento"], value),
  });
  const book = useMutation({
    mutationFn: (order: string) =>
      post<Schema["DatabentoBook"]>("/databento/notebook", {
        order,
        project: picked || project || projects[0]?.id,
        editor: "marimo",
      }),
  });
  // A changed choice has no price yet.
  const change =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      set(value);
      quote.reset();
      buy.reset();
    };

  const connected = !!state.data?.connected;
  const orders = state.data?.orders ?? [];
  const seen = quote.data;
  const above = !!seen && seen.limit != null && seen.price > seen.limit;
  const full = !!seen && seen.bytes >= seen.free;
  const error =
    state.error ??
    markets.error ??
    span.error ??
    quote.error ??
    buy.error ??
    act.error ??
    limit.error ??
    book.error;

  return (
    <div className="stack ds-page">
      <h1>Databento</h1>
      <p>
        Uses your own Databento account. FinThesis isn’t made or endorsed by
        Databento. The exchanges’ terms and your agreement with Databento apply.
      </p>
      <p>
        <strong>Set a monthly limit at Databento first.</strong> Without one,
        your account has no limit.{" "}
        <a
          href="https://databento.com/portal/billing"
          target="_blank"
          rel="noreferrer"
        >
          Billing at Databento
        </a>{" "}
        ·{" "}
        <a
          href="https://databento.com/pricing"
          target="_blank"
          rel="noreferrer"
        >
          Their prices
        </a>
      </p>
      {state.data && !connected && (
        <section className="panel pad stack">
          <p>Connect your Databento account first.</p>
          <div>
            <button
              className="primary"
              onClick={() => navigate(connectPath("databento"))}
            >
              Connect
            </button>
          </div>
        </section>
      )}
      {connected && (
        <form
          className="panel pad stack"
          aria-label="Choose data"
          onSubmit={(event) => {
            event.preventDefault();
            buy.reset();
            quote.mutate();
          }}
        >
          <label>
            Kind of data
            <select
              value={data}
              onChange={(e) => change(setData)(e.target.value)}
            >
              {KINDS.map(([id, text]) => (
                <option key={id} value={id}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          {!markets.data ? (
            <div>
              <button
                type="button"
                className="primary"
                disabled={markets.isPending}
                onClick={() => markets.mutate()}
              >
                {markets.isPending ? "Asking…" : "See markets"}
              </button>
              <p className="muted">
                Asks Databento what your account can see. Free.
              </p>
            </div>
          ) : (
            <>
              <label>
                Market
                <select
                  value={dataset}
                  onChange={(e) => {
                    change(setDataset)(e.target.value);
                    span.reset();
                    if (e.target.value) span.mutate(e.target.value);
                  }}
                >
                  <option value="">Choose</option>
                  {markets.data.markets.map((m) => (
                    <option key={m.code} value={m.code}>
                      {m.name === m.code ? m.code : `${m.name} · ${m.code}`}
                    </option>
                  ))}
                </select>
              </label>
              {span.data && (
                <p className="muted">
                  This market has data from {span.data.first} to{" "}
                  {span.data.last}.
                </p>
              )}
              <label>
                {data === "option-trades"
                  ? "Stock whose options, such as SPY"
                  : futures
                    ? form === "one"
                      ? "Contract, such as ESH7"
                      : "Product, such as ES"
                    : "Symbol, such as AAPL"}
                <input
                  value={name}
                  onChange={(e) => change(setName)(e.target.value)}
                />
              </label>
              {futures && data !== "option-trades" && (
                <fieldset>
                  <legend>Which contracts</legend>
                  {(
                    [
                      [
                        "front",
                        "The front contract, which changes over time. Its price jumps when it changes.",
                      ],
                      ["one", "One contract"],
                      ["all", "All contracts of the product"],
                    ] as const
                  ).map(([value, text]) => (
                    <label key={value} className="row">
                      <input
                        type="radio"
                        name="form"
                        checked={form === value}
                        onChange={() => change(setForm)(value)}
                      />
                      {text}
                    </label>
                  ))}
                </fieldset>
              )}
              <div className="row">
                <label>
                  First day
                  <input
                    type="date"
                    value={first}
                    onChange={(e) => change(setFirst)(e.target.value)}
                  />
                </label>
                <label>
                  Last day
                  <input
                    type="date"
                    value={last}
                    onChange={(e) => change(setLast)(e.target.value)}
                  />
                </label>
              </div>
              <div>
                <button
                  className="primary"
                  disabled={!dataset || !name.trim() || quote.isPending}
                >
                  {quote.isPending ? "Asking the price…" : "See the price"}
                </button>
              </div>
            </>
          )}
        </form>
      )}
      {error && <p role="alert">{error.message}</p>}
      {seen && (
        <section className="panel pad stack" aria-label="Price">
          {seen.id ? (
            <>
              <h2>About {dollars(seen.price)}</h2>
              <p>
                Databento bills your account, and credits you have are used
                first. This is their estimate.
              </p>
              <p>
                {seen.first} to {seen.last}. About {size(seen.bytes)}, and
                larger when opened. {size(seen.free)} are free on this computer.
              </p>
              {seen.later > 0 && (
                <p>
                  You already have some of the days. This buys the first run of
                  missing days; {seen.later} more would each be a purchase of
                  its own.
                </p>
              )}
            </>
          ) : null}
          {seen.notes.map((note) => (
            <p key={note}>{note}</p>
          ))}
          {seen.problems.length > 0 && (
            <div>
              <p>Days with a known problem:</p>
              <ul>
                {seen.problems.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </div>
          )}
          {above && (
            <p role="alert">
              This is above your limit of {dollars(seen.limit!)} for one
              purchase.
            </p>
          )}
          {full && <p role="alert">There is not enough free disk space.</p>}
          {seen.id && (
            <div>
              <button
                type="button"
                className="primary"
                disabled={above || full || buy.isPending}
                onClick={() => buyOnce(seen)}
              >
                Buy for about {dollars(seen.price)}
              </button>
            </div>
          )}
        </section>
      )}
      {connected && (
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            const text = new FormData(event.currentTarget)
              .get("limit")
              ?.toString()
              .trim();
            limit.mutate(text ? Number(text) : null);
          }}
        >
          <label>
            Most for one purchase here, in dollars (optional)
            <input
              name="limit"
              type="number"
              min="0"
              step="0.01"
              key={state.data?.limit ?? "none"}
              defaultValue={state.data?.limit ?? ""}
            />
          </label>
          <button>Save limit</button>
        </form>
      )}
      {orders.length > 0 && (
        <section className="stack" aria-label="Your orders">
          <h2>Your orders</h2>
          {orders.some((o) => o.state === "done") && projects.length > 0 && (
            <label>
              Project for notebooks
              <select
                value={picked || project || projects[0].id}
                onChange={(e) => setPicked(e.target.value)}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {orders.map((order) => (
            <article key={order.id} className="panel pad stack">
              <strong>
                {order.what} · {order.market}
              </strong>
              <span className="muted">
                {order.first} to {order.last} · about {dollars(order.price)} ·{" "}
                {STATES[order.state]}
              </span>
              {order.message && <p role="status">{order.message}</p>}
              <div className="row">
                {order.running ? (
                  <button
                    onClick={() =>
                      act.mutate(`/databento/orders/${order.id}/stop`)
                    }
                  >
                    Stop
                  </button>
                ) : (
                  order.state !== "failed" && (
                    <button
                      onClick={() =>
                        act.mutate(`/databento/orders/${order.id}/continue`)
                      }
                    >
                      {order.state === "done"
                        ? "Download again, free"
                        : "Continue, free"}
                    </button>
                  )
                )}
                {order.state === "unclear" && !order.running && (
                  <button
                    onClick={() =>
                      act.mutate(`/databento/orders/${order.id}/dismiss`)
                    }
                  >
                    I checked: Databento has no such order
                  </button>
                )}
                {order.state === "done" && projects.length > 0 && (
                  <button onClick={() => book.mutate(order.id)}>
                    Use in a notebook
                  </button>
                )}
                {order.state !== "failed" && (
                  <a
                    href="https://databento.com/portal"
                    target="_blank"
                    rel="noreferrer"
                  >
                    See it at Databento
                  </a>
                )}
              </div>
              {book.data && book.variables === order.id && (
                <p role="status">
                  Notebook {book.data.file} is in the project. It needs the
                  databento package, which Studio offers to add when you open
                  it.
                </p>
              )}
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
