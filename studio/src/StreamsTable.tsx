import { Fragment, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Eye } from "lucide-react";
import type { Stream } from "./model";
import {
  compareNs,
  exactUtc,
  formatDataType,
  formatEventCount,
  formatExchange,
  formatMarketLabel,
  formatStreamTimestamp,
  sharedUtcDate,
} from "./marketIdentity";

type SortColumn =
  | "instrument"
  | "exchange"
  | "market"
  | "kind"
  | "start"
  | "finish"
  | "event_count";

type StreamWithCount = Stream & { event_count?: string | null };

export function StreamsTable({
  streams,
  selectedKey,
  onPreview,
}: {
  streams: readonly StreamWithCount[];
  selectedKey?: string;
  onPreview: (streamKey: string) => void;
}) {
  const [sortCol, setSortCol] = useState<SortColumn>("instrument");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const sharedDate = useMemo(
    () => sharedUtcDate(streams.flatMap((s) => [s.start, s.finish])),
    [streams],
  );

  const sorted = useMemo(() => {
    const dir = sortDir === "asc" ? 1 : -1;
    return [...streams].sort((a, b) => {
      let cmp = 0;
      if (sortCol === "start") {
        cmp = compareNs(a.start, b.start);
      } else if (sortCol === "finish") {
        cmp = compareNs(a.finish, b.finish);
      } else if (sortCol === "event_count") {
        cmp = compareNs(a.event_count, b.event_count);
      } else if (sortCol === "instrument") {
        cmp = (a.symbol ?? a.instrument_id ?? "").localeCompare(
          b.symbol ?? b.instrument_id ?? "",
        );
      } else if (sortCol === "exchange") {
        cmp = formatExchange(a.exchange).localeCompare(
          formatExchange(b.exchange),
        );
      } else if (sortCol === "market") {
        cmp = formatMarketLabel(
          a.market_category,
          a.instrument_type,
        ).localeCompare(
          formatMarketLabel(b.market_category, b.instrument_type),
        );
      } else if (sortCol === "kind") {
        cmp = formatDataType(a.kind).localeCompare(formatDataType(b.kind));
      }
      if (cmp !== 0) return cmp * dir;
      // Stable deterministic tie-breaker using full canonical key
      return a.key.localeCompare(b.key);
    });
  }, [streams, sortCol, sortDir]);

  function toggleSort(col: SortColumn) {
    if (sortCol === col) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortCol(col);
      setSortDir("asc");
    }
  }

  const arrow = (col: SortColumn) =>
    sortCol === col ? (sortDir === "asc" ? " ↑" : " ↓") : "";

  return (
    <section className="panel streams-section" aria-label="Streams">
      <div className="between streams-header">
        <h3>
          Streams <span className="muted">({streams.length})</span>
        </h3>
        {sharedDate && (
          <span className="mono muted text-sm" data-testid="shared-date">
            {sharedDate} UTC
          </span>
        )}
      </div>
      <div className="table-wrap">
        <table className="ds-table streams-table">
          <thead>
            <tr>
              <th aria-label="Details" style={{ width: 28 }} />
              <th>
                <button type="button" onClick={() => toggleSort("instrument")}>
                  Instrument{arrow("instrument")}
                </button>
              </th>
              <th>
                <button type="button" onClick={() => toggleSort("exchange")}>
                  Exchange{arrow("exchange")}
                </button>
              </th>
              <th>
                <button type="button" onClick={() => toggleSort("market")}>
                  Market{arrow("market")}
                </button>
              </th>
              <th>
                <button type="button" onClick={() => toggleSort("kind")}>
                  Data type{arrow("kind")}
                </button>
              </th>
              <th>
                <button type="button" onClick={() => toggleSort("start")}>
                  First event{arrow("start")}
                </button>
              </th>
              <th>
                <button type="button" onClick={() => toggleSort("finish")}>
                  Last event{arrow("finish")}
                </button>
              </th>
              <th className="num">
                <button type="button" onClick={() => toggleSort("event_count")}>
                  Events{arrow("event_count")}
                </button>
              </th>
              <th>Preview</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((s) => {
              const isSelected = selectedKey === s.key;
              const isOpen = !!expanded[s.key];
              const market = formatMarketLabel(
                s.market_category,
                s.instrument_type,
              );
              const firstExact = exactUtc(s.start);
              const lastExact = exactUtc(s.finish);
              const singleEvent = Boolean(
                s.start && s.finish && s.start === s.finish,
              );
              return (
                <Fragment key={s.key}>
                  <tr
                    data-stream-key={s.key}
                    className={isSelected ? "selected" : undefined}
                  >
                    <td>
                      <button
                        type="button"
                        className="icon expand-btn"
                        aria-expanded={isOpen}
                        aria-label={
                          isOpen
                            ? "Hide exact stream details"
                            : "Show exact stream details"
                        }
                        onClick={() =>
                          setExpanded((prev) => ({
                            ...prev,
                            [s.key]: !prev[s.key],
                          }))
                        }
                      >
                        {isOpen ? (
                          <ChevronDown size={14} />
                        ) : (
                          <ChevronRight size={14} />
                        )}
                      </button>
                    </td>
                    <td className="mono ds-symbol">
                      {s.symbol ?? s.instrument_id ?? "—"}
                    </td>
                    <td>{formatExchange(s.exchange)}</td>
                    <td>{market}</td>
                    <td>{formatDataType(s.kind)}</td>
                    <td className="mono" title={firstExact}>
                      {formatStreamTimestamp(s.start, sharedDate)}
                    </td>
                    <td className="mono" title={lastExact}>
                      {formatStreamTimestamp(s.finish, sharedDate)}
                      {singleEvent && (
                        <span className="muted text-xs"> (single)</span>
                      )}
                    </td>
                    <td className="num mono">
                      {formatEventCount(s.event_count)}
                    </td>
                    <td>
                      <button
                        type="button"
                        aria-pressed={isSelected}
                        onClick={() => onPreview(s.key)}
                      >
                        <Eye size={14} /> Preview
                      </button>
                    </td>
                  </tr>
                  {isOpen && (
                    <tr className="stream-detail-row">
                      <td colSpan={9}>
                        <dl className="stream-detail-grid mono">
                          <div>
                            <dt>First event (UTC ns)</dt>
                            <dd>{firstExact}</dd>
                          </div>
                          <div>
                            <dt>Last event (UTC ns)</dt>
                            <dd>{lastExact}</dd>
                          </div>
                          <div>
                            <dt>Stream ID</dt>
                            <dd>{s.stream_id}</dd>
                          </div>
                          <div>
                            <dt>Canonical instrument ID</dt>
                            <dd>{s.instrument_id ?? "—"}</dd>
                          </div>
                          <div>
                            <dt>Files</dt>
                            <dd>{s.files.length}</dd>
                          </div>
                        </dl>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
