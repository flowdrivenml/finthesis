/** Alpaca: the person's own key, under Sources and keys. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { connectPath } from "./connect";
import type { components } from "./schema";
import RemoveKey from "./RemoveKey";

type State = components["schemas"]["AlpacaState"];

export default function Alpaca({ navigate }: Workspace) {
  const client = useQueryClient();
  const state = useQuery({
    queryKey: ["alpaca"],
    queryFn: ({ signal }) => api<State>("/alpaca", signal),
  });
  const done = (next: State) => client.setQueryData(["alpaca"], next);
  const remove = useMutation({
    mutationFn: () => post<State>("/alpaca/key/remove"),
    onSuccess: done,
  });
  const data = state.data;
  const error = state.error ?? remove.error;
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
        <section className="panel pad stack" aria-label="Your Alpaca key">
          <p>No key yet. Connect takes about two minutes.</p>
          <div className="row">
            <button
              className="primary"
              onClick={() => navigate(connectPath("alpaca"))}
            >
              Connect
            </button>
          </div>
        </section>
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
            <RemoveKey busy={remove.isPending} remove={() => remove.mutate()} />
          </div>
        </section>
      )}
    </div>
  );
}
