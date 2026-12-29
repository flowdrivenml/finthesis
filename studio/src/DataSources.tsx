/** One page per source: what it offers and what is already on this computer. */
import AdapterDownload from "./AdapterDownload";
import type { Workspace } from "./api";
import Library from "./Library";
import { useMyData } from "./useMyData";
import {
  acquire,
  held,
  libraries,
  sources,
  types,
  type Source,
} from "./sources";
import { size } from "./time";
import { myDataPath } from "./tools";
import "./DataSources.css";
import Alpaca from "./Alpaca";
import Databento from "./Databento";
import MoreSource from "./MoreSource";

const SHOWN = 8;

function SourcePage({
  source,
  workspace,
}: {
  source: Source;
  workspace: Workspace;
}) {
  const mine = useMyData({ source: source.id });
  const items = mine.data?.pages[0].items ?? [];
  const owned = new Set(
    items.flatMap((item) =>
      held({
        data_type: item.type,
        instrument_type: item.name.includes("option") ? "option" : null,
      }),
    ),
  );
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
            {source.data.map(({ type, status, via }) => (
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
                        via
                          ? `/data-sources/${source.id}/${type}`
                          : `/markets?tab=instruments&exchange=${source.id}&${acquire[type]}`,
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
          <h2>What you have from here</h2>
          {mine.isPending && <p role="status">Reading your datasets…</p>}
          {mine.error && (
            <>
              <p role="alert">{mine.error.message}</p>
              <button type="button" onClick={() => void mine.refetch()}>
                Retry
              </button>
            </>
          )}
          {mine.isSuccess && !items.length && (
            <p className="muted">
              Nothing from {source.name} yet.
              {source.data.some((d) => d.status === "works") &&
                " Choose Get data to start."}
            </p>
          )}
          <ul className="ds-mine">
            {items.slice(0, SHOWN).map((item) => (
              <li key={item.kind + item.name}>
                <a
                  href={myDataPath({ open: item.kind + "/" + item.name })}
                  onClick={(e) => {
                    e.preventDefault();
                    navigate(myDataPath({ open: item.kind + "/" + item.name }));
                  }}
                >
                  {item.name}
                </a>
                <small className="muted">{size(item.bytes)}</small>
              </li>
            ))}
          </ul>
          {items.length > 0 && (
            <button
              type="button"
              onClick={() => navigate(myDataPath({ source: source.id }))}
            >
              Open in My data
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
  if (id === "alpaca") return <Alpaca {...workspace} />;
  const type = location.pathname.split("/")[3];
  if (
    sources
      .find((s) => s.id === id)
      ?.data.some((d) => d.type === type && d.via === "adapter")
  )
    return (
      <AdapterDownload
        {...workspace}
        key={location.pathname}
        choice={`${id}/${type}`}
      />
    );
  if (id === "databento") return <Databento {...workspace} />;
  const source = sources.find((s) => s.id === id);
  if (source?.data.some((d) => d.via === "get-data"))
    return (
      <MoreSource {...workspace} id={source.id} website={source.website} />
    );
  if (source) return <SourcePage source={source} workspace={workspace} />;
  return (
    <div className="stack ds-page">
      <h1>Data sources</h1>
      {id && <p role="alert">There is no source at this address.</p>}
      <ul className="ds-index panel">
        {[
          ...sources,
          ...libraries.map((l) => ({ ...l, about: "" })),
          {
            id: "alpaca",
            name: "Alpaca",
            about: "US stock and ETF bars, with your own key",
            tag: "Free account",
          },
        ].map((s) => (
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
        ))}
      </ul>
    </div>
  );
}
