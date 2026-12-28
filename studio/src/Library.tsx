/** OpenBB and CCXT bring many sources together. Studio only helps to find
 * and install them. */
import { useState, type ReactNode } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { ccxt, openbb, sources } from "./sources";

type Schema = components["schemas"];
type Id = "openbb" | "ccxt";

const about = {
  openbb: {
    name: "OpenBB",
    github: "https://github.com/OpenBB-finance/OpenBB",
    website: "https://openbb.co",
    thanks:
      "Everything on this page exists because of the OpenBB team and its contributors. They connected all these sources and shared the work with everyone. FinThesis only helps you find it.",
    install:
      "It needs Python 3.10 or newer and includes all the sources below.",
    hint: "Search, for example inflation",
  },
  ccxt: {
    name: "CCXT",
    github: "https://github.com/ccxt/ccxt",
    website: "https://docs.ccxt.com",
    thanks:
      "Everything on this page exists because of the CCXT team and its contributors. They made more than 100 exchanges work in the same way and shared it with everyone. FinThesis only helps you find it.",
    install: "It is released under the MIT license.",
    hint: "Search, for example funding",
  },
};

// The exchanges a reader can arrive with, by CCXT's own name.
const known = [
  ...ccxt.exchanges,
  ...sources.flatMap((s) => (s.ccxt ? [{ id: s.ccxt.id, name: s.name }] : [])),
];

function Link({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a className="button" href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  );
}

const KINDS = {
  equity: "stock",
  etf: "ETF",
  index: "index",
  currency: "currency pair",
};

