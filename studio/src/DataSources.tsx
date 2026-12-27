/** One page per source: what it offers and what is already on this computer. */
import { useQueries, useQuery } from "@tanstack/react-query";
import { api, type Workspace } from "./api";
import { Handoff } from "./Handoff";
import Library from "./Library";
import type { components } from "./schema";
import {
  acquire,
  held,
  libraries,
  sources,
  types,
  type Source,
} from "./sources";
import "./DataSources.css";

type Schema = components["schemas"];
type Row = Schema["Row"];

const STAGES = ["Merged", "Converted", "Normalized", "Raw"] as const;
const SHOWN = 8;

const label = (row: Row) =>
  [row.exchange, row.symbol, row.data_type ?? row.stage]
    .filter(Boolean)
    .join("/")
    .toLowerCase();

function AddToNotebook({ row, workspace }: { row: Row; workspace: Workspace }) {
  const detail = useQuery({
    queryKey: ["datasets", "detail", row.key],
    queryFn: ({ signal }) =>
      api<Schema["Detail"]>("/datasets/" + row.key, signal),
  });
  const stream = detail.data?.streams?.[0];
  if (detail.isPending) return <p role="status">Checking…</p>;
  if (!stream)
    return (
      <p className="muted">
        {detail.data?.reason ?? "Not ready for a notebook."}
      </p>
    );
  return (
    <Handoff
      workspace={workspace}
      label="Add to notebook"
      selection={{
        key: row.key,
        stream: stream.key,
        time_field: "event_timestamp_ns",
        start: null,
        end: null,
      }}
      row={detail.data!.row}
      stream={stream}
      streams={detail.data!.streams!}
    />
  );
}

function SourcePage({
  source,
  workspace,
}: {
  source: Source;
  workspace: Workspace;
}) {
  const stages = useQueries({
    queries: STAGES.map((stage) => ({
      // The exchange filter works on one page of rows, so search narrows the
      // pages to this exchange first.
      queryKey: ["datasets", "source", source.id, stage],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        api<Schema["Page"]>(
          "/datasets?" +
            new URLSearchParams({
              stage,
              exchange: source.id,
              search: source.id,
            }),
          signal,
        ),
    })),
  });
  const loading = stages.some((q) => q.isPending);
  const failed = stages.find((q) => q.error)?.error;
  const rows = stages.flatMap((q) => q.data?.rows ?? []);
  const more = stages.some((q) => q.data?.more);
  const owned = new Set(rows.flatMap(held));
  const { navigate } = workspace;
  return (
    <div className="stack ds-page">
      <div className="between ds-head">
        <div>
          <h1>{source.name}</h1>
          <p className="muted">{source.about}</p>
        </div>
        <a
          className="button"
          href={source.website}
          target="_blank"
          rel="noreferrer"
        >
          Visit {source.name}
        </a>
      </div>
      <div className="ds-columns">
        <section className="panel" aria-label="Available data">
          <h2>What you can get</h2>
          <ul>
            {source.data.map(({ type, status }) => (
              <li key={type}>
                <div>
                  <strong>{types[type].name}</strong>
                  <span className="muted">{types[type].about}</span>
                </div>
                {status === "works" ? (
                  <button
                    type="button"
                    aria-label={
                      (owned.has(type) ? "Get more " : "Get data: ") +
                      types[type].name
                    }
                    onClick={() =>
                      navigate(
                        `/markets?tab=instruments&exchange=${source.id}&${acquire[type]}`,
                      )
                    }
                  >
                    {owned.has(type) ? "Get more" : "Get data"}
                  </button>
                ) : (
                  <span className="muted ds-later">Coming later</span>
                )}
              </li>
            ))}
          </ul>
          {source.ccxt && (
            <p className="ds-also">
              Direct data is saved and checked. CCXT is for a quick look.{" "}
              <a
                href={`/data-sources/ccxt?exchange=${source.ccxt.id}`}
                onClick={(e) => {
                  e.preventDefault();
                  navigate(`/data-sources/ccxt?exchange=${source.ccxt!.id}`);
                }}
              >
                Also available through CCXT
              </a>
            </p>
          )}
        </section>
        <aside className="panel pad stack" aria-label="My data">
          <h2>On your computer</h2>
          {loading && <p role="status">Reading your datasets…</p>}
          {failed && (
            <>
              <p role="alert">{failed.message}</p>
              <button
                type="button"
                onClick={() => stages.forEach((q) => void q.refetch())}
              >
                Retry
              </button>
            </>
          )}
          {!loading && !failed && !rows.length && (
            <p className="muted">
              Nothing from {source.name} yet.
              {source.data.some((d) => d.status === "works") &&
                " Choose Get data to start."}
            </p>
          )}
          {rows.slice(0, SHOWN).map((row) => (
            <div className="ds-own" key={row.key}>
              <a
                href={`/datasets/${row.stage}/${row.key}`}
                onClick={(e) => {
                  e.preventDefault();
                  navigate(`/datasets/${row.stage}/${row.key}`);
                }}
              >
                <code>{label(row)}</code>
              </a>
              <small className="muted">
                {row.stage} · {row.state}
              </small>
              {row.stage !== "Raw" && (
                <AddToNotebook row={row} workspace={workspace} />
              )}
            </div>
          ))}
          {(rows.length > SHOWN || more) && (
            <button type="button" onClick={() => navigate("/datasets")}>
              See all in Datasets
            </button>
          )}
        </aside>
      </div>
      <p className="muted">
        All data belongs to {source.name}. {source.terms}
      </p>
    </div>
  );
}

export default function DataSources(workspace: Workspace) {
  const id = location.pathname.split("/")[2] ?? "";
  const library = libraries.find((l) => l.id === id);
  if (library) return <Library {...workspace} library={library.id} />;
  const source = sources.find((s) => s.id === id);
  if (source) return <SourcePage source={source} workspace={workspace} />;
  return (
    <div className="stack ds-page">
      <h1>Data sources</h1>
      {id && <p role="alert">There is no source at this address.</p>}
      <ul className="ds-index panel">
        {[...sources, ...libraries.map((l) => ({ ...l, about: "" }))].map(
          (s) => (
            <li key={s.id}>
              <a
                href={"/data-sources/" + s.id}
                onClick={(e) => {
                  e.preventDefault();
                  workspace.navigate("/data-sources/" + s.id);
                }}
              >
                {s.name}
              </a>
              <span className="muted">{s.about}</span>
              <small className="muted">{s.tag}</small>
            </li>
          ),
        )}
      </ul>
    </div>
  );
}
