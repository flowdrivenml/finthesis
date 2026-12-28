/** Alpaca: the person's own key, and US stock and ETF bars. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./Alpaca.css";

type Schema = components["schemas"];
type State = Schema["AlpacaState"];

/** Bars in a year, roughly, with trading outside regular hours. */
const PER_YEAR = { "1m": 240_000, "1h": 4_000, "1d": 252 };

export default function Alpaca({ navigate }: Workspace) {
  const client = useQueryClient();
  const [keys, setKeys] = useState({ key: "", secret: "" });
  const [body, setBody] = useState<Schema["AlpacaBars"]>(() => ({
    symbol: new URLSearchParams(location.search).get("symbol") ?? "",
    interval: "1d",
    adjustment: "raw",
    start: "2016-01-01",
    end: new Date().toISOString().slice(0, 10),
  }));
  const state = useQuery({
    queryKey: ["alpaca"],
    queryFn: ({ signal }) => api<State>("/alpaca", signal),
    refetchInterval: (query) =>
      query.state.data?.job.state === "running" ? 1000 : false,
  });
  const done = (next: State) => client.setQueryData(["alpaca"], next);
  const save = useMutation({
    mutationFn: () => post<State>("/alpaca/key", keys),
    onSuccess: done,
    // The page does not keep what was typed, whether it was accepted or not.
    onSettled: () => setKeys({ key: "", secret: "" }),
  });
  const remove = useMutation({
    mutationFn: () => post<State>("/alpaca/key/remove"),
    onSuccess: done,
  });
  const refresh = () => client.invalidateQueries({ queryKey: ["alpaca"] });
  const download = useMutation({
    mutationFn: () => post("/alpaca/download", body),
    onSuccess: refresh,
  });
  const stop = useMutation({
    mutationFn: () => post("/alpaca/stop"),
    onSuccess: refresh,
  });
  const data = state.data;
  const job = data?.job;
  const years = Math.max(
    0,
    (Date.parse(body.end) -
      Math.max(Date.parse(body.start), Date.parse("2016-01-01"))) /
      31_557_600_000,
  );
  const bars = Math.round(years * PER_YEAR[body.interval ?? "1d"]) || 0;
  const error =
    state.error ?? save.error ?? remove.error ?? download.error ?? stop.error;
  return (
    <div className="stack ds-page">
      <h1>Alpaca</h1>
      <p>
        Bars for US stocks and ETFs, from 1 minute to 1 day, since 2016. You use
        your own free account and key. FinThesis never supplies one, and only
        reads: it has no way to place an order.{" "}
        <a href="https://alpaca.markets" target="_blank" rel="noreferrer">
          Alpaca’s website
        </a>
      </p>
      {error && <p role="alert">{error.message}</p>}
      {data && !data.connected && (
        <form
          className="panel pad stack"
          aria-label="Your Alpaca key"
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <h2>Your key</h2>
          <p className="muted">
            Use a paper-trading key. It is kept in your system’s password store,
            never in a project, and sent only to Alpaca.
          </p>
          <label className="ds-field">
            Key ID
            <input
              type="password"
              autoComplete="off"
              value={keys.key}
              onChange={(e) => setKeys({ ...keys, key: e.target.value })}
              required
            />
          </label>
          <label className="ds-field">
            Secret key
            <input
              type="password"
              autoComplete="new-password"
              value={keys.secret}
              onChange={(e) => setKeys({ ...keys, secret: e.target.value })}
              required
            />
          </label>
          <button className="primary" disabled={save.isPending}>
            {save.isPending ? "Checking…" : "Save key"}
          </button>
        </form>
      )}
      {data?.connected && (
        <>
          <section className="panel pad stack" aria-label="Your Alpaca key">
            <p>
              Your key is saved. Alpaca lists {data.symbols.toLocaleString()} US
              stocks and ETFs.
              {!data.kept && " It is forgotten when Studio closes."}
            </p>
            <div className="row">
              <button
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
              >
                Remove key
              </button>
            </div>
          </section>
          <form
            className="panel pad stack"
            aria-label="Get bars"
            onSubmit={(e) => {
              e.preventDefault();
              download.mutate();
            }}
          >
            <h2>Get bars</h2>
            <label className="ds-field">
              Symbol, as Alpaca writes it
              <input
                value={body.symbol}
                placeholder="AAPL, SPY, BRK.B"
                onChange={(e) => setBody({ ...body, symbol: e.target.value })}
                required
              />
            </label>
            <label className="ds-field">
              Bar length
              <select
                value={body.interval}
                onChange={(e) =>
                  setBody({
                    ...body,
                    interval: e.target.value as "1m" | "1h" | "1d",
                  })
                }
              >
                <option value="1m">1 minute</option>
                <option value="1h">1 hour</option>
                <option value="1d">1 day</option>
              </select>
            </label>
            <label className="ds-field">
              Prices
              <select
                value={body.adjustment}
                onChange={(e) =>
                  setBody({
                    ...body,
                    adjustment: e.target.value as "raw" | "split",
                  })
                }
              >
                <option value="raw">Original</option>
                <option value="split">Adjusted for splits</option>
              </select>
            </label>
            <label className="ds-field">
              From
              <input
                type="date"
                min="2016-01-01"
                value={body.start}
                onChange={(e) => setBody({ ...body, start: e.target.value })}
                required
              />
            </label>
            <label className="ds-field">
              Until
              <input
                type="date"
                value={body.end}
                onChange={(e) => setBody({ ...body, end: e.target.value })}
                required
              />
            </label>
            <p className="muted">
              Up to about {bars.toLocaleString()} bars, in about{" "}
              {Math.max(1, Math.ceil(bars / 10_000))} requests. The latest 16
              minutes are left out. Bars cover the whole US market.
            </p>
            <button className="primary" disabled={job?.state === "running"}>
              Download
            </button>
          </form>
        </>
      )}
      {job && job.state !== "idle" && (
        <section className="panel pad stack" aria-label="Download">
          <p role="status">
            {job.name}:{" "}
            {job.state === "running"
              ? `${job.bars.toLocaleString()} bars so far`
              : job.state === "done"
                ? `${job.bars.toLocaleString()} bars added to My data`
                : job.state === "stopped"
                  ? "Stopped. Nothing was added."
                  : job.message}
          </p>
          <div className="row">
            {job.state === "running" && (
              <button onClick={() => stop.mutate()}>Stop</button>
            )}
            {job.state === "done" && (
              <button onClick={() => navigate("/data-sources/mine")}>
                Open My data
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