export default function Library({
  library,
  project,
  projects,
  navigate,
}: Workspace & { library: Id }) {
  const page = about[library];
  const [search, setSearch] = useState("");
  const [chosen, choose] = useState("");
  const [into, setInto] = useState(project);
  const [editor, setEditor] = useState("marimo");
  const [name, setName] = useState<string>(library);
  const [exchange, setExchange] = useState(
    () => new URLSearchParams(location.search).get("exchange") || "kucoin",
  );
  const [wanted] = useState(() => {
    const params = new URLSearchParams(location.search);
    const call = params.get("call");
    const symbol = params.get("symbol") ?? "";
    return library === "openbb" &&
      symbol &&
      (call === "equity" ||
        call === "etf" ||
        call === "index" ||
        call === "currency")
      ? { call, symbol }
      : null;
  });
  const environments = useQuery({
    queryKey: ["environments"],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentSummary"][]>("/environments", signal),
  });
  // The standard environment is FinThesis's own, so it is never offered.
  const own = (environments.data ?? []).filter((e) => e.id !== "standard");
  const environment = own.find((e) => e.id === chosen) ?? own[0];
  const detail = useQuery({
    queryKey: ["environments", environment?.id],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentDetails"]>(
        "/environments/" + environment!.id,
        signal,
      ),
    enabled: !!environment,
  });
  const version = detail.data?.packages.find(
    (p) => p.name.toLowerCase() === library,
  )?.version;
  const all = useQuery({
    queryKey: ["ccxt", "exchanges", environment?.id, version],
    queryFn: ({ signal }) =>
      api<Schema["Exchanges"]>(
        "/data-sources/ccxt/exchanges?environment=" + environment!.id,
        signal,
      ),
    enabled: library === "ccxt" && !!version,
  });
  const start = useMutation({
    mutationFn: () =>
      post<Schema["LibraryStarted"]>(`/data-sources/${library}/notebook`, {
        project: into,
        name,
        editor,
        environment: environment!.id,
        exchange,
        ...wanted,
      }),
  });
  const q = search.trim().toLowerCase();
  const matches = (...words: string[]) =>
    !q || words.join(" ").toLowerCase().includes(q);
  const groups = openbb
    .map((g) => ({
      ...g,
      sources: g.sources.filter((s) => matches(s.name, s.about, g.name)),
    }))
    .filter((g) => g.sources.length);
  const can = ccxt.can.filter((c) => matches(c.name, c.about));
  const few = ccxt.exchanges.filter((e) => matches(e.id, e.name, e.about));
  const every = (all.data?.exchanges ?? []).filter((id) => matches(id));
  const choices = [
    ...new Set([
      exchange,
      ...known.map((e) => e.id),
      ...(all.data?.exchanges ?? []),
    ]),
  ];
  const nothing =
    library === "openbb"
      ? !groups.length
      : !can.length && !few.length && !every.length;
  return (
    <div className="stack ds-page">
      <section className="panel pad stack ds-thanks" aria-label="Thank you">
        <h1>Thank you, {page.name}</h1>
        <p>{page.thanks}</p>
        <div className="row">
          <a
            className="button primary"
            href={page.github}
            target="_blank"
            rel="noreferrer"
          >
            Star {page.name} on GitHub
          </a>
          <Link href={page.website}>Visit their website</Link>
        </div>
      </section>

      {wanted && (
        <section className="panel pad stack" aria-label="Price history">
          <h2>Price history of {wanted.symbol}</h2>
          <p>
            The new notebook asks for daily prices of the{" "}
            {KINDS[wanted.call as keyof typeof KINDS]}{" "}
            <code>{wanted.symbol}</code> from Yahoo, when you run it. This data
            is meant for personal use. Check Yahoo’s terms.
          </p>
        </section>
      )}
      <section className="panel pad stack" aria-label="Install">
        {library === "ccxt" && (
          <label>
            Exchange for the notebook{" "}
            <select
              value={exchange}
              onChange={(e) => setExchange(e.target.value)}
            >
              {choices.map((id) => (
                <option key={id} value={id}>
                  {known.find((e) => e.id === id)?.name ?? id}
                </option>
              ))}
            </select>
          </label>
        )}
        {environments.error && <p role="alert">{environments.error.message}</p>}
        {environments.isPending ? (
          <p role="status">Finding your environments…</p>
        ) : !environment ? (
          <>
            <strong>{page.name} is not installed yet</strong>
            <p>
              It is optional and goes into an environment of your own, never
              FinThesis's. Create one first.
            </p>
            <button type="button" onClick={() => navigate("/environments")}>
              Create an environment
            </button>
          </>
        ) : (
          <>
            <label>
              Environment{" "}
              <select
                value={environment.id}
                onChange={(e) => {
                  choose(e.target.value);
                  // The Instruments list reads CCXT from the same environment.
                  if (library === "ccxt")
                    void post("/data-sources/ccxt/environment", {
                      environment: e.target.value,
                    });
                }}
              >
                {own.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name} (Python {e.python})
                  </option>
                ))}
              </select>
            </label>
            {detail.error && <p role="alert">{detail.error.message}</p>}
            {detail.isPending ? (
              <p role="status">Reading the environment…</p>
            ) : version ? (
              <>
                <strong>
                  {page.name} {version} is installed in {environment.name}
                </strong>
                <form
                  className="row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    start.mutate();
                  }}
                >
                  <select
                    aria-label="Notebook project"
                    value={into}
                    onChange={(e) => setInto(e.target.value)}
                    required
                  >
                    <option value="">Choose a project</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Notebook type"
                    value={editor}
                    onChange={(e) => setEditor(e.target.value)}
                  >
                    <option value="marimo">marimo</option>
                    <option value="jupyter">JupyterLab</option>
                  </select>
                  <input
                    aria-label="Notebook name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    required
                  />
                  <button disabled={start.isPending}>Use in a notebook</button>
                </form>
                {start.error && <p role="alert">{start.error.message}</p>}
                {start.data && (
                  <p role="status">
                    Created {start.data.notebook}.{" "}
                    <button
                      type="button"
                      onClick={() => navigate("/notebooks")}
                    >
                      Open Notebooks
                    </button>
                  </p>
                )}
              </>
            ) : (
              <>
                <strong>
                  {page.name} is not installed in {environment.name}
                </strong>
                <p>
                  It is optional. Studio installs the official package from PyPI
                  after you review and confirm the change. {page.install}
                </p>
                <button
                  type="button"
                  className="primary"
                  onClick={() =>
                    navigate(
                      `/environments?environment=${environment.id}&add=${library}`,
                    )
                  }
                >
                  Install {page.name}
                </button>
              </>
            )}
          </>
        )}
      </section>

      {library === "ccxt" && (
        <p>
          Bars and recent data from many exchanges. For full trade history and
          order books, use the sources above.
        </p>
      )}
      <div className="between ds-head">
        <h2>What {page.name} brings together</h2>
        <input
          type="search"
          aria-label={`Search ${page.name} sources`}
          placeholder={page.hint}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      {library === "openbb" ? (
        <p className="muted">
          Some sources need a free key of your own. Studio never asks for, reads
          or stores it; see{" "}
          <a
            href="https://docs.openbb.co/odp/python/settings/authorization"
            target="_blank"
            rel="noreferrer"
          >
            OpenBB's documentation on keys
          </a>
          .
        </p>
      ) : (
        <p className="muted">
          No key is needed for this public data, and Studio never asks for an
          exchange key. The notebook keeps prices as text. Some exchanges send
          plain numbers, which CCXT reads as floating point before it turns them
          into text.
        </p>
      )}

      {library === "openbb" &&
        groups.map((g) => (
          <section key={g.name} aria-label={g.name}>
            <h3>{g.name}</h3>
            <ul className="ds-index panel">
              {g.sources.map((s) => (
                <li key={s.name}>
                  <strong>{s.name}</strong>
                  <span>{s.about}</span>
                  <small className={s.key === "Free" ? "muted" : "ds-key"}>
                    {s.key}
                  </small>
                  <a
                    href={s.website}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={s.name + " website"}
                  >
                    Website
                  </a>
                </li>
              ))}
            </ul>
          </section>
        ))}

      {library === "ccxt" && can.length > 0 && (
        <section aria-label="What you can get">
          <h3>What you can get</h3>
          <ul className="ds-index panel">
            {can.map((c) => (
              <li key={c.name}>
                <strong>{c.name}</strong>
                <span>{c.about}</span>
                <small className="muted">{c.reach}</small>
              </li>
            ))}
          </ul>
        </section>
      )}
      {library === "ccxt" && few.length > 0 && (
        <section aria-label="A few of the exchanges">
          <h3>A few of the exchanges</h3>
          <ul className="ds-index panel">
            {few.map((e) => (
              <li key={e.id}>
                <strong>{e.name}</strong>
                <span>{e.about}</span>
                <small className="muted">Free</small>
                <a
                  href={e.website}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={e.name + " website"}
                >
                  Website
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
      {all.error && <p role="alert">{all.error.message}</p>}
      {every.length > 0 && (
        <section aria-label="All exchanges">
          <h3>All {all.data!.exchanges.length} exchanges in your version</h3>
          <div className="ds-exchanges">
            {every.map((id) => (
              <button
                key={id}
                type="button"
                aria-pressed={id === exchange}
                onClick={() => setExchange(id)}
              >
                {id}
              </button>
            ))}
          </div>
        </section>
      )}
      {nothing && (
        <p className="muted">No source matches. Try a broader word.</p>
      )}
    </div>
  );
}
