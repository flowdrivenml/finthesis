import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { formatExchange } from "./marketIdentity";

export type Instrument = { id: number; label: string };

type Row = {
  id: string;
  symbol: string;
  exchange: string;
  market_category: string;
  instrument_type: string;
};

const word = (value: string) =>
  value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ");

/** A ticker alone never identifies an instrument. */
export function instrumentLabel(row: Row): string {
  return [
    row.symbol,
    formatExchange(row.exchange),
    word(row.market_category),
    word(row.instrument_type),
  ].join(" · ");
}

export function InstrumentSelect({
  value,
  onChange,
}: {
  value: Instrument | null;
  onChange: (next: Instrument | null) => void;
}) {
  const [search, setSearch] = useState("");
  const results = useQuery({
    queryKey: ["instrument-select", search],
    queryFn: ({ signal }) =>
      api<{ rows: Row[]; more: boolean }>(
        "/inventory/markets?limit=25&search=" + encodeURIComponent(search),
        signal,
      ),
    enabled: !value && search.trim().length > 1,
  });
  if (value)
    return (
      <div className="row">
        <span>
          Instrument: <strong>{value.label}</strong>
        </span>
        <button type="button" onClick={() => onChange(null)}>
          Change instrument
        </button>
      </div>
    );
  return (
    <div className="stack">
      <input
        type="search"
        aria-label="Search catalogue instrument"
        placeholder="Instrument symbol, for example BTCUSDT"
        maxLength={128}
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />
      {results.error && <p role="alert">{results.error.message}</p>}
      {results.data && (
        <div className="row" role="group" aria-label="Matching instruments">
          {results.data.rows.map((row) => (
            <button
              type="button"
              key={row.id}
              onClick={() =>
                onChange({ id: Number(row.id), label: instrumentLabel(row) })
              }
            >
              {instrumentLabel(row)}
            </button>
          ))}
          {!results.data.rows.length && (
            <span className="muted">
              No catalogue instrument matches. Initialize it from Markets first.
            </span>
          )}
          {results.data.more && (
            <span className="muted">More matches: refine the search.</span>
          )}
        </div>
      )}
    </div>
  );
}
