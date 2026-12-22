import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CircleCheck, RefreshCw, AlertTriangle } from "lucide-react";
import { api, type Workspace } from "./api";
import { useReview, Confirm } from "./InventoryReview";

type Scope = {
  exchange: string;
  market: string;
  state: string;
  collected: number;
  completed_at: string | null;
  error: string | null;
  statistics_at: string | null;
  statistics_state: string;
  statistics_error: string | null;
};
type Status = {
  active: boolean;
  stage: string | null;
  scopes: Scope[];
  progress: {
    metadata: boolean;
    scopes: {
      exchange: string;
      market: string;
      status: string;
      collected: number;
    }[];
  } | null;
};
import { formatRelativeTime, formatUtcTimestamp } from "./format";
const labels: Record<string, string> = {
  bybit: "Bybit",
  binance: "Binance",
  okx: "OKX",
  bitget: "Bitget",
  gateio: "Gate.io",
};
const actions = {
  ensure: [
    "Load missing metadata",
    "Reuse verified listings up to 24 hours old. Request missing, failed or stale markets and enrich local historical metadata.",
  ],
  sync: [
    "Sync metadata",
    "Retrieve current listings and contract specifications, even for cached markets.",
  ],
  refresh: [
    "Refresh observations",
    "Request market statistics for instruments from a completed metadata sync.",
  ],
  init: [
    "Initialize all markets",
    "Collect every supported market, enrich historical identities, refresh observations and publish turnover and volume rankings.",
  ],
};
type Action = keyof typeof actions;
type Props = { status?: Status; navigate: Workspace["navigate"] };

export function useMarketStatus(enabled: boolean) {
  return useQuery({
    queryKey: ["market-status"],
    enabled,
    queryFn: ({ signal }) => api<Status>("/inventory/status", signal),
    staleTime: 0,
    refetchInterval: ({ state }) => (state.data?.active ? 1200 : false),
  });
}

const stamp = (time: string | null) =>
  time ? formatUtcTimestamp(time).replace(" UTC", "") : "—";

