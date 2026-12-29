/** Crypto, stocks, ETFs, indices and forex. Each tab remembers its own view. */
import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { MarketTab } from "./instruments";

export const MARKETS = [
  "crypto",
  "stocks",
  "etfs",
  "indices",
  "forex",
  "predictions",
];
const LAST = "instrument-market";
const viewOf = (market: string) => "instrument-view-" + market;

const inAddress = () => {
  const market = new URLSearchParams(location.search).get("market") ?? "";
  return MARKETS.includes(market) ? market : "crypto";
};

/** The open tab. Coming from elsewhere opens the one last used, as it was. */
export function useRememberedMarket() {
  useState(() => {
    const last = localStorage.getItem(LAST) ?? "crypto";
    if (!location.search && last !== "crypto" && MARKETS.includes(last))
      history.replaceState(
        null,
        "",
        "/instruments" + (localStorage.getItem(viewOf(last)) ?? ""),
      );
  });
  const market = inAddress();
  useEffect(() => {
    localStorage.setItem(LAST, market);
    localStorage.setItem(viewOf(market), location.search);
  });
  return market;
}

/** Where a tab goes: its view as it was left, searching for something if asked. */
function target(market: string, search?: string) {
  const params = new URLSearchParams(
    localStorage.getItem(viewOf(market)) ?? "",
  );
  if (market !== "crypto") params.set("market", market);
  if (search !== undefined) {
    params.set("search", search);
    params.delete("page");
    params.delete("show");
    params.delete("tab");
  }
  const query = params.toString();
  return "/instruments" + (query ? "?" + query : "");
}

type Props = {
  market: string;
  search: string;
  navigate: (path: string) => void;
};

export function useMarketTabs(search: string) {
  return useQuery({
    queryKey: ["instrument-markets", search],
    queryFn: ({ signal }) =>
      api<MarketTab[]>(
        "/instruments/markets?" + new URLSearchParams({ search }),
        signal,
      ),
    placeholderData: keepPreviousData,
  });
}

export default function MarketTabs({ market, search, navigate }: Props) {
  const tabs = useMarketTabs(search);
  return (
    <nav aria-label="Markets" className="in-markets">
      {tabs.data?.map((tab) => (
        <button
          key={tab.market}
          aria-current={tab.market === market ? "page" : undefined}
          onClick={() => tab.market !== market && navigate(target(tab.market))}
        >
          {tab.label}
          {tab.count != null && (
            <span className="muted">
              {tab.count.toLocaleString()}
              {tab.market === "crypto" &&
                (tab.count === 1 ? " exchange" : " exchanges")}
            </span>
          )}
        </button>
      ))}
      {/* Kalshi's markets are searched there, never counted or listed here. */}
      {tabs.data && (
        <button
          aria-current={market === "predictions" ? "page" : undefined}
          onClick={() =>
            market !== "predictions" && navigate(target("predictions"))
          }
        >
          Prediction markets
        </button>
      )}
    </nav>
  );
}

/** "3 more in ETFs": what a search finds in the other tabs. */
export function Elsewhere({ market, search, navigate }: Props) {
  const tabs = useMarketTabs(search);
  const others = (tabs.data ?? []).filter(
    (tab) => tab.market !== market && tab.matching,
  );
  if (!search.trim() || !others.length) return null;
  return (
    <p className="row in-elsewhere">
      {others.map((tab) => (
        <button
          key={tab.market}
          onClick={() => navigate(target(tab.market, search))}
        >
          {tab.matching!.toLocaleString()} more in {tab.label}
        </button>
      ))}
    </p>
  );
}
