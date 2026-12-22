import { useState, lazy, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import {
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
import "./datasets.css";
const Coverage = lazy(() => import("./Coverage"));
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
function description(r: Row) {
  return [
    r.exchange,
    r.market_category,
    r.instrument_type,
    r.data_type,
    r.target_quote,
  ]
    .filter(Boolean)
    .join(" · ");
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
    ? ["Preview", "Streams", "Schema", "Partitions", "Lineage"]
    : ["Lineage"];
  if (row.stage !== "Raw") tabs.push("Integrity");
  const active = tabs.includes(tab) ? tab : tabs[0];
  return (
    <div className="stack">
      <div className="between">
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
          <p className="muted">
            {selected
              ? [
                  selected.exchange,
                  selected.market_category,
                  selected.instrument_type,
                  selected.kind,
                  row.target_quote,
                ]
                  .filter(Boolean)
                  .join(" · ")
              : description(row)}
          </p>
        </div>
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
          <label htmlFor="stream">Stream</label>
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
                {s.stream_id} · {s.kind} {s.instrument_id}
              </option>
            ))}
          </select>
        </div>
      )}
      {why && <p className="muted">{why}</p>}
      <Coverage detail={detail} applied={applied} apply={apply} />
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
          ) : active === "Streams" ? (
            <div className="stack">
              {streams.map((s) => (
                <div className="between" key={s.key}>
                  <div>
                    <strong>{s.stream_id}</strong>
                    <p>
                      {[
                        s.exchange,
                        s.market_category,
                        s.instrument_type,
                        s.symbol,
                        s.kind,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    <p className="mono">
                      {utc(s.start)} → {utc(s.finish)}
                    </p>
                  </div>
                  <button
                    aria-pressed={selected?.key === s.key}
                    onClick={() => {
                      choose(s.key);
                      view("Preview");
                    }}
                  >
                    Select stream
                  </button>
                </div>
              ))}
            </div>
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
  const [width, resize] = useSaved("explorer-width", 254);
  const [error, warn] = useState("");
  const [expanded, expand] = useState(false);
  const [formVersion, bumpForm] = useState(0);
  const scroll = useRef<HTMLDivElement>(null);
  const query = new URLSearchParams({
    ...filters,
    stage,
    offset: String(offset),
  });
  const list = useQuery({
    queryKey: ["datasets", scope, query.toString()],
    queryFn: ({ signal }) => api<Page>("/datasets?" + query, signal),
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
  // Restore the saved position only once per mount/scope, when the first
  // page of results arrives. Later data changes (pagination, filters,
  // background refreshes) must not re-apply a stale saved offset.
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
  const id = scope + key;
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
      {/* Uncontrolled form: remount on every reset, even when the applied
          filters are unchanged (e.g. clearing draft-only edits), so stale
          draft values are discarded. formVersion guarantees a fresh key. */}
      <form
        key={scope + formVersion + JSON.stringify(filters)}
        onSubmit={(e) => {
          e.preventDefault();
          submit(e.currentTarget);
        }}
        className={"row " + (expanded ? "panel pad" : "")}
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
          {[
            "exchange",
            "symbol",
            "instrument_type",
            "market_category",
            "start",
            "end",
          ].map((name) => (
            <label key={name}>
              {name.replace("_", " ")}
              <input
                name={name}
                defaultValue={filters[name]}
                placeholder={
                  ["start", "end"].includes(name) ? "UTC or ns" : "Exact value"
                }
              />
            </label>
          ))}
          <label>
            Event kind
            <select name="kind" defaultValue={filters.kind}>
              <option value="">Any kind</option>
              <option value="trades">Trades</option>
              <option value="depth">Depth</option>
            </select>
          </label>
          <button>Apply filters</button>
          <button type="button" onClick={() => reset({})}>
            Clear
          </button>
          <p className="muted text-sm">
            Exact filters apply to this inventory page. Preview bounds are
            applied separately.
          </p>
        </div>
      </form>
      {error && <p role="alert">{error}</p>}
      <div
        className="explorer"
        style={{ "--rail": width + "px" } as React.CSSProperties}
      >
        <aside className="panel">
          <div className="between pad">
            <strong>{stage}</strong>
            <span className="mono muted">Page {offset / 20 + 1}</span>
          </div>
          <div
            className="inventory"
            ref={scroll}
            onScroll={(e) =>
              sessionStorage.setItem(
                scope + "scroll",
                String(e.currentTarget.scrollTop),
              )
            }
          >
            {list.isLoading && <p className="pad">Loading…</p>}
            {list.error && <p role="alert">{list.error.message}</p>}
            {list.data?.rows.map((r) => (
              <button
                key={r.key}
                aria-pressed={key === encodeURIComponent(r.key)}
                onClick={() => navigate(path + "/" + encodeURIComponent(r.key))}
              >
                <strong>{title(r)}</strong>
                <span>{description(r)}</span>
                <span>
                  {r.synthetic ? "Legacy sample · " : ""}
                  {r.file_count ?? "—"}{" "}
                  {r.file_count === "1" ? "file" : "files"} · {r.state}
                </span>
                <span>{r.start ? utc(r.start, true) : "Unknown start"}</span>
              </button>
            ))}
            {list.data && !list.data.rows.length && (
              <p className="pad muted">No matching records on this page.</p>
            )}
          </div>
          <div className="between pad">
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
        </aside>
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize inventory"
          tabIndex={0}
          aria-valuenow={width}
          aria-valuemin={190}
          aria-valuemax={370}
          className="resizer"
          onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId))
              resize(
                Math.min(
                  370,
                  Math.max(
                    190,
                    e.clientX -
                      e.currentTarget.parentElement!.getBoundingClientRect()
                        .left,
                  ),
                ),
              );
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight" || e.key === "ArrowLeft")
              resize(
                Math.min(
                  370,
                  Math.max(190, width + (e.key === "ArrowRight" ? 10 : -10)),
                ),
              );
          }}
        />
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
        ) : (
          <div className="panel pad stack items-start">
            <h2>Select a {stage.toLowerCase()} record</h2>
            <p>
              Inspect recorded coverage and lineage. Choose one registered
              stream to preview its data and create a research notebook.
            </p>
            <div className="row">
              <button onClick={() => navigate("/workflows?family=acquisition")}>
                Acquire historical data
              </button>
              <button
                onClick={() => navigate("/workflows?family=registration")}
              >
                Register recordings
              </button>
            </div>
          </div>
        )}
      </div>
      <Migration environment={context.environment} />
    </div>
  );
}
