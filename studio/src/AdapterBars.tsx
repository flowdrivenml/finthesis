/** Binance bars: choose, review the size and dates, then confirm. */
import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { size } from "./time";

type Schema = components["schemas"];

const INTERVALS = "1s 1m 3m 5m 15m 30m 1h 2h 4h 6h 8h 12h 1d".split(" ");

// The archive is published after a day ends, so the default stops before it.
const ago = (days: number) =>
  new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);

export default function AdapterBars({ navigate }: Workspace) {
  const client = useQueryClient();
  const [wanted, setWanted] = useState({
    market: "spot",
    symbol: "BTCUSDT",
    interval: "1m",
    start: ago(31),
    end: ago(2),
  });
  const program = useQuery({
    queryKey: ["adapters", "program"],
    queryFn: ({ signal }) =>
      api<Schema["AdapterProgram"]>("/adapters/program", signal),
  });
  const job = useQuery({
    queryKey: ["adapters", "job"],
    queryFn: ({ signal }) => api<Schema["AdapterJob"]>("/adapters/job", signal),
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 1000 : false,
  });
  const plan = useMutation({
    mutationFn: () =>
      post<Schema["AdapterPlan"]>("/adapters/bars/plan", wanted),
  });
  const download = useMutation({
    mutationFn: () =>
      post<Schema["AdapterJob"]>("/adapters/bars/download", {
        ...wanted,
        reviewed_bytes: plan.data!.bytes,
      }),
    onSuccess: (started) => {
      client.setQueryData(["adapters", "job"], started);
      plan.reset();
    },
  });
  const stop = useMutation({
    mutationFn: () => post<Schema["AdapterJob"]>("/adapters/stop"),
  });
  // A review is only of what was on the form when it was made.
  const change = (part: Partial<typeof wanted>) => {
    setWanted({ ...wanted, ...part });
    plan.reset();
    download.reset();
  };
  const running = job.data?.state === "running";
  const review = (event: FormEvent) => {
    event.preventDefault();
    plan.mutate();
  };
  const found = plan.data;
  const error = plan.error ?? download.error ?? program.error ?? job.error;
  return (
    <div className="stack ds-page">
      <div>
        <h1>Binance bars</h1>
        <p className="muted">
          Daily files from data.binance.vision, checked against Binance’s
          checksums. All data belongs to Binance.
        </p>
      </div>
      {program.data && !program.data.ready && (
        <div className="panel pad stack" role="status">
          <p>
            Bars need the <code>finthesis-adapters</code> program. Build it
            once, then open this page again:
          </p>
          <code>{program.data.build}</code>
        </div>
      )}
      <form className="panel pad stack ds-bars" onSubmit={review}>
        <label>
          Market
          <select
            value={wanted.market}
            onChange={(e) => change({ market: e.target.value })}
          >
            <option value="spot">Spot</option>
            <option value="um">USD-M futures</option>
          </select>
        </label>
        <label>
          Symbol
          <input
            required
            pattern="[A-Z0-9][A-Z0-9_]{1,29}"
            value={wanted.symbol}
            onChange={(e) => change({ symbol: e.target.value.toUpperCase() })}
          />
        </label>
        <label>
          Bar size
          <select
            value={wanted.interval}
            onChange={(e) => change({ interval: e.target.value })}
          >
            {INTERVALS.map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
        <label>
          First day (UTC)
          <input
            type="date"
            required
            value={wanted.start}
            max={wanted.end}
            onChange={(e) => change({ start: e.target.value })}
          />
        </label>
        <label>
          Last day (UTC)
          <input
            type="date"
            required
            value={wanted.end}
            min={wanted.start}
            onChange={(e) => change({ end: e.target.value })}
          />
        </label>
        <button
          type="submit"
          disabled={!program.data?.ready || running || plan.isPending}
        >
          {plan.isPending ? "Asking Binance…" : "Review download"}
        </button>
      </form>
      {error && <p role="alert">{error.message}</p>}
      {found && (
        <section className="panel pad stack" aria-label="Review">
          <h2>Review</h2>
          {found.files ? (
            <p>
              <strong>{found.name}</strong>: {found.files} daily{" "}
              {found.files === 1 ? "file" : "files"}, {found.first} to{" "}
              {found.last}, {size(String(found.bytes))} to download. The
              converted copy takes more space.
            </p>
          ) : (
            <p>Binance lists no files for these dates.</p>
          )}
          {found.missing.length > 0 && (
            <p className="muted">
              No file for {found.missing.length}{" "}
              {found.missing.length === 1 ? "day" : "days"}:{" "}
              {found.missing.slice(0, 5).join(", ")}
              {found.missing.length > 5 && "…"}
            </p>
          )}
          {found.files > 0 && (
            <button
              type="button"
              disabled={download.isPending}
              onClick={() => download.mutate()}
            >
              Download {size(String(found.bytes))}
            </button>
          )}
        </section>
      )}
      {job.data && job.data.state !== "idle" && (
        <section className="panel pad stack" aria-label="Download">
          <h2>{job.data.name}</h2>
          {running && (
            <>
              <p role="status">
                {job.data.step}
                {job.data.done > 0 && ` ${job.data.done} of ${job.data.total}`}…
              </p>
              <button type="button" onClick={() => stop.mutate()}>
                Stop
              </button>
            </>
          )}
          {job.data.state === "done" && (
            <>
              <p role="status">Done. The bars are in My data.</p>
              <button
                type="button"
                onClick={() => navigate("/data-sources/mine")}
              >
                Open My data
              </button>
            </>
          )}
          {job.data.state === "stopped" && (
            <p role="status">
              Stopped. Asking again continues where it left off.
            </p>
          )}
          {job.data.state === "failed" && (
            <p role="alert">{job.data.message}</p>
          )}
        </section>
      )}
    </div>
  );
}
