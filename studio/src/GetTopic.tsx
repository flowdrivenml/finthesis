/** Companies, economy and options: OpenBB loads the table inside a notebook. */
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { projectTitle } from "./names";
import type { components } from "./schema";
import Typed from "./Typed";

type Schema = components["schemas"];
export type Topic = Schema["DataTopic"];
type Values = Record<string, string>;

const KEYS = "https://docs.openbb.co/odp/python/settings/authorization";
const FRED = "https://fred.stlouisfed.org/docs/api/api_key.html";
const COUNTRIES = [
  "united_states",
  "united_kingdom",
  "germany",
  "france",
  "italy",
  "spain",
  "switzerland",
  "japan",
  "china",
  "south_korea",
  "india",
  "canada",
  "australia",
  "brazil",
  "mexico",
];
const CHOICES: Record<string, string[]> = {
  region: [
    "america",
    "north_america",
    "europe",
    "japan",
    "asia_pacific_ex_japan",
    "developed",
    "developed_ex_us",
    "emerging",
  ],
  factor: ["5_factors", "3_factors", "momentum", "st_reversal", "lt_reversal"],
  frequency: ["monthly", "annual", "weekly", "daily"],
  period: ["quarterly", "annual", "ttm"],
};
const words = (value: string) => value.replaceAll("_", " ");

/** The environment with OpenBB, the project and the kind of notebook. */
function useWhere({ projects, project }: Workspace) {
  const [chosen, choose] = useState("");
  const [into, setInto] = useState("");
  const [editor, setEditor] = useState("marimo");
  const environments = useQuery({
    queryKey: ["environments"],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentSummary"][]>("/environments", signal),
  });
  // The standard environment is FinThesis's own, so it is never offered.
  const own = (environments.data ?? []).filter((e) => e.id !== "standard");
  const environment = own.find((e) => e.id === chosen) ?? own[0];
  const installed = useQuery({
    queryKey: ["environments", environment?.id, "openbb"],
    queryFn: ({ signal }) =>
      api<Schema["OpenbbVersion"]>(
        "/get-data/openbb?environment=" + environment!.id,
        signal,
      ),
    enabled: !!environment,
  });
  const inProject = into || project || projects[0]?.id || "";
  return {
    environment,
    own,
    choose,
    version: installed.data?.version,
    checking: environments.isPending || (!!environment && installed.isPending),
    error: environments.error ?? installed.error,
    project: inProject,
    setInto,
    editor,
    setEditor,
  };
}

function Where({
  where,
  workspace,
}: {
  where: ReturnType<typeof useWhere>;
  workspace: Workspace;
}) {
  const { environment, version } = where;
  const old = !!version && Number(version.split(".")[0]) < 5;
  if (where.error) return <p role="alert">{where.error.message}</p>;
  if (where.checking) return <p role="status">Looking for OpenBB…</p>;
  if (!environment)
    return (
      <div className="row">
        <span>
          OpenBB is optional and goes into an environment of your own. Create
          one first.
        </span>
        <button
          type="button"
          className="primary"
          onClick={() => workspace.navigate("/environments")}
        >
          Install OpenBB
        </button>
      </div>
    );
  return (
    <div className="row">
      <label>
        Environment
        <select
          value={environment.id}
          onChange={(e) => where.choose(e.target.value)}
        >
          {where.own.map((e) => (
            <option key={e.id} value={e.id}>
              {e.name}
            </option>
          ))}
        </select>
      </label>
      {!version ? (
        <button
          type="button"
          className="primary"
          onClick={() =>
            workspace.navigate(
              `/environments?environment=${environment.id}&add=openbb`,
            )
          }
        >
          Install OpenBB
        </button>
      ) : old ? (
        <span role="alert">
          These need OpenBB 5.0 or later; this environment has {version}.
        </span>
      ) : (
        <>
          <label>
            Project
            <select
              value={where.project}
              onChange={(e) => where.setInto(e.target.value)}
            >
              {workspace.projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {projectTitle(p, workspace.projects)}
                </option>
              ))}
            </select>
          </label>
          <select
            aria-label="Notebook type"
            value={where.editor}
            onChange={(e) => where.setEditor(e.target.value)}
          >
            <option value="marimo">Marimo</option>
            <option value="jupyter">Jupyter</option>
          </select>
          {!workspace.projects.length && (
            <span className="muted">Create a project first.</span>
          )}
        </>
      )}
    </div>
  );
}

