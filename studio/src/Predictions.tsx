/** Kalshi's markets, only for the person's own trading there. Nothing is asked
    of Kalshi before its rules are accepted, and then only on Search. What is
    saved here stays in this browser. */
import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, post } from "./api";
import MarketTabs from "./MarketTabs";
import { Accept } from "./MoreSource";
import type { components } from "./schema";
import "./Instruments.css";

type State = components["schemas"]["SourceState"];
type Found = components["schemas"]["SourceMarkets"];
type Saved = { symbol: string; label: string; group: string };

const SEARCHES = "kalshi-searches";
const MARKED = "kalshi-saved";
const NOTICE = "For your own Kalshi trading only";

function kept<T>(name: string): T[] {
  try {
    const found: unknown = JSON.parse(localStorage.getItem(name) ?? "[]");
    return Array.isArray(found) ? (found as T[]) : [];
  } catch {
    return [];
  }
}

export default function Predictions({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  const state = useQuery({
    queryKey: ["source", "kalshi"],
    queryFn: ({ signal }) => api<State>("/get-data/more/kalshi", signal),
  });
  const accepted = !!state.data?.accepted;
  const [words, setWords] = useState("");
  const [searches, setSearches] = useState(() => kept<string>(SEARCHES));
  const [marked, setMarked] = useState(() => kept<Saved>(MARKED));
  const search = useMutation({
    mutationFn: (text: string) =>
      post<Found>("/get-data/more/kalshi/markets", {
        venue: "",
        data: "trades",
        search: text,
      }),
  });

  // Taking the yes back also forgets what was saved under it.
  const [had, setHad] = useState(accepted);
  if (had !== accepted) {
    setHad(accepted);
    if (had) {
      setSearches([]);
      setMarked([]);
    }
  }
  useEffect(() => {
    if (state.data && !accepted) {
      localStorage.removeItem(SEARCHES);
      localStorage.removeItem(MARKED);
    }
  }, [state.data, accepted]);

  const keep = <T,>(name: string, set: (next: T[]) => void, next: T[]) => {
    set(next);
    localStorage.setItem(name, JSON.stringify(next));
  };
  const run = (text: string) => {
    setWords(text);
    search.mutate(text);
  };
  const isMarked = (symbol: string) => marked.some((m) => m.symbol === symbol);
  const row = (market: Saved & { note?: string }) => (
    <tr key={market.symbol}>
      <td>
        {market.group}
        <span className="muted">{market.label}</span>
        <span className="muted mono">{market.symbol}</span>
        <span className="muted">{NOTICE}</span>
      </td>
      <td>{market.note || "—"}</td>
      <td>
        <div className="row">
          <button
            aria-pressed={isMarked(market.symbol)}
            onClick={() =>
              keep(
                MARKED,
                setMarked,
                isMarked(market.symbol)
                  ? marked.filter((m) => m.symbol !== market.symbol)
                  : [
                      ...marked,
                      {
                        symbol: market.symbol,
                        label: market.label,
                        group: market.group,
                      },
                    ],
              )
            }
          >
            {isMarked(market.symbol) ? "Bookmarked" : "Bookmark"}
          </button>
          <button
            onClick={() =>
              navigate(
                "/data-sources/kalshi?find=" +
                  encodeURIComponent(words || market.group),
              )
            }
          >
            Get data
          </button>
        </div>
      </td>
    </tr>
  );
  const table = (name: string, rows: (Saved & { note?: string })[]) => (
    <div className="panel table-wrap in-predictions">
      <table aria-label={name}>
        <thead>
          <tr>
            <th>Question</th>
            <th>Closing date and result</th>
            <th aria-label="Actions" />
          </tr>
        </thead>
        <tbody>{rows.map(row)}</tbody>
      </table>
    </div>
  );

  return (
    <div className="stack in-page">
      <h1>Instruments</h1>
      <MarketTabs market="predictions" search="" navigate={navigate} />
      {state.error && <p role="alert">{state.error.message}</p>}
      {state.data?.info.rules && <Accept id="kalshi" state={state.data} />}
      {accepted && (
        <>
          <form
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              const text = words.trim();
              if (!text) return;
              search.mutate(text);
            }}
          >
            <input
              type="search"
              aria-label="Words of a question"
              placeholder="Words of a question"
              value={words}
              onChange={(e) => setWords(e.target.value)}
            />
            <button className="primary" disabled={search.isPending}>
              {search.isPending ? "Searching…" : "Search Kalshi"}
            </button>
            <button
              type="button"
              disabled={!words.trim() || searches.includes(words.trim())}
              onClick={() =>
                keep(SEARCHES, setSearches, [...searches, words.trim()])
              }
            >
              Save this search
            </button>
          </form>
          {searches.length > 0 && (
            <div role="group" aria-label="Saved searches" className="row">
              {searches.map((text) => (
                <span key={text} className="row">
                  <button onClick={() => run(text)}>{text}</button>
                  <button
                    aria-label={`Forget the search ${text}`}
                    onClick={() =>
                      keep(
                        SEARCHES,
                        setSearches,
                        searches.filter((s) => s !== text),
                      )
                    }
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          {search.error && <p role="alert">{search.error.message}</p>}
          {search.data && (
            <>
              <p role="status" className="muted">
                {search.data.total.toLocaleString()}{" "}
                {search.data.total === 1 ? "market" : "markets"}
                {search.data.total > (search.data.found?.length ?? 0) &&
                  `, the first ${search.data.found!.length} shown`}
              </p>
              {table(
                "Found on Kalshi",
                (search.data.found ?? []).map((m) => ({
                  symbol: m.symbol,
                  label: m.label,
                  group: m.group ?? "",
                  note: m.note ?? "",
                })),
              )}
            </>
          )}
          {marked.length > 0 && (
            <>
              <h2>Bookmarked</h2>
              {table("Bookmarked", marked)}
            </>
          )}
        </>
      )}
    </div>
  );
}
