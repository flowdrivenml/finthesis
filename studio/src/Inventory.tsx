import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  CloudDownload,
  FilePlus2,
  Search,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./Inventory.css";

type Review = components["schemas"]["InventoryReview"];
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
const title = (name: string) => name.replaceAll("_", " ");
const identity = (row: Row) =>
  [row.exchange, row.instrument_type, row.market_category, row.symbol].join(
    ".",
  );

function Facts({ data }: { data: Row }) {
  return (
    <dl className="inventory-facts">
      {Object.entries(data).map(([field, value]) => (
        <div key={field}>
          <dt>{title(field)}</dt>
          <dd className="mono">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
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

function Details({
  row,
  navigate,
}: {
  row: Row;
  navigate: Workspace["navigate"];
}) {
  const ref = identity(row);
  const [offset, go] = useState(0);
  const args = new URLSearchParams({ identity: ref, offset: String(offset) });
  const specs = useQuery({
    queryKey: ["specifications", ref, offset],
    enabled: !!row.symbol,
    queryFn: ({ signal }) =>
      api<Page>("/inventory/specifications?" + args, signal),
  });
  const params = new URLSearchParams({
    family: "acquisition",
    exchange: row.exchange,
    market_category: row.market_category,
    instrument_type: row.instrument_type,
    instrument: row.symbol,
  });
  return (
    <article className="panel pad stack">
      <div className="between">
        <h2>{row.symbol ?? row.name ?? row.code}</h2>
        {row.symbol &&
          exchanges.includes(row.exchange) &&
          categories.includes(row.market_category) && (
            <button
              className="primary"
              onClick={() => navigate("/workflows?" + params)}
            >
              Draft acquisition <ArrowRight />
            </button>
          )}
      </div>
      {row.symbol && (
        <>
          <p className="muted">
            Check the historical dates and provider support before planning a
            download. Current specifications alone cannot establish historical
            applicability.
          </p>
          <h3>Specification evidence</h3>
          {specs.error && <p role="alert">{specs.error.message}</p>}
          {specs.data && !specs.data.rows.length && (
            <p className="muted">
              No specification retained for this identity.
            </p>
          )}
          {specs.data?.rows.map((entry, i) => (
            <details key={i}>
              <summary>
                {entry.basis} · {entry.valid_from ?? "No recorded start"} →{" "}
                {entry.valid_to ?? "No recorded end"}
              </summary>
              <Facts data={entry} />
            </details>
          ))}
          {(!!offset || specs.data?.more) && (
            <Pager offset={offset} more={!!specs.data?.more} go={go} />
          )}
        </>
      )}
      <h3>Recorded fields</h3>
      <Facts data={row} />
    </article>
  );
}
function Policies() {
  const [name, choose] = useState("turnover");
  const policy = useQuery({
    queryKey: ["policy", name],
    queryFn: ({ signal }) => api<Row>("/inventory/policy?name=" + name, signal),
  });
  return (
    <section className="panel pad stack">
      <div className="between">
        <h2>Local ranking policy</h2>
        <select
          aria-label="Policy"
          value={name}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="turnover">Turnover</option>
          <option value="volume">Volume by base asset</option>
        </select>
      </div>
      <p className="muted">
        These settings govern a new build. Inspect a published snapshot for the
        retained ranking.
      </p>
      {policy.data && <Facts data={policy.data} />}
      {policy.error && <p role="alert">{policy.error.message}</p>}
    </section>
  );
}
function Prepare({
  catalogue,
  navigate,
}: {
  catalogue: boolean;
  navigate: Workspace["navigate"];
}) {
  const client = useQueryClient();
  const [exchange, venue] = useState("bybit");
  const [market, category] = useState("linear");
  const [action, change] = useState("sync");
  const [entity, kind] = useState("exchange");
  const [declaration, edit] = useState("");
  const plan = useMutation({
    mutationFn: () =>
      post<Review>(
        "/inventory/review",
        catalogue ? { entity, declaration } : { action, exchange, market },
      ),
  });
  const commit = useMutation({
    mutationFn: (token: string) => post<Row>("/inventory/confirm", { token }),
    onSuccess: (result) => {
      void client.invalidateQueries({ queryKey: ["inventory"] });
      void client.invalidateQueries({ queryKey: ["specifications"] });
      if (result.operation) navigate("/runs");
    },
  });
  const review = plan.data;
  return (
    <section className="panel pad stack">
      <h2>{catalogue ? "Register a declaration" : "Update one market"}</h2>
      {commit.data ? (
        <>
          <p role="status">
            Registration checked against the selected registry.
          </p>
          <Facts data={commit.data} />
          <button
            onClick={() => {
              plan.reset();
              commit.reset();
              edit("");
            }}
          >
            Another declaration
          </button>
        </>
      ) : review ? (
        <>
          <p>
            {review.effect} · registry <code>{review.registry}</code>
          </p>
          <Facts data={review.detail} />
          <div className="row">
            <button
              disabled={commit.isPending}
              onClick={() => {
                plan.reset();
                commit.reset();
              }}
            >
              Back to draft
            </button>
            <button
              disabled={commit.isPending || !!commit.error}
              className="primary"
              onClick={() => commit.mutate(review.token)}
            >
              {catalogue ? "Confirm registration" : "Confirm provider request"}
            </button>
          </div>
        </>
      ) : (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            plan.mutate();
          }}
        >
          {catalogue ? (
            <>
              <p>
                Paste a catalogue declaration in TOML. Review the identity and
                applicable dates before writing.{" "}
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
                <select value={entity} onChange={(e) => kind(e.target.value)}>
                  <option value="exchange">Exchange</option>
                  <option value="instrument">Instrument</option>
                  <option value="specs">Specification</option>
                </select>
              </label>
              <textarea
                className="mono"
                aria-label="Declaration TOML"
                rows={6}
                required
                maxLength={32768}
                value={declaration}
                onChange={(e) => edit(e.target.value)}
              />
            </>
          ) : (
            <>
              <p className="muted">
                Synchronization requests metadata. Refresh updates current
                observations. Both contact the provider and write to the
                selected registry.
              </p>
              <div className="row">
                <label>
                  Exchange
                  <select
                    value={exchange}
                    onChange={(e) => venue(e.target.value)}
                  >
                    {exchanges.map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Market
                  <select
                    value={market}
                    onChange={(e) => category(e.target.value)}
                  >
                    {categories.map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Action
                  <select
                    value={action}
                    onChange={(e) => change(e.target.value)}
                  >
                    <option value="sync">Sync metadata</option>
                    <option value="refresh">Refresh observations</option>
                  </select>
                </label>
              </div>
            </>
          )}
          <div>
            <button disabled={plan.isPending}>
              Review {catalogue ? "declaration" : "request"}
            </button>
          </div>
        </form>
      )}
      {(commit.error || plan.error) && (
        <p role="alert">{(commit.error ?? plan.error)?.message}</p>
      )}
    </section>
  );
}
function Browser({
  catalogue,
  navigate,
}: {
  catalogue: boolean;
  navigate: Workspace["navigate"];
}) {
  const [view, setView] = useState<View>(catalogue ? "Instruments" : "Markets");
  const [draft, setDraft] = useState("");
  const [query, search] = useState("");
  const [sort, order] = useState("identity");
  const [offset, setOffset] = useState(0);
  const [row, select] = useState<Row>();
  const [snapshot, pin] = useState("");
  const [mode, show] = useState<"browse" | "write" | "policies">("browse");
  function page(next: number) {
    setOffset(next);
    select(undefined);
  }
  function switchView(next: View, id = "") {
    page(0);
    setView(next);
    setDraft("");
    search("");
    pin(id);
    show("browse");
  }
  const args = new URLSearchParams({ search: query, offset: String(offset) });
  if (catalogue)
    args.set("entity", view === "Exchanges" ? "exchange" : "instrument");
  if (view === "Markets") args.set("sort", sort);
  if (snapshot) args.set("snapshot", snapshot);
  const path =
    "/inventory/" +
    (catalogue ? "catalogue" : view === "Markets" ? "markets" : "rankings") +
    "?" +
    args;
  const results = useQuery({
    queryKey: ["inventory", path],
    queryFn: ({ signal }) => api<Page>(path, signal),
  });
  const tabs: View[] = catalogue
    ? ["Instruments", "Exchanges"]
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
      {mode === "write" ? (
        <Prepare catalogue={catalogue} navigate={navigate} />
      ) : mode === "policies" ? (
        <Policies />
      ) : (
        <>
          {snapshot && (
            <p>
              Published ranking · <code>{snapshot}</code>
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
                      ? "Symbol"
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
              {view === "Markets" && (
                <select
                  aria-label="Sort markets"
                  value={sort}
                  onChange={(e) => {
                    page(0);
                    order(e.target.value);
                  }}
                >
                  <option value="identity">Identity</option>
                  <option value="turnover">Native turnover</option>
                  <option value="observed">Observation time</option>
                </select>
              )}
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
              <div className="panel pad">
                <h2>No matches on this page</h2>
                <p>
                  {view === "Markets"
                    ? "Sync a market to discover instruments or open Catalogue for manual declarations."
                    : view === "Rankings"
                      ? "Use ft markets rank update to publish a snapshot after reviewing your local policies."
                      : "Check your search and registry."}
                </p>
              </div>
            ) : (
              <div className="panel table-wrap">
                <table>
                  <thead>
                    <tr>
                      {columns[view].map((key) => (
                        <th key={key}>{title(key)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {results.data.rows.map((r, i) => (
                      <tr key={i} className={row === r ? "picked" : ""}>
                        {columns[view].map((key, j) => (
                          <td key={key}>
                            {j === 0 ? (
                              <button
                                aria-pressed={row === r}
                                onClick={() =>
                                  view === "Rankings"
                                    ? switchView("Entries", r.id)
                                    : select(r)
                                }
                              >
                                {r[key]} <ArrowRight />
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
            ))}
          {row && <Details key={identity(row)} row={row} navigate={navigate} />}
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