function useOpen(
  where: ReturnType<typeof useWhere>,
  navigate: Workspace["navigate"],
) {
  const open = useMutation({
    mutationFn: (body: object) =>
      post<Schema["OpenbbStarted"]>("/get-data/openbb/notebook", {
        project: where.project,
        environment: where.environment!.id,
        editor: where.editor,
        ...body,
      }),
    onSuccess: (made) =>
      navigate(
        `/notebooks/${made.project}?show=${encodeURIComponent("notebooks/" + made.notebook)}`,
      ),
  });
  const ready =
    !!where.version && !!where.project && Number(where.version[0]) >= 5;
  return { ...open, ready };
}

/** Stocks from the saved list; a symbol can always be typed. */
function Company({
  value,
  change,
}: {
  value: string;
  change: (symbol: string) => void;
}) {
  const [search, setSearch] = useState("");
  const found = useQuery({
    queryKey: ["get-data-companies", search],
    queryFn: ({ signal }) =>
      api<Schema["MarketList"]>(
        "/instruments/markets/stocks?" + new URLSearchParams({ search }),
        signal,
      ),
    enabled: !!search.trim(),
  });
  return (
    <div>
      <div className="row">
        <label>
          Symbol
          <input
            value={value}
            placeholder="AAPL"
            onChange={(e) => change(e.target.value.toUpperCase())}
          />
        </label>
        <Typed
          type="search"
          aria-label="Search companies by name"
          placeholder="Or search Stocks by name"
          value={search}
          change={setSearch}
        />
      </div>
      {!!search.trim() && (
        <ul className="gd-found" aria-label="Matching companies">
          {found.data?.rows.slice(0, 8).map((row) => (
            <li key={row.symbol}>
              <button
                type="button"
                onClick={() => {
                  change(row.symbol);
                  setSearch("");
                }}
              >
                <span>{row.name}</span>
                <small>{row.symbol}</small>
              </button>
            </li>
          ))}
          {found.data && !found.data.rows.length && (
            <li className="muted">
              {found.data.listed
                ? "No stock matches."
                : "The Stocks list is not downloaded. Type the symbol."}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/** The CFTC needs a code, found with OpenBB's own search. */
function Code({
  value,
  change,
  environment,
}: {
  value: string;
  change: (code: string) => void;
  environment: string;
}) {
  const [query, setQuery] = useState("");
  const search = useMutation({
    mutationFn: () =>
      post<Schema["CftcMarket"][]>("/get-data/openbb/markets", {
        environment,
        query,
      }),
  });
  return (
    <div>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          search.mutate();
        }}
      >
        <label>
          Code
          <input value={value} onChange={(e) => change(e.target.value)} />
        </label>
        <input
          type="search"
          aria-label="Search CFTC markets"
          placeholder="bitcoin, gold, wheat…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button disabled={!query.trim() || !environment || search.isPending}>
          {search.isPending ? "Searching…" : "Search"}
        </button>
      </form>
      {search.error && <p role="alert">{search.error.message}</p>}
      {search.data && (
        <ul className="gd-found" aria-label="CFTC markets">
          {search.data.map((market) => (
            <li key={market.code}>
              <button
                type="button"
                aria-pressed={value === market.code}
                onClick={() => change(market.code)}
              >
                <span>{market.name}</span>
                <small>{market.code}</small>
              </button>
            </li>
          ))}
          {!search.data.length && <li className="muted">Nothing matches.</li>}
        </ul>
      )}
    </div>
  );
}

export function TopicPanel({
  topic,
  workspace,
}: {
  topic: Topic;
  workspace: Workspace;
}) {
  const where = useWhere(workspace);
  const open = useOpen(where, workspace.navigate);
  const [values, setValues] = useState<Values>({});
  const uses = new Set(topic.sources.flatMap((source) => source.args));
  const set = (name: string, value: string) =>
    setValues({ ...values, [name]: value });
  const date = (name: string, label: string) => (
    <label>
      {label}
      <input
        type="date"
        value={values[name] ?? ""}
        onChange={(e) => set(name, e.target.value)}
      />
    </label>
  );
  // Only what was filled in goes; each call keeps its own defaults.
  const filled = Object.fromEntries(
    Object.entries(values).filter(([, value]) => value),
  );
  if (topic.ask === "coin") filled.symbol ??= "BTC";

  return (
    <>
      <section className="panel gd-what" aria-label="What and when">
        <p className="muted">{topic.about}</p>
        {topic.note && <p className="gd-note">{topic.note}</p>}
        {topic.ask === "company" && uses.has("symbol") && (
          <Company
            value={values.symbol ?? ""}
            change={(symbol) => set("symbol", symbol)}
          />
        )}
        {topic.ask === "coin" && (
          <label>
            Coin
            <select
              value={values.symbol || "BTC"}
              onChange={(e) => set("symbol", e.target.value)}
            >
              <option>BTC</option>
              <option>ETH</option>
            </select>
          </label>
        )}
        {uses.has("code") && (
          <Code
            value={values.code ?? ""}
            change={(code) => set("code", code)}
            environment={where.version ? where.environment!.id : ""}
          />
        )}
        <div className="row">
          {uses.has("country") && (
            <label>
              Country
              <input
                list="gd-countries"
                value={values.country ?? "united_states"}
                onChange={(e) => set("country", e.target.value)}
              />
              <datalist id="gd-countries">
                {COUNTRIES.map((country) => (
                  <option key={country} value={country}>
                    {words(country)}
                  </option>
                ))}
              </datalist>
            </label>
          )}
          {Object.entries(CHOICES).map(
            ([name, choices]) =>
              uses.has(name) && (
                <label key={name}>
                  {name[0].toUpperCase() + name.slice(1)}
                  <select
                    value={values[name] ?? choices[0]}
                    onChange={(e) => set(name, e.target.value)}
                  >
                    {choices.map((choice) => (
                      <option key={choice} value={choice}>
                        {words(choice)}
                      </option>
                    ))}
                  </select>
                </label>
              ),
          )}
          {uses.has("start_date") && date("start", "From")}
          {uses.has("end_date") && date("end", "To")}
          {uses.has("date") && date("date", "Day")}
        </div>
        <Where where={where} workspace={workspace} />
      </section>
      <section className="panel" aria-label="Sources">
        <ul className="gd-sources">
          {topic.sources.map((source, index) => {
            const missing =
              (source.args.includes("symbol") && !filled.symbol) ||
              (source.args.includes("code") && !filled.code);
            return (
              <li key={source.name} aria-label={source.name}>
                <div>
                  <strong>{source.name}</strong>
                  <span className="muted">{source.about}</span>
                  <span className="gd-price">
                    {source.key ? "Needs a free key" : "Free"}
                  </span>
                  {source.key && (
                    <small>
                      <a href={FRED} target="_blank" rel="noreferrer">
                        Get a FRED key
                      </a>{" "}
                      and store it{" "}
                      <a href={KEYS} target="_blank" rel="noreferrer">
                        in OpenBB
                      </a>
                      . FinThesis never stores or shows it.
                    </small>
                  )}
                </div>
                <button
                  type="button"
                  className="primary"
                  disabled={!open.ready || missing || open.isPending}
                  onClick={() =>
                    open.mutate({
                      topic: topic.id,
                      source: index,
                      values: filled,
                    })
                  }
                >
                  Open in notebook
                </button>
              </li>
            );
          })}
        </ul>
        {open.error && <p role="alert">{open.error.message}</p>}
      </section>
    </>
  );
}

export function AllOpenbb({ workspace }: { workspace: Workspace }) {
  const where = useWhere(workspace);
  const open = useOpen(where, workspace.navigate);
  const [search, setSearch] = useState("");
  const found = useQuery({
    queryKey: ["get-data-calls", where.environment?.id, search],
    queryFn: ({ signal }) =>
      api<Schema["OpenbbCall"][]>(
        "/get-data/openbb/calls?" +
          new URLSearchParams({
            environment: where.environment!.id,
            search,
          }),
        signal,
      ),
    enabled: !!where.version && !!search.trim(),
  });
  return (
    <>
      <section className="panel gd-what" aria-label="What and when">
        <p className="muted">
          Every call of your installed OpenBB, by name and description.
        </p>
        <Where where={where} workspace={workspace} />
        <Typed
          type="search"
          aria-label="Search all OpenBB data"
          placeholder="treasury, holdings, inflation…"
          value={search}
          change={setSearch}
        />
      </section>
      <section className="panel" aria-label="Sources">
        {found.error && <p role="alert">{found.error.message}</p>}
        {open.error && <p role="alert">{open.error.message}</p>}
        {found.data && !found.data.length && <p>No call matches.</p>}
        <ul className="gd-sources">
          {found.data?.map((call) => (
            <li key={call.call} aria-label={call.call}>
              <div>
                <code>{call.call}</code>
                <small>{call.about}</small>
              </div>
              <button
                type="button"
                disabled={!open.ready || open.isPending}
                onClick={() => open.mutate({ call: call.call })}
              >
                Open in notebook
              </button>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
