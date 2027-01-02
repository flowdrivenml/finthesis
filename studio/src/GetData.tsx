/** One page to get data: the kind first, then what, when and from where. */
import { connectPath } from "./connect";
import { Fragment, lazy, useState } from "react";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { Line, useDownloads, type Job } from "./downloads";
import { projectTitle } from "./names";
import type { components } from "./schema";
import { AllOpenbb, TopicPanel, type Topic } from "./GetTopic";
import {
  NeedsProgram,
  formatNames,
  useProgram,
  type Format,
} from "./StandardFormat";
import StandardTable, { useStandard } from "./StandardTable";
import { useThen, type Then } from "./then";
import Typed from "./Typed";
import { InsideOf } from "./WhatsInside";
import "./GetData.css";

const DataSources = lazy(() => import("./DataSources"));

type Catalogue = components["schemas"]["GetCatalogue"];
type Kind = components["schemas"]["DataKind"];
type Instrument = components["schemas"]["GetInstrument"];
type Target = Instrument["targets"][string];
type Type = Target["type"];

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

// What Alpaca has for a US stock or ETF.
const STOCK_KINDS = ["bars", "trades", "quotes"];
const typesOf = ["spot", "perpetual", "future", "option", "stock"] as const;
/** The coin that all of them have, or none. */
const same = (names: (string | null | undefined)[]) =>
  new Set(names).size === 1 ? (names[0] ?? undefined) : undefined;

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
    <Tabs {...workspace} />
  );
}

