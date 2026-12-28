/** Alpaca: the person's own key, under Sources and keys. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./Alpaca.css";

type State = components["schemas"]["AlpacaState"];

export default function Alpaca({ navigate }: Workspace) {
  const client = useQueryClient();
  const [keys, setKeys] = useState({ key: "", secret: "" });
  const state = useQuery({
    queryKey: ["alpaca"],
    queryFn: ({ signal }) => api<State>("/alpaca", signal),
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
  const data = state.data;
  const error = state.error ?? save.error ?? remove.error;
  return (
    <div className="stack ds-page">
      <h1>Alpaca</h1>
      <p>
        <strong>Works with Alpaca.</strong> Thank you to Alpaca for market data
        that people can use in their own research.{" "}
        <a href="https://alpaca.markets" target="_blank" rel="noreferrer">
          alpaca.markets
        </a>
      </p>
      <p>
        Bars for US stocks and ETFs, from 1 minute to 1 day, since 2016. You use
        your own free account and key. FinThesis has none of its own, and only
        reads: it has no way to place an order.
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
          <p>
            <strong>
              For your own research only. Do not share or publish this data.
            </strong>
          </p>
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
        <section className="panel pad stack" aria-label="Your Alpaca key">
          <p role="status">
            Your key is saved. Alpaca lists {data.symbols.toLocaleString()} US
            stocks and ETFs.
            {!data.kept && " It is forgotten when Studio closes."}
          </p>
          <div className="row">
            <button
              className="primary"
              onClick={() => navigate("/get-data?kind=bars")}
            >
              Get data
            </button>
            <button disabled={remove.isPending} onClick={() => remove.mutate()}>
              Remove key
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
