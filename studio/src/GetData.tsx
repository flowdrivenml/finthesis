/** One page to get data: the kind first, then what, when and from where. */
import { lazy, useEffect, useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { projectTitle } from "./names";
import type { components } from "./schema";
import { AllOpenbb, TopicPanel, type Topic } from "./GetTopic";
import Typed from "./Typed";
import "./GetData.css";

const DataSources = lazy(() => import("./DataSources"));

type Catalogue = components["schemas"]["GetCatalogue"];
type Kind = components["schemas"]["DataKind"];
type Instrument = components["schemas"]["GetInstrument"];
type Job = components["schemas"]["GetJob"];
type Target = Instrument["targets"][string];
type Type = Target["type"];

const REMEMBERED = "get-data";
const day = (back: number) =>
  new Date(Date.now() - back * 86_400_000).toISOString().slice(0, 10);
const firstOfMonth = (date: string) => date.slice(0, 8) + "01";

function quick() {
  const lastDay = new Date(firstOfMonth(day(0)) + "T00:00:00Z");
  lastDay.setUTCDate(0);
  const end = lastDay.toISOString().slice(0, 10);
  return [
    { name: "Yesterday", from: day(1), to: day(1) },
    { name: "Last 7 days", from: day(7), to: day(1) },
    { name: "Last month", from: firstOfMonth(end), to: end },
  ];
}

type Then = {
  then: "notebook" | "download";
  project: string;
  editor: "marimo" | "jupyter";
};
function remembered(): Then {
  const usual: Then = { then: "notebook", project: "", editor: "marimo" };
  try {
    return { ...usual, ...JSON.parse(localStorage[REMEMBERED] ?? "{}") };
  } catch {
    return usual;
  }
}

/** Which markets of this kind there are, and where. */
function close(kind: Catalogue["kinds"][number]) {
  const names = {
    spot: "spot",
    perpetual: "perpetual",
    future: "dated",
    stock: "US stock",
  };
  const types = ["spot", "perpetual", "future", "stock"] as const;
  const found = types.flatMap((type) => {
    const sources = kind.sources
      .filter((source) => source[type] && !source.adapter && !source.page)
      .map((source) => source.name);
    return sources.length
      ? [`${sources.join(", ")} for ${names[type]} markets`]
      : [];
  });
  return found.length ? `There is data from ${found.join("; ")}.` : "";
}

export default function GetData(workspace: Workspace) {
  return location.pathname.startsWith("/data-sources/") ? (
    <DataSources {...workspace} />
  ) : (
    <Page {...workspace} />
  );
}

/** Fetched here for an instrument chosen above, not on a page of its own. */
const picks = (source: Kind["sources"][number]) => !source.page;

/** The exchange's own name, typed when the list cannot help. */
type Own = { symbol: string; type: "spot" | "perpetual" | "stock" };

function ownTarget(source: string, { symbol, type }: Own): Target {
  const typed = symbol.trim();
  return {
    source: source as Target["source"],
    type,
    category: type === "perpetual" ? "linear" : type,
    // Alpaca writes BRK.B for what lists call BRK-B.
    symbol: type === "stock" ? typed.toUpperCase().replaceAll("-", ".") : typed,
  };
}

function Page(workspace: Workspace) {
  const { navigate, projects, project } = workspace;
  const params = new URLSearchParams(location.search);
  const kindId = params.get("kind") ?? "trades";
  const chosen = (params.get("i") ?? "").split(",").filter(Boolean);
  const from = params.get("from") ?? day(1);
  const to = params.get("to") ?? from;
  const [search, setSearch] = useState("");
  const [own, setOwn] = useState<Own>({ symbol: "", type: "spot" });
  const [also, setAlso] = useState<string[]>([]);
  const [then, setThen] = useState(remembered);
  const client = useQueryClient();

  function set(changes: Record<string, string>) {
    const next = new URLSearchParams(location.search);
    for (const [name, value] of Object.entries(changes))
      if (value) next.set(name, value);
      else next.delete(name);
    navigate("/get-data" + (next.size ? "?" + next : ""));
  }
  function remember(changes: Partial<Then>) {
    const next = { ...then, ...changes };
    setThen(next);
    localStorage[REMEMBERED] = JSON.stringify(next);
  }

  const offered = useQuery({
    queryKey: ["get-data"],
    queryFn: ({ signal }) => api<Catalogue>("/get-data", signal),
    staleTime: Infinity,
  });
  const adapters = useQuery({
    queryKey: ["adapters-program"],
    queryFn: ({ signal }) =>
      api<{ ready: boolean }>("/adapters/program", signal),
  });
  const interval = params.get("every") ?? "1m";
  const adjustment = params.get("prices") === "split" ? "split" : "raw";
  const alpaca = useQuery({
    queryKey: ["alpaca"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["AlpacaState"]>("/alpaca", signal),
    enabled: kindId === "bars",
  });
  const found = useQuery({
    queryKey: ["get-data-instruments", kindId, search, chosen.join(",")],
    queryFn: ({ signal }) =>
      api<Instrument[]>(
        "/get-data/instruments?" +
          new URLSearchParams({
            search,
            id: chosen.join(","),
            kind: kindId,
          }),
        signal,
      ),
    placeholderData: keepPreviousData,
  });
  const queue = useQuery({
    queryKey: ["get-data-queue"],
    queryFn: ({ signal }) => api<{ jobs: Job[] }>("/get-data/queue", signal),
    refetchInterval: (query) =>
      query.state.data?.jobs.some((job) =>
        ["queued", "running"].includes(job.state ?? ""),
      )
        ? 1000
        : false,
  });
  const jobs = queue.data?.jobs ?? [];
  const finished = jobs.filter((job) => job.state === "done").length;
  useEffect(() => {
    if (finished) void client.invalidateQueries({ queryKey: ["my-data"] });
  }, [finished, client]);
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["get-data-queue"] });
  const start = useMutation({
    mutationFn: (body: unknown) => post<Job>("/get-data/queue", body),
    onSuccess: refresh,
  });
  const act = useMutation({
    mutationFn: (path: string) => post("/get-data/queue/" + path),
    onSettled: refresh,
  });
  // What was ticked or refused for one kind does not follow to the next.
  function choose(kind: string) {
    setAlso([]);
    start.reset();
    set({ kind });
  }

  const kinds = offered.data?.kinds ?? [];
  const kind = kinds.find((item) => item.id === kindId) ?? kinds[0];
  const picked = (found.data ?? []).filter((item) => chosen.includes(item.id));
  const others = (found.data ?? []).filter((item) => !chosen.includes(item.id));
  const typing = !!own.symbol.trim() && !picked.length;
  const inProject = then.project || project || projects[0]?.id || "";

  /** The chosen instruments this source has of this kind, and the others. */
  function at(source: string, wanted: Kind) {
    const has = wanted.sources.find((item) => item.id === source);
    if (!has) return { targets: [] as Target[], missing: [] as string[] };
    if (typing) {
      const target = ownTarget(source, own);
      return {
        targets: has[target.type as Type] ? [target] : [],
        missing: has[target.type as Type] ? [] : [own.symbol],
      };
    }
    const targets: Target[] = [];
    const missing: string[] = [];
    for (const item of picked) {
      const target = item.targets[source];
      // Option trades are per coin, so any instrument of the coin will do.
      const fits =
        target && (wanted.id === "option-trades" || has[target.type as Type]);
      if (fits) targets.push(target);
      else missing.push(item.label);
    }
    return { targets, missing };
  }

  const extra = kinds.filter(
    (item) =>
      item.id !== kind?.id &&
      item.sources.some((source) => at(source.id, item).targets.length),
  );

  function get(source: string, targets: Target[], oneDay: boolean) {
    if (!kind) return;
    start.mutate({
      source,
      targets,
      kinds: [
        kind.id,
        ...also.filter((id) => extra.some((item) => item.id === id)),
      ],
      first: from,
      last: to,
      interval,
      adjustment,
      one_day: oneDay,
      then: then.then,
      project: then.then === "notebook" ? inProject : null,
      editor: then.editor,
    });
  }

  if (offered.error)
    return (
      <p role="alert" className="panel">
        {offered.error.message}
      </p>
    );
  if (!kind) return <p role="status">Opening Get data…</p>;

  const topics: Topic[] = offered.data?.topics ?? [];
  const topic = topics.find((item) => item.id === kindId);
  const every = kindId === "all-openbb";
  const groups = [...new Set([...kinds, ...topics].map((item) => item.group))];
  const current = topic?.id ?? (every ? "all-openbb" : kind.id);
  const nobody = !picked.length && !typing;
  return (
    <>
      <header className="gd-head">
        <h1>Get data</h1>
        <p className="muted">
          The source&apos;s own files, kept unchanged on this computer.
        </p>
        <a
          href="/data-sources/mine"
          onClick={(e) => {
            e.preventDefault();
            navigate("/data-sources/mine");
          }}
        >
          My data
        </a>
      </header>
      <div className="gd">
        <nav className="gd-kinds panel" aria-label="Kind of data">
          {groups.map((group) => (
            <div key={group} role="group" aria-label={group}>
              <div className="eyebrow">{group}</div>
              {[...kinds, ...topics]
                .filter((item) => item.group === group)
                .map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    aria-pressed={item.id === current}
                    onClick={() => choose(item.id)}
                  >
                    <span>{item.name}</span>
                    {item.tag && <small>{item.tag}</small>}
                  </button>
                ))}
            </div>
          ))}
          <div role="group" aria-label="Everything else">
            <button
              type="button"
              aria-pressed={every}
              onClick={() => choose("all-openbb")}
            >
              <span>All OpenBB data</span>
            </button>
          </div>
        </nav>
        <div className="gd-main">
          {topic ? (
            <TopicPanel key={topic.id} topic={topic} workspace={workspace} />
          ) : every ? (
            <AllOpenbb workspace={workspace} />
          ) : (
            <>
              <section className="panel gd-what" aria-label="What and when">
                <p className="muted">{kind.about}</p>
                {kind.sources.some(picks) && (
                  <div className="gd-field">
                    <span id="gd-instruments">Instruments</span>
                    <div>
                      {!!picked.length && (
                        <ul
                          className="gd-chosen"
                          aria-label="Chosen instruments"
                        >
                          {picked.map((item) => (
                            <li key={item.id}>
                              {item.label}
                              <button
                                type="button"
                                aria-label={"Remove " + item.label}
                                onClick={() =>
                                  set({
                                    i: chosen
                                      .filter((id) => id !== item.id)
                                      .join(","),
                                  })
                                }
                              >
                                <X aria-hidden />
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                      <Typed
                        type="search"
                        aria-labelledby="gd-instruments"
                        placeholder="Search, for example BTC/USDT perpetual"
                        value={search}
                        change={setSearch}
                      />
                      {!!search.trim() && (
                        <ul
                          className="gd-found"
                          aria-label="Matching instruments"
                        >
                          {others.map((item) => (
                            <li key={item.id}>
                              <button
                                type="button"
                                onClick={() => {
                                  set({ i: [...chosen, item.id].join(",") });
                                  setSearch("");
                                }}
                              >
                                <span>{item.label}</span>
                                <small>
                                  {Object.keys(item.targets).length} sources
                                </small>
                              </button>
                            </li>
                          ))}
                          {found.isSuccess &&
                            !found.isPlaceholderData &&
                            !others.length && (
                              <li className="muted">
                                Nothing in your Instruments list matches.
                              </li>
                            )}
                        </ul>
                      )}
                      {found.isSuccess && !picked.length && (
                        <details className="gd-own">
                          <summary>Not in the list?</summary>
                          <p className="muted">
                            <a
                              href="/instruments"
                              onClick={(e) => {
                                e.preventDefault();
                                navigate("/instruments");
                              }}
                            >
                              Get the list on Instruments
                            </a>
                            , or type the exchange&apos;s own symbol.
                          </p>
                          <div className="row">
                            <input
                              aria-label="The exchange's own symbol"
                              placeholder="BTCUSDT"
                              value={own.symbol}
                              onChange={(e) =>
                                setOwn({ ...own, symbol: e.target.value })
                              }
                            />
                            <select
                              aria-label="Type of the typed symbol"
                              value={own.type}
                              onChange={(e) =>
                                setOwn({
                                  ...own,
                                  type: e.target.value as Own["type"],
                                })
                              }
                            >
                              <option value="spot">Spot</option>
                              <option value="perpetual">Perpetual</option>
                              {kind.id === "bars" && (
                                <option value="stock">US stock or ETF</option>
                              )}
                            </select>
                          </div>
                        </details>
                      )}
                    </div>
                  </div>
                )}
                <div className="gd-field">
                  <span>Days</span>
                  <div className="row">
                    <label>
                      From
                      <input
                        type="date"
                        value={from}
                        max={day(1)}
                        onChange={(e) =>
                          e.target.value &&
                          set({
                            from: e.target.value,
                            to: e.target.value > to ? e.target.value : to,
                          })
                        }
                      />
                    </label>
                    <label>
                      To
                      <input
                        type="date"
                        value={to}
                        min={from}
                        max={day(1)}
                        onChange={(e) =>
                          e.target.value && set({ from, to: e.target.value })
                        }
                      />
                    </label>
                    <div
                      className="row"
                      role="group"
                      aria-label="Quick choices"
                    >
                      {quick().map((item) => (
                        <button
                          key={item.name}
                          type="button"
                          aria-pressed={from === item.from && to === item.to}
                          onClick={() => set({ from: item.from, to: item.to })}
                        >
                          {item.name}
                        </button>
                      ))}
                    </div>
                    <small className="muted">Whole days, UTC</small>
                  </div>
                </div>
                {["bars", "mark-index"].includes(kind.id) && (
                  <div className="gd-field">
                    <span id="gd-every">Every</span>
                    <div className="row">
                      <select
                        aria-labelledby="gd-every"
                        value={interval}
                        onChange={(e) => set({ every: e.target.value })}
                      >
                        {["1m", "5m", "15m", "1h", "4h", "1d"].map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </div>
                  </div>
                )}
                {at("alpaca", kind).targets.length > 0 && (
                  <div className="gd-field">
                    <span id="gd-prices">Prices</span>
                    <div className="row">
                      <select
                        aria-labelledby="gd-prices"
                        value={adjustment}
                        onChange={(e) =>
                          set({
                            prices: e.target.value === "split" ? "split" : "",
                          })
                        }
                      >
                        <option value="raw">As traded</option>
                        <option value="split">Adjusted for splits</option>
                      </select>
                    </div>
                  </div>
                )}
                {!!extra.length && (
                  <div className="gd-field">
                    <span>Also get</span>
                    <div className="row">
                      {extra.map((item) => (
                        <label key={item.id}>
                          <input
                            type="checkbox"
                            checked={also.includes(item.id)}
                            onChange={(e) =>
                              setAlso(
                                e.target.checked
                                  ? [...also, item.id]
                                  : also.filter((id) => id !== item.id),
                              )
                            }
                          />
                          {item.name}
                        </label>
                      ))}
                    </div>
                  </div>
                )}
                <div className="gd-field">
                  <span>Then</span>
                  <div className="row">
                    {(
                      [
                        ["notebook", "Use in a notebook"],
                        ["download", "Just download"],
                      ] as const
                    ).map(([value, label]) => (
                      <label key={value}>
                        <input
                          type="radio"
                          name="then"
                          checked={then.then === value}
                          onChange={() => remember({ then: value })}
                        />
                        {label}
                      </label>
                    ))}
                    {then.then === "notebook" &&
                      (projects.length ? (
                        <>
                          <select
                            aria-label="Project"
                            value={inProject}
                            onChange={(e) =>
                              remember({ project: e.target.value })
                            }
                          >
                            {projects.map((item) => (
                              <option key={item.id} value={item.id}>
                                {projectTitle(item, projects)}
                              </option>
                            ))}
                          </select>
                          <select
                            aria-label="Notebook type"
                            value={then.editor}
                            onChange={(e) =>
                              remember({
                                editor: e.target.value as Then["editor"],
                              })
                            }
                          >
                            <option value="marimo">Marimo</option>
                            <option value="jupyter">Jupyter</option>
                          </select>
                        </>
                      ) : (
                        <span className="muted">
                          You have no project yet. Create one, or choose Just
                          download.
                        </span>
                      ))}
                  </div>
                </div>
                {then.then === "notebook" && !!projects.length && (
                  <p className="muted">
                    <small>
                      New data belongs to this project. If you delete the
                      project, FinThesis asks whether to delete the data too.
                    </small>
                  </p>
                )}
              </section>

              <section className="panel" aria-label="Sources">
                {nobody && !kind.own_files && kind.sources.some(picks) && (
                  <p className="muted">Choose an instrument to get its data.</p>
                )}
                {!nobody &&
                  !kind.own_files &&
                  kind.sources.some(picks) &&
                  kind.sources.every((s) => !at(s.id, kind).targets.length) && (
                    <p>
                      No source here has {kind.name.toLowerCase()} for{" "}
                      {typing
                        ? own.symbol
                        : picked.map((i) => i.label).join(", ")}
                      . {close(kind)}
                    </p>
                  )}
                <ul className="gd-sources">
                  {kind.sources.map((source) => {
                    if (source.page)
                      return (
                        <li key={source.id} aria-label={source.name}>
                          <div>
                            <strong>{source.name}</strong>
                            <span className="muted">
                              {source.spot ??
                                source.perpetual ??
                                source.option ??
                                source.stock}
                              {source.detail && `, ${source.detail}`}
                            </span>
                            <span className="gd-price">{source.price}</span>
                            {source.note && <small>{source.note}</small>}
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              navigate(
                                `/data-sources/${source.id}?` +
                                  new URLSearchParams({
                                    data: kind.id,
                                    from,
                                    to,
                                  }),
                              )
                            }
                          >
                            Choose markets
                          </button>
                        </li>
                      );
                    if (source.adapter)
                      return adapters.data?.ready ? (
                        <li key={source.id} aria-label={source.name}>
                          <div>
                            <strong>{source.name}</strong>
                            <span className="muted">
                              Through finthesis-adapters
                            </span>
                            <span className="gd-price">Free</span>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              navigate(
                                `/data-sources/${source.id}/${source.adapter}`,
                              )
                            }
                          >
                            Open
                          </button>
                        </li>
                      ) : null;
                    if (
                      source.intervals?.length &&
                      !source.intervals.includes(interval)
                    )
                      return (
                        <li key={source.id} aria-label={source.name}>
                          <div>
                            <strong>{source.name}</strong>
                            <span className="muted">
                              Only {source.intervals.join(", ")} bars.
                            </span>
                          </div>
                        </li>
                      );
                    const { targets, missing } = at(source.id, kind);
                    const types = [
                      ...new Set(targets.map((t) => t.type as Type)),
                    ] as const;
                    const since = (
                      kind.id === "option-trades"
                        ? [source.option]
                        : types.length
                          ? types.map((type) => source[type])
                          : [source.spot, source.perpetual, source.option]
                    ).find(Boolean);
                    const families = targets.some(
                      (t) => source.id === "okx" && t.type !== "spot",
                    );
                    return (
                      <li key={source.id} aria-label={source.name}>
                        <div>
                          <strong>{source.name}</strong>
                          <span className="muted">
                            {since}
                            {source.detail && `, ${source.detail}`}
                          </span>
                          <span className="gd-price">{source.price}</span>
                          {source.note && <small>{source.note}</small>}
                          {families && (
                            <small>
                              {kind.id === "option-trades"
                                ? "One file holds every option on the coin."
                                : "OKX gives files by family, such as BTC-USDT. A file can hold more than the chosen instrument; the notebook keeps only that one."}
                            </small>
                          )}
                          {!!missing.length && !!targets.length && (
                            <small>Not here: {missing.join(", ")}.</small>
                          )}
                          {!!targets.length &&
                            extra
                              .filter(
                                (item) =>
                                  also.includes(item.id) &&
                                  !at(source.id, item).targets.length,
                              )
                              .map((item) => (
                                <small key={item.id}>
                                  No {item.name.toLowerCase()} here.
                                </small>
                              ))}
                          {!targets.length && !nobody && (
                            <small>Not listed here.</small>
                          )}
                        </div>
                        <div className="row">
                          {source.id === "alpaca" &&
                            alpaca.data &&
                            !alpaca.data.connected && (
                              <button
                                type="button"
                                onClick={() => navigate("/data-sources/alpaca")}
                              >
                                Add your key
                              </button>
                            )}
                          {kind.try_day && (
                            <button
                              type="button"
                              disabled={!targets.length}
                              onClick={() => get(source.id, targets, true)}
                            >
                              Try one day
                            </button>
                          )}
                          <button
                            type="button"
                            className="primary"
                            disabled={
                              !targets.length ||
                              start.isPending ||
                              (source.id === "alpaca" &&
                                !alpaca.data?.connected) ||
                              (then.then === "notebook" && !inProject)
                            }
                            onClick={() => get(source.id, targets, false)}
                          >
                            Get
                          </button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
                {kind.own_files && (
                  <p>
                    No exchange here publishes these files.{" "}
                    <a
                      href="/add-data"
                      onClick={(e) => {
                        e.preventDefault();
                        navigate("/add-data");
                      }}
                    >
                      Add your own files
                    </a>
                    .
                  </p>
                )}
                <p className="muted">
                  <small>Dates checked {offered.data?.checked}.</small>
                </p>
                {start.error && <p role="alert">{start.error.message}</p>}
              </section>
            </>
          )}

          {!!jobs.length && (
            <section className="panel" aria-label="Downloads">
              <h2>Downloads</h2>
              {act.error && <p role="alert">{act.error.message}</p>}
              <ul className="gd-jobs">
                {[...jobs].reverse().map((job) => (
                  <Line
                    key={job.id}
                    job={job}
                    kinds={kinds}
                    act={(path) => act.mutate(job.id + "/" + path)}
                    navigate={navigate}
                  />
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </>
  );
}

const gigabytes = (bytes: number) =>
  bytes >= 1e9
    ? (bytes / 1e9).toFixed(1) + " GB"
    : bytes >= 1e6
      ? (bytes / 1e6).toFixed(1) + " MB"
      : Math.ceil(bytes / 1e3) + " KB";

export function Line({
  job,
  kinds,
  act,
  navigate,
}: {
  job: Job;
  kinds: Kind[];
  act: (path: string) => void;
  navigate: (path: string) => void;
}) {
  const names = [...new Set(job.parts.map((part) => part.kind))]
    .map((id) => kinds.find((kind) => kind.id === id)?.name ?? id)
    .join(", ");
  const symbols = [...new Set(job.parts.map((part) => part.target.symbol))];
  const source =
    kinds.flatMap((kind) => kind.sources).find((s) => s.id === job.source)
      ?.name ?? job.source;
  const title = `${source} ${symbols.join(", ")} · ${names} · ${job.first}${
    job.one_day ? " (one day)" : job.last === job.first ? "" : " to " + job.last
  }`;
  const running = job.state === "running";
  const link = (path: string, label: string) => (
    <a
      className="button"
      href={path}
      onClick={(e) => {
        e.preventDefault();
        navigate(path);
      }}
    >
      {label}
    </a>
  );
  const opened = job.parts.find((part) => part.state === "done")?.dataset;
  return (
    <li aria-label={title}>
      <div>
        <strong>{title}</strong>
        <span role="status">
          {running
            ? `Getting ${job.done} of ${job.files || "?"} files · ${gigabytes(job.bytes ?? 0)}`
            : job.state === "queued"
              ? "Waiting for the download before it."
              : job.state === "confirm" && !job.message
                ? `This is ${job.size ? gigabytes(job.size) : "of unknown size"}. ${gigabytes(job.free ?? 0)} are free on this computer.`
                : job.message}
        </span>
        {running && (
          <progress
            max={job.files || undefined}
            value={job.done || undefined}
          />
        )}
      </div>
      <div className="row">
        {(running || job.state === "queued") && (
          <button type="button" onClick={() => act("stop")}>
            Stop
          </button>
        )}
        {job.state === "confirm" && (
          <button
            type="button"
            className="primary"
            onClick={() => act("continue?confirmed=true")}
          >
            {job.message ? "Yes, go on and charge me" : "Download anyway"}
          </button>
        )}
        {(job.state === "stopped" || job.state === "failed") && (
          <button type="button" onClick={() => act("continue")}>
            Continue
          </button>
        )}
        {job.notebook &&
          link(
            `/notebooks/${job.project}?show=${encodeURIComponent("notebooks/" + job.notebook)}`,
            "Open notebook",
          )}
        {opened && link("/data-sources/mine", "Open")}
        {!running && job.state !== "queued" && (
          <button type="button" onClick={() => act("dismiss")}>
            {job.state === "confirm" ? "Cancel" : "Clear"}
          </button>
        )}
      </div>
    </li>
  );
}
