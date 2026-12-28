/** My data: what is on this computer, for which days, and what can be done with it. */
import { memo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Workspace } from "./api";
import AddOwn from "./AddOwn";
import MyDataSet from "./MyDataSet";
import OrderPanel, { type Order } from "./OrderPanel";
import MyDelete, { Leftovers, Results, type Deleted } from "./MyDelete";
import {
  amount,
  choices,
  covers,
  described,
  ends,
  filterNames,
  grouped,
  groupings,
  joined,
  matches,
  parts,
  readFilters,
  sorts,
  upTo,
  type Days,
  type Grouping,
  type Row,
} from "./myData";
import { displayName } from "./names";
import type { components } from "./schema";
import Typed from "./Typed";
import { useMedia } from "./useMedia";
import "./MyData.css";

type Rows = components["schemas"]["MyRows"];
const SHOWN = 200;

const kinds = [
  ["kind", "Any kind"],
  ["source", "Any source"],
  ["type", "Any market type"],
  ["project", "Any project"],
  ["format", "Any format"],
  ["state", "Any state"],
] as const;

function Line({
  row,
  name,
  runs,
}: {
  row: Row;
  name: "original" | "standard";
  runs: Days[];
}) {
  if (!row.first || !row.last) return <span className="md-line" />;
  const piece = (list: Days[], kind: string) =>
    parts(joined(list), row.first!, row.last!).map(({ left, width }) => (
      <i
        key={kind + left}
        className={"md-" + kind}
        style={{ left: left + "%", width: width + "%" }}
      />
    ));
  return (
    <span className="md-line">
      {piece(runs, name)}
      {name === "original" && piece(row.missing, "gap")}
    </span>
  );
}

const RowButton = memo(function RowButton({
  row,
  by,
  on,
  several,
  pick,
}: {
  row: Row;
  by: Grouping;
  on: boolean;
  /** Whether a click marks the row, beside others. */
  several: boolean;
  pick: (id: string) => void;
}) {
  // What the heading already says is left out.
  const second = [
    by === "source" || by === "project" ? row.kind : "",
    row.step,
    by === "source" ? "" : row.source_name,
  ];
  const line = ends(row);
  return (
    <li>
      <button
        type="button"
        className="md-row"
        aria-pressed={on}
        aria-label={described(row)}
        onClick={() => pick(row.id)}
      >
        {several && <span className="md-mark" aria-hidden="true" />}
        <span className="md-name">
          <strong>{by === "market" ? row.kind : row.market}</strong>
          <small>{second.filter(Boolean).join(", ")}</small>
        </span>
        <span className="md-lines">
          {row.original && (
            <Line row={row} name="original" runs={row.original} />
          )}
          {row.standard && (
            <Line row={row} name="standard" runs={row.standard} />
          )}
          {line && (
            <span className="md-ends">
              <span>{line[0]}</span>
              <span>{line[1]}</span>
            </span>
          )}
        </span>
        <span className="md-covers">
          <strong className={row.missing.length ? "md-warn" : undefined}>
            {covers(row)}
          </strong>
          <small>{amount(row.bytes)}</small>
          {row.state !== "ready" && (
            <small className="md-warn">
              {row.state === "missing" ? "Files not found" : "Changed"}
            </small>
          )}
        </span>
      </button>
    </li>
  );
});

/** One quiet line for what is still kept the old way. */
function Older({ navigate }: Workspace) {
  const older = useQuery({
    queryKey: ["my-data", "older"],
    queryFn: ({ signal }) => api<boolean>("/my-data/older", signal),
    staleTime: Infinity,
  });
  if (!older.data) return null;
  return (
    <p className="muted">
      Data you prepared earlier is on the{" "}
      <a
        href="/datasets"
        onClick={(e) => {
          e.preventDefault();
          navigate("/datasets");
        }}
      >
        Datasets page
      </a>
      .
    </p>
  );
}

