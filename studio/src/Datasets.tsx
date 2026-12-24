import { PinButton } from "./PinButton";
import { useState, lazy, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  FilePlus2,
  ChevronLeft,
  ChevronRight,
  Filter,
  FlaskConical,
  RefreshCw,
  Search,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import {
  stages,
  type Row,
  type Detail,
  type Bounds,
  type Preview as Sample,
} from "./model";
import { interval, utc } from "./time";
import { Integrity, Migration } from "./Integrity";
import { Handoff } from "./Handoff";
import Preview from "./Preview";
import { InstrumentPopover } from "./InstrumentPopover";
import { StreamsTable } from "./StreamsTable";
import { TimeRangeControl } from "./TimeRangeControl";
import {
  formatDataType,
  formatExchange,
  formatMarketLabel,
  summarizeDataTypes,
  summarizeExchanges,
  summarizeMarkets,
} from "./marketIdentity";
import "./datasets.css";
const Lineage = lazy(() => import("./Lineage"));
import { describe, type Page } from "./model";
function title(r: Row) {
  return (
    r.symbol ??
    (r.output_ref
      ? "Output " + r.output_ref
      : r.publication
        ? "Publication " + r.publication
        : (r.exchange ?? r.stage))
  );
}
function useSaved<T>(key: string, initial: T): [T, (v: T) => void] {
  const [value, set] = useState<T>(
    () => JSON.parse(sessionStorage.getItem(key) ?? "null") ?? initial,
  );
  return [
    value,
    (v) => {
      set(v);
      sessionStorage.setItem(key, JSON.stringify(v));
    },
  ];
}
const empty: Bounds = {
  start: null,
  end: null,
  time_field: "event_timestamp_ns",
};
function Explorer({
  workspace,
  detail,
  scope,
}: {
  workspace: Workspace;
  detail: Detail;
  scope: string;
}) {
  const { row, streams } = detail;
  const evidence = [
    ...new Set(
      detail.lineage.flatMap(({ label }) =>
        label.startsWith("Specification · ")
          ? [label.slice("Specification · ".length)]
          : [],
      ),
    ),
  ];
  const [stream, choose] = useSaved(scope + "stream", "");
  const selected =
    streams.find((s) => s.key === stream) ??
    (streams.length === 1 ? streams[0] : undefined);
  const [applied, apply] = useSaved(scope + "bounds", empty);
  const [tab, view] = useSaved(scope + "tab", "Preview");
  const request = { key: row.key, stream: selected?.key ?? "", ...applied };
  const preview = useQuery({
    queryKey: ["datasets", scope, "preview", request],
    enabled: !!selected,
    queryFn: () => post<Sample>("/previews/rows", request),
  });
  const why =
    detail.reason ??
    (!selected
      ? "Choose one exact stream for preview and research."
      : preview.error?.message);
  const tabs = streams.length
    ? ["Preview", "Schema", "Partitions", "Lineage"]
    : ["Lineage"];
  if (row.stage !== "Raw") tabs.push("Integrity");
  const active = tabs.includes(tab) ? tab : tabs[0];
  const memberList = detail.instruments.length
    ? detail.instruments
    : streams.map((s) => ({
        instrument_id: s.instrument_id,
        symbol: s.symbol,
        exchange: s.exchange,
        market_category: s.market_category,
        instrument_type: s.instrument_type,
        kind: s.kind,
      }));
  const headerSubtitle = selected
    ? [
        formatExchange(selected.exchange),
        formatMarketLabel(selected.market_category, selected.instrument_type),
        formatDataType(selected.kind),
        row.target_quote,
      ]
        .filter((v) => v && v !== "—")
        .join(" · ")
    : [
        summarizeExchanges(memberList, row.exchange),
        summarizeMarkets(memberList, row.market_category, row.instrument_type),
        summarizeDataTypes(memberList, row.data_type),
      ]
        .filter((v) => v && v !== "—")
        .join(" · ");
  return (
    <div className="stack">
      <div className="between" style={{ flexWrap: "wrap", gap: 12 }}>
        <div>
          <div className="eyebrow">
            {row.synthetic ? "Legacy sample · " : ""}
            {row.stage}{" "}
            {row.publication
              ? "· Publication " + row.publication
              : row.output_ref
                ? "· Output " + row.output_ref
                : ""}
          </div>
          <h2 className="subject">{selected?.symbol ?? title(row)}</h2>
          <p className="muted">{headerSubtitle || title(row)}</p>
        </div>
        <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
          <PinButton
            target={{
              kind: "dataset",
              key: location.pathname.split("/").slice(2, 4).join("/"),
              project: "",
              label: (selected?.symbol ?? title(row)) + " " + row.stage,
            }}
          />
          <TimeRangeControl applied={applied} apply={apply} />
          {selected && preview.data && !why ? (
            <Handoff
              workspace={workspace}
              selection={request}
              row={row}
              stream={selected}
              streams={streams}
            />
          ) : (
            <button className="primary" disabled>
              <FlaskConical />
              Use in Research
            </button>
          )}
        </div>
      </div>
      {(applied.start || applied.end) && (
        <p className="muted mono text-sm">
          Time range · {applied.time_field} ·{" "}
          {applied.start ? utc(applied.start) : "Unbounded"} →{" "}
          {applied.end ? utc(applied.end) : "Unbounded"}
        </p>
      )}
      {!!evidence.length && (
        <div className="row">
          <span className="muted">Historical specifications</span>
          {evidence.map((kind) => (
            <button
              key={kind}
              title="Inspect specification evidence in Lineage"
              onClick={() => view("Lineage")}
            >
              {kind}
            </button>
          ))}
        </div>
      )}
      {!!streams.length && (
        <div className="row">
          <label htmlFor="stream">Selected stream</label>
          <select
            className="flex-1 mono"
            id="stream"
            value={selected?.key ?? ""}
            onChange={(e) => choose(e.target.value)}
          >
            {streams.length > 1 && (
              <option value="">Select one of {streams.length} streams</option>
            )}
            {streams.map((s) => (
              <option key={s.key} value={s.key}>
                {[
                  s.symbol ?? s.instrument_id ?? s.stream_id,
                  formatExchange(s.exchange),
                  formatMarketLabel(s.market_category, s.instrument_type),
                  formatDataType(s.kind),
                  s.stream_id.slice(0, 8),
                ].join(" · ")}
              </option>
            ))}
          </select>
        </div>
      )}
      {why && <p className="muted">{why}</p>}
      {!!streams.length && (
        <StreamsTable
          streams={streams}
          selectedKey={selected?.key}
          onPreview={(streamKey) => {
            choose(streamKey);
            view("Preview");
          }}
        />
      )}
      <section className="panel">
        <div className="tabs">
          {tabs.map((t) => (
            <button key={t} aria-pressed={t === active} onClick={() => view(t)}>
              {t}
            </button>
          ))}
        </div>
        <div className="pad">
          {active === "Integrity" ? (
            <Integrity key={row.key} row={row} />
          ) : active === "Lineage" ? (
            <Lineage detail={detail} />
          ) : active === "Partitions" ? (
            <dl className="facts">
              {detail.partitions.length
                ? detail.partitions.map((p, i) => (
                    <div key={i}>
                      <dt>{p.label}</dt>
                      <dd>{p.value}</dd>
                    </div>
                  ))
                : "No partition evidence."}
            </dl>
          ) : preview.data ? (
            active === "Preview" ? (
              <Preview
                data={preview.data}
                scope={scope + JSON.stringify(request)}
              />
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Field</th>
                      <th>Type</th>
                      <th>Meaning</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.data.schema.map((c) => (
                      <tr key={c.name}>
                        <td className="mono">{c.name}</td>
                        <td>{c.type}</td>
                        <td>{c.meaning ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          ) : (
            <p>{why ?? "Opening bounded preview…"}</p>
          )}
        </div>
      </section>
    </div>
  );
}
export default function Datasets(workspace: Workspace) {
  return (
    <Inventory
      key={location.pathname.split("/")[2] ?? "Merged"}
      workspace={workspace}
    />
  );
}
function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  return (
    (
      {
        order_book_l2: "Depth",
        trades: "Trades",
        trade: "Trades",
        depth: "Depth",
        perpetual: "Perpetual",
        linear: "Linear",
        inverse: "Inverse",
        spot: "Spot",
        future: "Future",
        complete: "Complete",
        verified: "Verified",
        partial: "Partial",
        missing: "Missing",
        unverified: "Unverified",
        failed: "Failed",
        available: "Available",
      } as Record<string, string>
    )[value] ?? titleCase(value)
  );
}
function titleCase(value: string): string {
  return value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
function formatBytes(value: string | null | undefined): string {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "—";
  if (n >= 2 ** 30) return (n / 2 ** 30).toFixed(1) + " GiB";
  if (n >= 2 ** 20) return (n / 2 ** 20).toFixed(1) + " MiB";
  if (n >= 1024) return (n / 1024).toFixed(1) + " KiB";
  return n + " B";
}
function formatDate(ns: string | null | undefined): string {
  if (!ns || !/^-?\d+$/.test(ns)) return "—";
  const d = new Date(Number(BigInt(ns) / 1_000_000n));
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}
function period(r: Row): string {
  if (!r.start && !r.finish) return "—";
  return formatDate(r.start) + " – " + formatDate(r.finish);
}
const SORTABLE: Record<string, { key: string; label: string }[]> = {
  Raw: [
    { key: "symbol", label: "Instrument" },
    { key: "exchange", label: "Exchange" },
    { key: "start", label: "Earliest" },
    { key: "finish", label: "Latest" },
    { key: "recorded_bytes", label: "Size" },
    { key: "file_count", label: "Files" },
    { key: "state", label: "Status" },
  ],
  Normalized: [
    { key: "symbol", label: "Instrument" },
    { key: "exchange", label: "Exchange" },
    { key: "start", label: "Earliest" },
    { key: "finish", label: "Latest" },
    { key: "recorded_bytes", label: "Size" },
    { key: "file_count", label: "Files" },
    { key: "state", label: "Status" },
  ],
  Merged: [
    { key: "start", label: "Earliest" },
    { key: "finish", label: "Latest" },
    { key: "recorded_bytes", label: "Size" },
    { key: "file_count", label: "Files" },
    { key: "state", label: "Status" },
  ],
  Converted: [
    { key: "start", label: "Earliest" },
    { key: "finish", label: "Latest" },
    { key: "recorded_bytes", label: "Size" },
    { key: "file_count", label: "Files" },
    { key: "state", label: "Status" },
  ],
};
type Summary = {
  registered: string;
  with_history: string;
  exchanges: string;
  storage: Record<string, [string | null, string]>;
};
function Inventory({ workspace }: { workspace: Workspace }) {
  const { navigate, context } = workspace;
  const [, , section, key] = location.pathname.split("/");
  const stage = stages.find((s) => s === section) ?? "Merged";
  const scope =
    "explorer:" +
    context.environment +
    ":" +
    context.registry +
    ":" +
    stage +
    ":";
  const [filters, setFilters] = useSaved<Record<string, string>>(
    scope + "filters",
    {},
  );
  const [offset, setOffset] = useSaved(scope + "offset", 0);
  const [error, warn] = useState("");
  const [expanded, expand] = useState(false);
  const [formVersion, bumpForm] = useState(0);
  const [sort, setSort] = useSaved(scope + "sort", "");
  const [order, setOrder] = useSaved(scope + "order", "asc");
  const scroll = useRef<HTMLDivElement>(null);
  const query = new URLSearchParams({
    ...filters,
    stage,
    offset: String(offset),
    ...(sort ? { sort, order } : {}),
  });
  const list = useQuery({
    queryKey: ["datasets", scope, query.toString()],
    queryFn: ({ signal }) => api<Page>("/datasets?" + query, signal),
  });
  const summary = useQuery({
    queryKey: ["datasets", "summary", context.environment, context.registry],
    queryFn: ({ signal }) => api<Summary>("/datasets/summary", signal),
    staleTime: 60_000,
  });
  const path = "/datasets/" + stage;
  const detail = useQuery({
    queryKey: ["datasets", scope, key],
    enabled: !!key,
    queryFn: ({ signal }) =>
      api<Parameters<typeof describe>[0]>("/datasets/" + key, signal).then(
        describe,
      ),
  });
  const restored = useRef(false);
  useEffect(() => {
    restored.current = false;
  }, [scope]);
  useEffect(() => {
    if (restored.current || !list.data) return;
    restored.current = true;
    if (scroll.current)
      scroll.current.scrollTop =
        Number(sessionStorage.getItem(scope + "scroll")) || 0;
  }, [scope, list.data]);
  function top() {
    if (scroll.current) scroll.current.scrollTop = 0;
    sessionStorage.removeItem(scope + "scroll");
  }
  function reset(next: Record<string, string>) {
    setFilters(next);
    bumpForm((v) => v + 1);
    setOffset(0);
    top();
    navigate(path);
    warn("");
  }
  function submit(form: HTMLFormElement) {
    const data = Object.fromEntries(new FormData(form)) as Record<
      string,
      string
    >;
    try {
      const bounds = interval(data.start ?? "", data.end ?? "");
      reset(
        Object.fromEntries(
          Object.entries({ ...data, ...bounds }).filter(
            (entry): entry is [string, string] => !!entry[1],
          ),
        ),
      );
    } catch (err) {
      warn(String(err));
    }
  }
  function toggleSort(column: string) {
    if (sort === column) {
      setOrder(order === "asc" ? "desc" : "asc");
    } else {
      setSort(column);
      setOrder("asc");
    }
    setOffset(0);
  }
  const id = scope + key;
  const hasFilters = Object.keys(filters).length > 0;
  const sortable = SORTABLE[stage] ?? [];
  const sortLabel = (column: string) =>
    sort === column ? (order === "asc" ? " ↑" : " ↓") : "";
  return (
    <div className="stack">
      <div className="between">
        <h1>Datasets</h1>
        <div className="row">
          <button
            onClick={() => {
              void list.refetch();
              if (key) void detail.refetch();
            }}
            aria-label="Refresh datasets"
          >
            <RefreshCw />
          </button>
          <button onClick={() => navigate("/add-data")}>
            <FilePlus2 />
            Add data
          </button>
          <button aria-pressed={expanded} onClick={() => expand(!expanded)}>
            <Filter />
            Filters {Object.keys(filters).length || ""}
          </button>
        </div>
      </div>
      <div className="tabs stages">
        {stages.map((s) => (
          <button
            key={s}
            onClick={() => navigate("/datasets/" + s)}
            aria-pressed={stage === s}
          >
            {s}
          </button>
        ))}
      </div>
      {summary.data && (
        <p className="muted ds-summary" aria-label="Inventory summary">
          <span>
            <strong>{summary.data.registered}</strong> registered instruments
          </span>
          <span>
            <strong>{summary.data.with_history}</strong> with history
          </span>
          <span>
            <strong>{summary.data.exchanges}</strong> exchanges
          </span>
          {Object.entries(summary.data.storage)
            .filter(([, [bytes]]) => bytes)
            .map(([name, [bytes]]) => (
              <span key={name}>
                {titleCase(name)}: <strong>{formatBytes(bytes)}</strong>
              </span>
            ))}
          <span className="muted">All stages</span>
        </p>
      )}
      <form
        key={scope + formVersion + JSON.stringify(filters)}
        onSubmit={(e) => {
          e.preventDefault();
          submit(e.currentTarget);
        }}
        className={"row ds-filters " + (expanded ? "panel pad" : "")}
      >
        <input
          className="flex-1"
          aria-label="Search inventory"
          placeholder="Search inventory"
          defaultValue={filters.search}
          name="search"
        />
        <button>
          <Search />
          Search
        </button>
        <div className="filter-fields" hidden={!expanded}>
          {["exchange", "symbol", "instrument_type", "market_category"].map(
            (name) => (
              <label key={name}>
                {name.replace("_", " ")}
                <input
                  name={name}
                  defaultValue={filters[name]}
                  placeholder="Exact value"
                />
              </label>
            ),
          )}
          <label>
            Data type
            <select name="kind" defaultValue={filters.kind}>
              <option value="">Any</option>
              <option value="trades">Trades</option>
              <option value="depth">Depth</option>
            </select>
          </label>
          <label>
            Start (UTC or ns)
            <input name="start" defaultValue={filters.start} />
          </label>
          <label>
            End (UTC or ns)
            <input name="end" defaultValue={filters.end} />
          </label>
          <button>Apply filters</button>
          <button type="button" onClick={() => reset({})}>
            Clear filters
          </button>
        </div>
      </form>
      {error && <p role="alert">{error}</p>}
      <div
        className="ds-table-wrap"
        ref={scroll}
        onScroll={(e) =>
          sessionStorage.setItem(
            scope + "scroll",
            String(e.currentTarget.scrollTop),
          )
        }
      >
        <table className="ds-table">
          <thead>
            <tr>
              {(stage === "Merged" || stage === "Converted"
                ? [
                    ["symbol", "Instruments"],
                    ["exchange", "Exchanges"],
                    ["market_category", "Markets"],
                    ["data_type", "Data types"],
                    ["start", "Historical period"],
                    ["file_count", "Files"],
                    ["recorded_bytes", "Size"],
                    ["state", "Status"],
                  ]
                : [
                    ["symbol", "Instrument"],
                    ["exchange", "Exchange"],
                    ["market_category", "Market"],
                    ["data_type", "Data type"],
                    ["start", "Historical period"],
                    ["file_count", "Files"],
                    ["recorded_bytes", "Size"],
                    ["state", "Status"],
                  ]
              ).map(([column, label]) => {
                const sortableColumn = sortable.find((c) => c.key === column);
                const numeric = ["file_count", "recorded_bytes"].includes(
                  column,
                );
                return (
                  <th key={column} className={numeric ? "num" : undefined}>
                    {sortableColumn ? (
                      <button onClick={() => toggleSort(sortableColumn.key)}>
                        {label}
                        {sortLabel(sortableColumn.key)}
                      </button>
                    ) : (
                      label
                    )}
                  </th>
                );
              })}
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {list.data?.rows.map((r) => {
              const members = r.instruments ?? [];
              const multiStage =
                r.stage === "Merged" || r.stage === "Converted";
              const count = r.instrument_count ?? members.length;
              const instrumentLabel = multiStage
                ? members.length === 1
                  ? (members[0].symbol ?? title(r))
                  : count > 1
                    ? `${count} instruments`
                    : (r.symbol ?? title(r))
                : (r.symbol ?? title(r));
              const marketDisplay = multiStage
                ? summarizeMarkets(
                    members,
                    r.market_category,
                    r.instrument_type,
                  )
                : formatMarketLabel(r.market_category, r.instrument_type);
              const exchangeDisplay = multiStage
                ? summarizeExchanges(members, r.exchange)
                : formatExchange(r.exchange);
              const dataTypeDisplay = multiStage
                ? summarizeDataTypes(members, r.data_type)
                : formatDataType(r.data_type);
              return (
                <tr
                  key={r.key}
                  className={
                    key === encodeURIComponent(r.key) ? "selected" : undefined
                  }
                  onClick={() =>
                    navigate(path + "/" + encodeURIComponent(r.key))
                  }
                >
                  <td className="ds-symbol">
                    {multiStage && members.length > 0 ? (
                      <InstrumentPopover
                        label={instrumentLabel}
                        members={members}
                      />
                    ) : (
                      instrumentLabel
                    )}
                  </td>
                  <td>{exchangeDisplay}</td>
                  <td>{marketDisplay}</td>
                  <td>{dataTypeDisplay}</td>
                  <td>{period(r)}</td>
                  <td className="num">{r.file_count ?? "—"}</td>
                  <td className="num">{formatBytes(r.recorded_bytes)}</td>
                  <td>{humanize(r.state)}</td>
                  <td>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        navigate(path + "/" + encodeURIComponent(r.key));
                      }}
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {list.isLoading && <p className="pad">Loading…</p>}
        {list.error && (
          <p role="alert">
            {list.error.message}{" "}
            <button onClick={() => void list.refetch()}>Retry</button>
          </p>
        )}
        {list.data && !list.data.rows.length && !list.error && (
          <p className="pad muted">
            {hasFilters ? (
              <>
                No datasets match these filters.{" "}
                <button onClick={() => reset({})}>Clear filters</button>
              </>
            ) : (
              <>
                No datasets available.{" "}
                <button
                  onClick={() => navigate("/workflows?family=acquisition")}
                >
                  Acquire historical data
                </button>{" "}
                <button onClick={() => navigate("/markets")}>
                  Browse markets
                </button>
              </>
            )}
          </p>
        )}
      </div>
      <div className="between">
        <div className="row">
          <button
            disabled={!offset}
            aria-label="Previous page"
            onClick={() => {
              setOffset(offset - 20);
              top();
            }}
          >
            <ChevronLeft />
          </button>
          <span className="muted">Page {offset / 20 + 1} · 20 per page</span>
          <button
            disabled={!list.data?.more}
            aria-label="Next page"
            onClick={() => {
              setOffset(offset + 20);
              top();
            }}
          >
            <ChevronRight />
          </button>
        </div>
        <span className="muted">
          {list.data?.rows.length ?? 0} shown
          {list.data?.more ? " · more available" : ""}
        </span>
      </div>
      {detail.error ? (
        <p role="alert">{detail.error.message}</p>
      ) : detail.data ? (
        <Explorer
          key={id}
          detail={detail.data}
          workspace={workspace}
          scope={id}
        />
      ) : key ? (
        <p>Opening dataset…</p>
      ) : null}
      <Migration environment={context.environment} />
    </div>
  );
}
