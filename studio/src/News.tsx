/** Exchange and central bank announcements: headline, time, type and link. */
import { useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  CircleDot,
  ExternalLink,
  FileText,
  Landmark,
  Megaphone,
  Mic,
  RefreshCw,
  Scale,
  Trash2,
  TrendingUp,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./News.css";

type Schema = components["schemas"];
type Overview = Schema["NewsOverview"];
type Page = Schema["NewsPage"];
type Item = Schema["Item"];

const types: Record<Item["type"], LucideIcon> = {
  Listing: TrendingUp,
  Delisting: Trash2,
  Maintenance: Wrench,
  "Rule change": Scale,
  "Rate decision": Landmark,
  Speech: Mic,
  "Economic release": Megaphone,
  Filing: FileText,
  Other: CircleDot,
};
/** A date without a time stays a date: no hour is invented. */
const dateOnly = (value: string) => value.length === 10;
const local = (value: string) =>
  dateOnly(value) ? new Date(value + "T00:00") : new Date(value);
const day = (value: string) =>
  local(value).toLocaleDateString("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
const clock = (value: string) =>
  dateOnly(value)
    ? "Date only"
    : local(value).toLocaleTimeString("en-GB", {
        hour: "2-digit",
        minute: "2-digit",
      });
const inUtc = (value: string) =>
  dateOnly(value) ? value : value.replace("T", " ").replace("Z", " UTC");
const full = (value: string) =>
  dateOnly(value)
    ? day(value) + ", no time given"
    : `${day(value)}, ${clock(value)} your time`;
const key = (item: Item) => item.source + " " + item.source_id;

export default function News({ project, projects }: Workspace) {
  const client = useQueryClient();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [source, setSource] = useState("");
  const [market, setMarket] = useState("");
  const [chosen, setChosen] = useState<string>();
  const [wanted, setWanted] = useState("");
  const [email, setEmail] = useState("");
  // What is on screen; newer items wait until asked for.
  const [shown, setShown] = useState<{ filter: string; since: string }>();

  const overview = useQuery({
    queryKey: ["news", "overview"],
    queryFn: ({ signal }) => api<Overview>("/news", signal),
    refetchInterval: 15_000,
  });
  const filter = new URLSearchParams(
    Object.entries({ q, type, source, market, project }).filter(([, v]) => v),
  ).toString();
  const items = useQuery({
    queryKey: ["news", "items", filter],
    queryFn: ({ signal }) => api<Page>("/news/items?" + filter, signal),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
  const change = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      post<Overview>("/news/" + path, body),
    onSuccess: (data) => {
      client.setQueryData(["news", "overview"], data);
      void client.invalidateQueries({ queryKey: ["news", "items"] });
    },
  });
  const send = (path: string, body: unknown = {}) =>
    change.mutate({ path, body });

  const all = items.data?.items ?? [];
  const newest = all.reduce(
    (a, b) => (b.first_seen_at > a ? b.first_seen_at : a),
    "",
  );
  // A new filter shows everything; so does the first answer that has items.
  if (
    items.data &&
    !items.isPlaceholderData &&
    (shown?.filter !== filter || (!shown.since && newest))
  )
    setShown({ filter, since: newest });
  const visible = all.filter(
    (item) => !shown?.since || item.first_seen_at <= shown.since,
  );
  const waiting = all.length - visible.length;
  const days = new Map<string, Item[]>();
  for (const item of visible) {
    const name = day(item.published_at);
    days.set(name, [...(days.get(name) ?? []), item]);
  }
  const selected = visible.find((item) => key(item) === chosen);

  const data = overview.data;
  if (overview.error)
    return (
      <div className="news">
        <h1>News</h1>
        <p role="alert">{overview.error.message}</p>
      </div>
    );
  if (!data) return <p role="status">Opening News…</p>;

  const names = Object.fromEntries(data.sources.map((s) => [s.id, s.name]));
  const failing = data.sources.filter((s) => s.enabled && s.error);
  const follows = data.follows.filter((f) => f.project === project);
  const projectName = projects.find((p) => p.id === project)?.name;
  const follow = (name: string, following: boolean) =>
    send("follow", { project, market: name, following });
  const filtered = Boolean(q || type || source || market);

  return (
    <div className="news">
      <div className="news-head">
        <div>
          <h1>News</h1>
          <p>
            Headlines and links from{" "}
            {data.sources.map((s) => s.name).join(", ")}.
          </p>
        </div>
        {data.collecting && (
          <div className="row">
            <button onClick={() => send("refresh")} disabled={change.isPending}>
              <RefreshCw />
              Check now
            </button>
            <button onClick={() => send("collect", { enabled: false })}>
              Stop collecting
            </button>
          </div>
        )}
      </div>

      {data.collecting ? (
        <p className="news-note">
          Collecting while Studio is running. Nothing is collected while it is
          closed.
        </p>
      ) : (
        <div className="news-start panel pad">
          <p>
            Collecting is off. When it is on, Studio asks each source for new
            headlines while it is running. No key or account is needed.
          </p>
          <button
            className="primary"
            onClick={() => send("collect", { enabled: true })}
          >
            Start collecting
          </button>
        </div>
      )}
      {change.error && <p role="alert">{change.error.message}</p>}
      {failing.map((s) => (
        <p role="alert" key={s.id}>
          {s.name}: {s.error} Studio will try again later.
        </p>
      ))}

      <div className="news-filters">
        <input
          aria-label="Search news"
          placeholder="Search titles"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select
          aria-label="Type"
          value={type}
          onChange={(e) => setType(e.target.value)}
        >
          <option value="">All types</option>
          {Object.keys(types).map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <select
          aria-label="Source"
          value={source}
          onChange={(e) => setSource(e.target.value)}
        >
          <option value="">All sources</option>
          {data.sources.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Market"
          value={market}
          onChange={(e) => setMarket(e.target.value)}
        >
          <option value="">All markets</option>
          {data.markets.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </div>

      <div className="news-follow" role="group" aria-label="Follow list">
        <strong>
          {project ? `${projectName ?? "Project"} follows` : "You follow"}
        </strong>
        {follows.map((f) => (
          <button
            key={f.market}
            aria-label={"Stop following " + f.market}
            onClick={() => follow(f.market, false)}
          >
            {f.market} ×
          </button>
        ))}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (wanted.trim()) follow(wanted, true);
            setWanted("");
          }}
        >
          <input
            aria-label="Market to follow"
            placeholder="BTCUSDT or AAPL"
            list="news-markets"
            value={wanted}
            onChange={(e) => setWanted(e.target.value)}
          />
          <datalist id="news-markets">
            {data.markets.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
          <button>Follow</button>
        </form>
      </div>

      {waiting > 0 && (
        <button
          className="news-more"
          onClick={() => setShown({ filter, since: newest })}
        >
          Show {waiting} new
        </button>
      )}

      <div className={"news-columns" + (selected ? " news-open" : "")}>
        <section aria-label="News feed" className="news-feed">
          {items.error && <p role="alert">{items.error.message}</p>}
          {!items.data && !items.error && <p role="status">Loading…</p>}
          {items.data && !visible.length && (
            <p>
              {project && !follows.length
                ? "This project follows no markets yet. Add one above, or choose No project to see everything."
                : filtered || project
                  ? "Nothing matches."
                  : data.collecting
                    ? "Nothing yet. The first check can take a few seconds."
                    : "Nothing collected yet."}
            </p>
          )}
          {[...days].map(([name, rows]) => (
            <div key={name}>
              <h2>{name}</h2>
              <ul>
                {rows.map((item) => {
                  const Icon = types[item.type];
                  return (
                    <li key={key(item)}>
                      <button
                        aria-pressed={key(item) === chosen}
                        onClick={() => setChosen(key(item))}
                      >
                        <time dateTime={item.published_at}>
                          {clock(item.published_at)}
                        </time>
                        <span className="news-type">
                          <Icon />
                          {item.type}
                        </span>
                        <span className="news-title">{item.title}</span>
                        <span className="news-meta">
                          {names[item.source] ?? item.source}
                          {item.markets.length > 0 &&
                            " · " + item.markets.join(", ")}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
          {items.data && items.data.total > all.length && (
            <p>
              Showing the newest {all.length} of {items.data.total}. Search or
              filter to find older ones.
            </p>
          )}
        </section>

        {selected && (
          <article aria-label="Selected item" className="news-detail panel pad">
            <button onClick={() => setChosen(undefined)}>Close</button>
            <h2>{selected.title}</h2>
            {selected.new_title && (
              <p>
                The source later changed this title to: {selected.new_title}
              </p>
            )}
            <dl>
              <dt>Type</dt>
              <dd>
                {selected.type}
                {selected.source_type &&
                  ` (the source says “${selected.source_type}”)`}
              </dd>
              <dt>Source</dt>
              <dd>{names[selected.source] ?? selected.source}</dd>
              <dt>Published</dt>
              <dd>
                {full(selected.published_at)}
                <small>{inUtc(selected.published_at)}</small>
              </dd>
              <dt>First seen by Studio</dt>
              <dd>
                {full(selected.first_seen_at)}
                <small>{inUtc(selected.first_seen_at)}</small>
              </dd>
            </dl>
            {selected.backfilled && (
              <p>
                Published while Studio was not checking, so you could not have
                seen it here at that time.
              </p>
            )}
            {selected.markets.length > 0 && (
              <div className="row">
                {selected.markets.map((name) => {
                  const followed = follows.some((f) => f.market === name);
                  return (
                    <button
                      key={name}
                      aria-pressed={followed}
                      onClick={() => follow(name, !followed)}
                    >
                      {followed ? "Following " : "Follow "}
                      {name}
                    </button>
                  );
                })}
              </div>
            )}
            {selected.url ? (
              <a href={selected.url} target="_blank" rel="noreferrer">
                <ExternalLink />
                Read it at the source
              </a>
            ) : (
              <p>
                {names[selected.source] ?? selected.source} gives no link to
                this announcement.
              </p>
            )}
          </article>
        )}
      </div>

      <details className="news-sources">
        <summary>Sources</summary>
        <ul>
          {data.sources.map((s) => (
            <li key={s.id}>
              <label>
                <input
                  type="checkbox"
                  checked={s.enabled}
                  onChange={(e) =>
                    send("source", { source: s.id, enabled: e.target.checked })
                  }
                />
                {s.name}
              </label>
              <span>
                Every {Math.round(s.every_seconds / 60)} min.{" "}
                {s.checked_at
                  ? "Last checked " +
                    local(s.checked_at).toLocaleString("en-GB")
                  : "Not checked yet."}
              </span>
              <a href={s.terms} target="_blank" rel="noreferrer">
                Terms
              </a>
              {(s.needs_contact || s.has_contact) && (
                <form
                  className="news-contact"
                  onSubmit={(e) => {
                    e.preventDefault();
                    send("contact", { email });
                    setEmail("");
                  }}
                >
                  <p>
                    {s.has_contact
                      ? "Contact saved. Filings are read for the US tickers you follow, such as AAPL."
                      : "SEC asks for a contact email. It is kept on this computer and sent only to sec.gov."}
                  </p>
                  <input
                    type="email"
                    aria-label="Contact email for SEC"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                  />
                  <button>Save</button>
                  {s.has_contact && (
                    <button
                      type="button"
                      onClick={() => send("contact", { email: "" })}
                    >
                      Remove
                    </button>
                  )}
                </form>
              )}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