export function Indicator({
  status,
  navigate,
}: {
  status: Status;
  navigate: Workspace["navigate"];
}) {
  const [expanded, setExpanded] = useState(false);
  const ready = status.scopes.filter((s) => s.state === "complete");
  const missing = status.scopes.filter((s) => s.state === "missing");
  const failed = status.scopes.filter(
    (s) => s.state === "failed" || s.statistics_state === "failed",
  );
  const stale = status.scopes.filter((s) => s.statistics_state === "stale");
  const partial =
    ready.length > 0 && ready.length < status.scopes.length && !status.active;
  const active =
    status.progress?.scopes.filter((s) => s.status === "running") ?? [];

  const latestSync = status.scopes
    .map((s) => s.statistics_at ?? s.completed_at)
    .filter((v): v is string => !!v)
    .sort()
    .at(-1);

  const hasWarning =
    failed.length > 0 ||
    stale.length > 0 ||
    (missing.length > 0 && ready.length > 0) ||
    partial;

  const summary = status.active
    ? status.stage || "Synchronizing…"
    : latestSync
      ? `Updated ${formatRelativeTime(latestSync)}`
      : "No market data yet";

  return (
    <div className="market-status-wrap">
      <div className="market-status-compact" role="status">
        <button
          type="button"
          className={
            "market-status-chip" +
            (status.active
              ? " is-active"
              : failed.length
                ? " is-error"
                : hasWarning
                  ? " is-warn"
                  : "")
          }
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          title={
            latestSync
              ? `Last updated ${formatUtcTimestamp(latestSync)}. Click for scope details.`
              : "Click for market status details."
          }
        >
          {status.active ? (
            <RefreshCw className="spin" size={14} />
          ) : failed.length || hasWarning ? (
            <AlertTriangle size={14} />
          ) : (
            <CircleCheck size={14} />
          )}
          <span>{summary}</span>
        </button>
        {status.active && (
          <button type="button" onClick={() => navigate("/runs")}>
            Progress
          </button>
        )}
      </div>
      {hasWarning && !status.active && (
        <div className="market-warning-bar" role="alert">
          <AlertTriangle size={15} />
          <span>
            {failed.length > 0
              ? `${failed.length} scope${failed.length === 1 ? "" : "s"} failed synchronization.`
              : stale.length > 0
                ? `${stale.length} scope${stale.length === 1 ? "" : "s"} have stale observations.`
                : `Partial synchronization · ${ready.length} of ${status.scopes.length} scopes loaded.`}
          </span>
          <button type="button" onClick={() => setExpanded(true)}>
            Details
          </button>
        </div>
      )}
      {expanded && (
        <div className="panel pad market-status-details stack">
          <div className="between">
            <strong>Market sync status</strong>
            <button type="button" onClick={() => setExpanded(false)}>
              Close
            </button>
          </div>
          <p className="muted">
            {ready.length} of {status.scopes.length} scopes cached
            {missing.length ? ` · ${missing.length} not loaded` : ""}
            {stale.length ? ` · ${stale.length} stale` : ""}
            {failed.length ? ` · ${failed.length} failed` : ""}.
            {active.length > 0 &&
              " Active: " +
                active
                  .map(
                    (s) =>
                      `${labels[s.exchange] ?? s.exchange} ${s.market} (${s.collected})`,
                  )
                  .join(", ")}
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Exchange</th>
                  <th>Market</th>
                  <th>Metadata</th>
                  <th>Records</th>
                  <th>Observations</th>
                  <th>Last refresh</th>
                </tr>
              </thead>
              <tbody>
                {status.scopes.map((s) => (
                  <tr key={s.exchange + s.market}>
                    <td>{labels[s.exchange] ?? s.exchange}</td>
                    <td>{s.market}</td>
                    <td data-state={s.state}>{s.state}</td>
                    <td>{s.completed_at ? s.collected : "—"}</td>
                    <td data-state={s.statistics_state}>
                      {s.statistics_state}
                    </td>
                    <td>{stamp(s.statistics_at ?? s.completed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

function Choices({
  title,
  options,
  selected,
  set,
}: {
  title: string;
  options: string[];
  selected: string[];
  set: (items: string[]) => void;
}) {
  return (
    <fieldset>
      <legend className="eyebrow">{title}</legend>
      <div className="row">
        {options.map((x) => (
          <button
            type="button"
            key={x}
            aria-pressed={selected.includes(x)}
            onClick={() =>
              set(
                selected.includes(x)
                  ? selected.filter((v) => v !== x)
                  : [...selected, x],
              )
            }
          >
            {labels[x] ?? x}
          </button>
        ))}
        <button type="button" className="icon" onClick={() => set(options)}>
          All {title.toLowerCase()}
        </button>
      </div>
    </fieldset>
  );
}

export function MarketSetup({ status, navigate }: Props) {
  const [exchange, venue] = useState(["bybit"]);
  const [market, category] = useState(["linear"]);
  const [action, change] = useState<Action>("ensure");
  const [instrument, ticker] = useState("");
  const { review, step, close, busy, error } = useReview();
  const [started, record] = useState(false);
  if (step)
    return (
      <Confirm
        step={step}
        back={close}
        done={() => {
          record(true);
        }}
      />
    );
  if (!status) return null;
  const scopes = status.scopes;
  const supported = scopes.filter(
    (s) => exchange.includes(s.exchange) && market.includes(s.market),
  );
  const count = action === "init" ? scopes.length : supported.length;
  const request = {
    action,
    exchange,
    market,
    instrument:
      action === "ensure" ? undefined : instrument.trim() || undefined,
  };
  const confirm = "Confirm provider request";
  function state(value: string) {
    if (value === "complete") return "Cached";
    if (value === "missing") return "Not loaded";
    if (!status?.active && ["queued", "running"].includes(value))
      return "Unfinished";
    return value;
  }
  return (
    <>
      <section className="panel pad stack market-setup">
        <div className="between">
          <h2>Market synchronization</h2>
          <select
            aria-label="Action"
            value={action}
            onChange={(e) => change(e.target.value as Action)}
          >
            {Object.entries(actions).map(([key, [name]]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </div>
        <p className="muted">{actions[action][1]}</p>
        {action !== "init" && (
          <>
            <Choices
              title="Exchanges"
              options={[...new Set(scopes.map((s) => s.exchange))]}
              selected={exchange}
              set={venue}
            />
            <Choices
              title="Markets"
              options={[...new Set(scopes.map((s) => s.market))]}
              selected={market}
              set={category}
            />
            {action !== "ensure" && (
              <label>
                Native symbol
                <input
                  placeholder="All instruments"
                  value={instrument}
                  maxLength={128}
                  onChange={(e) => ticker(e.target.value)}
                />
              </label>
            )}
          </>
        )}
        <div className="row">
          <button
            className="primary"
            disabled={
              busy || status.active || (action !== "init" && !supported.length)
            }
            onClick={() =>
              review(action === "init" ? { action } : request, confirm)
            }
          >
            Review request
          </button>
          <span className="muted">
            {count} supported {count === 1 ? "scope" : "scopes"} · Provider
            access after confirmation
          </span>
        </div>
        {error && <p role="alert">{error.message}</p>}
        {started && (
          <div className="row">
            <span role="status">Request submitted to this workspace.</span>
            <button onClick={() => navigate("/runs")}>Inspect results</button>
          </div>
        )}
      </section>
      <div className="stack">
        <div>
          <h2>Provider status</h2>
          <p className="muted">
            Latest full scopes in this registry. Observations older than one
            hour are marked stale. Times in UTC.
          </p>
        </div>
        <div className="panel table-wrap">
          <table>
            <thead>
              <tr>
                <th>Provider</th>
                <th>Market</th>
                <th>Instruments</th>
                <th>Records</th>
                <th>Last sync</th>
                <th>Observations</th>
                <th>Last refresh</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {[...scopes]
                .sort((a, b) =>
                  action === "init"
                    ? 0
                    : Number(supported.includes(b)) -
                      Number(supported.includes(a)),
                )
                .map((s) => (
                  <tr
                    key={s.exchange + s.market}
                    className={
                      supported.includes(s) && action !== "init" ? "picked" : ""
                    }
                  >
                    <td>{labels[s.exchange]}</td>
                    <td>{s.market}</td>
                    <td data-state={s.state}>{state(s.state)}</td>
                    <td>{s.completed_at ? s.collected : "—"}</td>
                    <td>{stamp(s.completed_at)}</td>
                    <td data-state={s.statistics_state}>
                      {state(s.statistics_state)}
                    </td>
                    <td>{stamp(s.statistics_at)}</td>
                    <td>
                      <button
                        disabled={status.active || busy}
                        aria-label={
                          "Sync " + labels[s.exchange] + " " + s.market
                        }
                        onClick={() =>
                          review(
                            {
                              action: "sync",
                              exchange: s.exchange,
                              market: s.market,
                            },
                            confirm,
                          )
                        }
                      >
                        Sync
                      </button>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        {scopes.flatMap((s) =>
          [
            ["sync", s.error],
            ["refresh", s.statistics_error],
          ].map(
            ([task, message]) =>
              message && (
                <div key={s.exchange + s.market + task} className="row">
                  <span className="danger">
                    {labels[s.exchange]} · {s.market} · {message}
                  </span>
                  <button
                    disabled={status.active || busy}
                    onClick={() =>
                      review(
                        {
                          action: task,
                          exchange: s.exchange,
                          market: s.market,
                        },
                        confirm,
                      )
                    }
                  >
                    Retry {task}
                  </button>
                </div>
              ),
          ),
        )}
      </div>
    </>
  );
}