/** `/my-data`. The grouping, filters and chosen dataset are in the address. */
export default function MyData(workspace: Workspace) {
  const { navigate } = workspace;
  const params = new URLSearchParams(location.search);
  const by =
    (params.get("by") ?? "") in groupings ? params.get("by")! : "market";
  const sort =
    (params.get("sort") ?? "") in sorts ? params.get("sort")! : "name";
  const filters = readFilters(location.search);
  const open = params.get("open") ?? "";
  const wide = useMedia("(min-width: 1101px)");
  const [limit, setLimit] = useState(SHOWN);
  const found = useQuery({
    queryKey: ["my-data", "rows"],
    queryFn: ({ signal }) => api<Rows>("/my-data/rows", signal),
  });

  function set(changes: Record<string, string>) {
    const next = new URLSearchParams(location.search);
    for (const [name, value] of Object.entries(changes))
      if (value) next.set(name, value);
      else next.delete(name);
    const query = next.toString().replaceAll("%2F", "/");
    navigate("/my-data" + (query && "?" + query));
  }
  // One function for every row, so that choosing one does not draw them all.
  const [pick] = useState(() => (id: string) => set({ open: id }));

  const [adding, add] = useState(false);
  const [ordering, setOrdering] = useState<{ id: string; order: Order }>();
  const [several, selecting] = useState(false);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [toggle] = useState(
    () => (id: string) =>
      setPicked((before) => {
        const next = new Set(before);
        if (!next.delete(id)) next.add(id);
        return next;
      }),
  );
  const [results, setResults] = useState<Deleted[]>([]);
  const [own] = useState(() => (id: string) => {
    add(false);
    // What was just added is shown, whatever was filtered before.
    set({ ...Object.fromEntries(filterNames.map((n) => [n, ""])), open: id });
  });

  const every = found.data?.rows ?? [];
  const offered = choices(every);
  const active = filterNames.some((name) => filters[name]);
  const rows = every.filter((row) => matches(row, filters));
  // Only what the filters show: nothing that cannot be seen is ever deleted.
  const marked = several ? rows.filter((row) => picked.has(row.id)) : [];
  function finished(found: Deleted[]) {
    setResults(found);
    setPicked(new Set());
    selecting(false);
    set({ open: "" });
  }
  const groups = grouped(rows, by as Grouping, sort as keyof typeof sorts);
  const shown = upTo(groups, limit);
  const drawn = shown.reduce((n, group) => n + group.rows.length, 0);
  const all = groups.reduce((n, group) => n + group.rows.length, 0);
  // An address may name the standard format; it is in the row of its original.
  const [kind, ...name] = open.split("/");
  const chosen =
    every.find((row) => row.id === open) ??
    (open
      ? every.find((r) => kind === "canonical" && r.name === name.join("/"))
      : wide
        ? groups[0]?.rows[0]
        : undefined);
  const gaps = every.filter((row) => row.missing.length).length;
  const link = (path: string, label: string, className: string) => (
    <a
      className={className}
      href={path}
      onClick={(e) => {
        e.preventDefault();
        navigate(path);
      }}
    >
      {label}
    </a>
  );

  return (
    <div className="md">
      <header className="between md-head">
        <div>
          <h1>My data</h1>
          {found.data && every.length > 0 && (
            <p className="muted">
              {gaps > 0 &&
                `${gaps} ${gaps === 1 ? "set has" : "sets have"} missing days. `}
              {amount(found.data.bytes)} used, {amount(found.data.free)} free.
            </p>
          )}
        </div>
        <div className="row">
          <button
            type="button"
            aria-expanded={adding}
            onClick={() => add(!adding)}
          >
            Add my own files
          </button>
          {link("/get-data", "Get data", "button primary")}
        </div>
      </header>
      {adding && (
        <section className="panel md-adding" aria-label="Add my own files">
          <AddOwn added={own} cancel={() => add(false)} />
        </section>
      )}
      {results.length > 0 && (
        <Results results={results} close={() => setResults([])} />
      )}
      {found.data && (
        <Leftovers
          count={found.data.leftovers}
          bytes={found.data.leftover_bytes}
        />
      )}
      {found.isPending && <p role="status">Reading your data…</p>}
      {found.error && (
        <div role="alert">
          <p>{found.error.message}</p>
          <button type="button" onClick={() => void found.refetch()}>
            Retry
          </button>
        </div>
      )}
      {!!found.data?.unreadable.length && (
        <p role="alert">
          FinThesis cannot read its notes about{" "}
          {found.data.unreadable.slice(0, 5).join(", ")}
          {found.data.unreadable.length > 5 && " and others"}. Nothing was
          deleted.
        </p>
      )}
      {found.isSuccess && !every.length && (
        <section className="panel md-empty stack" aria-label="Nothing here yet">
          <p>
            Nothing here yet. What you download appears here, with the days you
            have.
          </p>
        </section>
      )}
      {every.length > 0 && (
        <>
          <div className="between">
            <div className="md-by" role="group" aria-label="Group by">
              {Object.entries(groupings).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={by === id}
                  onClick={() => set({ by: id === "market" ? "" : id })}
                >
                  {label}
                </button>
              ))}
            </div>
            <button
              type="button"
              aria-pressed={several}
              onClick={() => {
                setPicked(new Set());
                selecting(!several);
              }}
            >
              {several ? "Done" : "Select several"}
            </button>
          </div>
          <div className="md-filters" role="search" aria-label="Filters">
            <Typed
              type="search"
              aria-label="Search my data"
              placeholder="Search"
              value={filters.q}
              change={(q) => set({ q })}
            />
            {kinds.map(([id, label]) => {
              const options = [...offered[id]];
              // An address can hold a value that is no longer there.
              if (filters[id] && !options.some(([v]) => v === filters[id]))
                options.push([filters[id], filters[id]]);
              if (!options.length) return null;
              return (
                <select
                  key={id}
                  aria-label={label}
                  value={filters[id]}
                  onChange={(e) => set({ [id]: e.target.value })}
                >
                  <option value="">{label}</option>
                  {options.map(([value, text]) => (
                    <option key={value} value={value}>
                      {id === "project" ? displayName(text) : text}
                    </option>
                  ))}
                </select>
              );
            })}
            <label>
              Has data on
              <input
                type="date"
                value={filters.day}
                onChange={(e) => set({ day: e.target.value })}
              />
            </label>
            <select
              aria-label="Sort"
              value={sort}
              onChange={(e) =>
                set({ sort: e.target.value === "name" ? "" : e.target.value })
              }
            >
              {Object.entries(sorts).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
            {active && (
              <button
                type="button"
                onClick={() =>
                  set(Object.fromEntries(filterNames.map((n) => [n, ""])))
                }
              >
                Clear filters
              </button>
            )}
          </div>
          <div
            className={
              "md-columns" +
              (several ? " md-several" : chosen && open ? " md-chosen" : "")
            }
          >
            <div className="md-list">
              <div className="md-legend">
                <span>
                  <span>
                    <i className="md-original" />
                    Original
                  </span>
                  <span>
                    <i className="md-standard" />
                    Standard format
                  </span>
                  <span>
                    <i className="md-gap" />
                    Missing
                  </span>
                </span>
                <span>Each line runs from your first day to your last</span>
              </div>
              <p className="sr-only" role="status">
                {rows.length} of {every.length} shown
              </p>
              {shown.map((group) => (
                <section key={group.name} aria-label={group.name}>
                  <h2>
                    {by === "project" ? displayName(group.name) : group.name}
                  </h2>
                  <ul className="md-rows">
                    {group.rows.map((row) => (
                      <RowButton
                        key={row.id}
                        row={row}
                        by={by as Grouping}
                        on={
                          several ? picked.has(row.id) : row.id === chosen?.id
                        }
                        several={several}
                        pick={several ? toggle : pick}
                      />
                    ))}
                  </ul>
                </section>
              ))}
              {!rows.length && (
                <p className="panel md-empty">Nothing matches these filters.</p>
              )}
              {drawn < all && (
                <button type="button" onClick={() => setLimit(limit + SHOWN)}>
                  Show {Math.min(SHOWN, all - drawn)} more of {all - drawn}
                </button>
              )}
              <Older {...workspace} />
            </div>
            {several && (
              <aside
                className="panel md-panel md-marked"
                aria-label="Selected data"
              >
                <header>
                  <h2>{marked.length} selected</h2>
                  <p className="muted">
                    {marked.length
                      ? marked
                          .slice(0, 6)
                          .map((r) => `${r.market} ${r.kind.toLowerCase()}`)
                          .join(", ") +
                        (marked.length > 6
                          ? ` and ${marked.length - 6} more`
                          : "")
                      : "Click the sets you want."}
                  </p>
                </header>
                {marked.length < rows.length && (
                  <button
                    type="button"
                    onClick={() => setPicked(new Set(rows.map((r) => r.id)))}
                  >
                    Select all {rows.length} shown
                  </button>
                )}
                {marked.length > 0 && (
                  <MyDelete
                    key={marked.map((r) => r.id).join()}
                    rows={marked}
                    done={finished}
                    cancel={() => setPicked(new Set())}
                  />
                )}
              </aside>
            )}
            {!several && chosen && ordering?.id === chosen.id && (
              <OrderPanel
                order={ordering.order}
                workspace={workspace}
                close={() => setOrdering(undefined)}
              />
            )}
            {!several && chosen && ordering?.id !== chosen.id && (
              <aside className="panel md-panel" aria-label="Chosen data">
                <button
                  type="button"
                  className="md-back"
                  onClick={() => set({ open: "" })}
                >
                  Back to the list
                </button>
                <MyDataSet
                  key={chosen.id}
                  row={chosen}
                  free={found.data?.free ?? 0}
                  workspace={workspace}
                  order={(order) => setOrdering({ id: chosen.id, order })}
                  deleted={(found) => {
                    setResults(found);
                    if (every.length) set({ open: "" });
                  }}
                />
              </aside>
            )}
            {!several && open && !chosen && (
              <aside className="panel md-panel" aria-label="Chosen data">
                <p role="status">
                  <strong>{name.join("/")}</strong> is no longer on the list.
                </p>
              </aside>
            )}
          </div>
        </>
      )}
      {found.isSuccess && !every.length && <Older {...workspace} />}
    </div>
  );
}