/** The two tabs. Every older address is one of Choose data. */
function Tabs(workspace: Workspace) {
  const standard =
    new URLSearchParams(location.search).get("tab") === "standard";
  const tabs = [
    ["Choose data", "/get-data", !standard],
    ["Standard format", "/get-data?tab=standard", standard],
  ] as const;
  return (
    <>
      <header className="gd-head">
        <h1>Get data</h1>
        <p className="muted">
          The source&apos;s own files, kept unchanged on this computer.
        </p>
        <a
          href="/my-data"
          onClick={(e) => {
            e.preventDefault();
            workspace.navigate("/my-data");
          }}
        >
          My data
        </a>
      </header>
      <nav className="gd-tabs" aria-label="Get data">
        {tabs.map(([name, path, here]) => (
          <a
            key={name}
            href={path}
            aria-current={here ? "page" : undefined}
            onClick={(e) => {
              e.preventDefault();
              if (!here) workspace.navigate(path);
            }}
          >
            {name}
          </a>
        ))}
      </nav>
      {standard ? <StandardTable {...workspace} /> : <Page {...workspace} />}
    </>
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
  const also = (params.get("also") ?? "").split(",").filter(Boolean);
  const setAlso = (kinds: string[]) => set({ also: kinds.join(",") });
  const [then, remember] = useThen();

  function set(changes: Record<string, string>) {
    const next = new URLSearchParams(location.search);
    for (const [name, value] of Object.entries(changes))
      if (value) next.set(name, value);
      else next.delete(name);
    navigate("/get-data" + (next.size ? "?" + next : ""));
  }

  const offered = useQuery({
    queryKey: ["get-data"],
    queryFn: ({ signal }) => api<Catalogue>("/get-data", signal),
    staleTime: Infinity,
  });
  const adapters = useProgram();
  // Chosen in the Standard format tab: this source alone, and its size first.
  const only = params.get("at") ?? "";
  const standard = useStandard();
  const ready = (source: string) =>
    standard.data?.rows
      .find((row) => row.id === kindId)
      ?.cells.some((cell) => cell.source === source && cell.state === "ready");
  const needs = standard.data?.rows
    .find((row) => row.id === kindId)
    ?.cells.some((cell) => cell.state === "program");
  const interval = params.get("every") ?? "1m";
  const adjustment = params.get("prices") === "split" ? "split" : "raw";
  const alpaca = useQuery({
    queryKey: ["alpaca"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["AlpacaState"]>("/alpaca", signal),
    enabled: STOCK_KINDS.includes(kindId),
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
  const { jobs, act, refresh } = useDownloads();
  const start = useMutation({
    mutationFn: (body: unknown) => post<Job>("/get-data/queue", body),
    onSuccess: refresh,
  });
  // What was ticked or refused for one kind does not follow to the next.
  function choose(kind: string) {
    start.reset();
    set({ kind, also: "", at: "" });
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

  // The sources whose original finthesis-adapters can convert.
  const makers = kind?.sources.filter((source) =>
    adapters.data?.converts?.some(
      (one) => one.source === source.id && one.data === kind.id,
    ),
  );
  const both = !!makers?.length && then.format === "standard";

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
      standard: both,
      ask: !!only,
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
  const parts = [
    { name: "For trading programs", items: kinds },
    { name: "For research", items: topics },
  ].map((part) => ({
    ...part,
    groups: [...new Set(part.items.map((item) => item.group))],
  }));
  const alone = kind.sources.filter((source) => source.id === only);
  const sources = alone.length ? alone : kind.sources;
  const current = topic?.id ?? (every ? "all-openbb" : kind.id);
  const nobody = !picked.length && !typing;
  return (
    <>
      <div className="gd">
        <nav className="gd-kinds panel" aria-label="Kind of data">
          {parts.map((part) => (
            <Fragment key={part.name}>
              <strong className="gd-part">{part.name}</strong>
              {part.groups.map((group) => (
                <div key={group} role="group" aria-label={group}>
                  <div className="eyebrow">{group}</div>
                  {part.items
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
            </Fragment>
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
                              {STOCK_KINDS.includes(kind.id) && (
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
                {(!!makers?.length || needs) && adapters.data && (
                  <div className="gd-field">
                    <span id="gd-format">Format</span>
                    {makers?.length ? (
                      <div
                        className="row"
                        role="group"
                        aria-labelledby="gd-format"
                      >
                        {(Object.keys(formatNames) as Format[]).map((value) => (
                          <label key={value}>
                            <input
                              type="radio"
                              name="format"
                              checked={both === (value === "standard")}
                              onChange={() => remember({ format: value })}
                            />
                            {formatNames[value]}
                          </label>
                        ))}
                        {both && (
                          <small className="muted">
                            Only{" "}
                            {makers.map((source) => source.name).join(", ")}.
                            You see the size and the space first.
                          </small>
                        )}
                      </div>
                    ) : (
                      <NeedsProgram />
                    )}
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
                {!!alone.length && kind.sources.length > 1 && (
                  <p>
                    Only {alone[0].name}.{" "}
                    <button type="button" onClick={() => set({ at: "" })}>
                      Show every source
                    </button>
                  </p>
                )}
                <ul className="gd-sources">
                  {sources.map((source) => {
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
                            {/* Kalshi's page has two kinds, and says it there. */}
                            {source.id !== "kalshi" && (
                              <InsideOf
                                source={source.id}
                                kind={kind.id}
                                type={typesOf.find((type) => source[type])}
                                step={interval}
                              />
                            )}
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
                            {ready(source.id) && (
                              <span className="gd-price">Standard format</span>
                            )}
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
                          {ready(source.id) && (
                            <span className="gd-price">Standard format</span>
                          )}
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
                          <InsideOf
                            source={source.id}
                            kind={kind.id}
                            type={
                              targets[0]?.type ??
                              typesOf.find((type) => source[type])
                            }
                            category={targets[0]?.category}
                            step={interval}
                            base={same(targets.map((t) => t.base))}
                            quote={same(targets.map((t) => t.quote))}
                          />
                        </div>
                        <div className="row">
                          {source.id === "alpaca" &&
                            alpaca.data &&
                            !alpaca.data.connected && (
                              <button
                                type="button"
                                onClick={() => navigate(connectPath("alpaca"))}
                              >
                                Connect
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
                      href="/my-data?add=own"
                      onClick={(e) => {
                        e.preventDefault();
                        navigate("/my-data?add=own");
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
