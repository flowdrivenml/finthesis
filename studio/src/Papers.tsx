/** A local feed of trading and finance research: a list and a reader. */
import { useEffect, useRef, useState } from "react";
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowLeft, Code, ExternalLink, RefreshCw } from "lucide-react";
import { api, post, type Workspace } from "./api";
import PaperLine from "./practice/PaperLine";
import { NewProject } from "./Projects";
import type { components } from "./schema";
import "./Papers.css";

type Schema = components["schemas"];
type Overview = Schema["PapersOverview"];
type Card = Schema["PaperCard"];
type Detail = Schema["PaperDetail"];
type Change = { reading?: string; note?: string; hidden?: boolean };

const tabs = [
  ["for_you", "For you"],
  ["classics", "Classics"],
  ["with_code", "With code"],
  ["following", "Following"],
  ["reading", "Reading list"],
  ["hidden", "Hidden"],
] as const;
const sources: Record<string, string> = {
  arxiv: "arXiv",
  repec: "RePEc lists",
  nber: "NBER",
  central: "Central banks",
  journals: "Journals",
  ssrn: "SSRN",
  hf: "Hugging Face",
  feeds: "Your own feeds",
};
/** What "Read on" names, and what each switch is for. */
const places: Record<string, string> = {
  ...sources,
  repec: "RePEc",
  central: "the publisher",
  journals: "the journal",
  hf: "Hugging Face",
  feeds: "the site",
};
const about: Record<string, [string, string]> = {
  arxiv: ["New quantitative finance preprints", "Full abstracts, free to read"],
  repec: [
    "Lists for microstructure, risk, forecasting and more",
    "Each list has a named editor",
  ],
  nber: ["Leading economics working papers", "Titles and links only"],
  central: [
    "Working papers from the Federal Reserve and BIS",
    "BIS: titles and links only",
  ],
  journals: [
    "New and most cited articles from chosen finance journals",
    "Titles and counts from Crossref; many articles are paid",
  ],
  ssrn: [
    "Finance working papers, found through Crossref",
    "Titles only. Off at first",
  ],
  hf: [
    "AI papers the community votes for",
    "Only those about markets. Off at first",
  ],
  feeds: [
    "Any journal or blog that offers RSS or Atom",
    "Paste its address below",
  ],
};
/** Counted by Crossref, or nothing: never a zero that was not counted. */
const cited = (count: number | null) =>
  count == null
    ? "Not counted yet"
    : `${count.toLocaleString("en")}, counted by Crossref`;
const statuses: Record<Detail["status"], string> = {
  preprint: "Preprint, not peer reviewed",
  working_paper: "Working paper, not peer reviewed",
  published: "Published in a journal",
  unknown: "Peer review status unknown",
};
const readings = { to_read: "To read", reading: "Reading", read: "Read" };

/** "Surname, Given" names need a semicolon between people. */
const names = (authors: string[]) =>
  authors.join(authors.some((name) => name.includes(",")) ? "; " : ", ");
const dayName = (card: Card) => {
  if (!card.day) return "Date not given";
  const day = new Date(card.day + "T00:00:00");
  const text = day.toLocaleDateString("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    ...(day.getFullYear() === new Date().getFullYear()
      ? {}
      : { year: "numeric" }),
  });
  return card.dated ? text : "Received " + text + " · no date from the source";
};
const when = (seconds: number) => {
  const hours = Math.floor((Date.now() / 1000 - seconds) / 3600);
  if (hours < 1) return "Updated just now";
  if (hours < 24) return `Updated ${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  return `Updated ${days} day${days === 1 ? "" : "s"} ago`;
};

export default function Papers({ navigate, projects }: Workspace) {
  const client = useQueryClient();
  const params = new URLSearchParams(location.search);
  const tab = params.get("tab") ?? "for_you";
  const q = params.get("q") ?? "";
  const source = params.get("source") ?? "";
  const topic = params.get("topic") ?? "";
  // Classics are by citations unless another order is asked for.
  const wanted = params.get("sort") ?? "best";
  const sort = tab === "classics" && wanted === "best" ? "cited" : wanted;
  const chosen = params.get("paper") ?? "";
  const only = params.get("follow") ?? "";
  const go = (changes: Record<string, string>, replace = false) => {
    const next = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(changes))
      if (value) next.set(key, value);
      else next.delete(key);
    const text = next.toString();
    const address = "/papers" + (text ? "?" + text : "");
    // Typing does not add one history entry per letter.
    if (replace) history.replaceState(null, "", address);
    navigate(address);
  };
  const [undo, setUndo] = useState<{ id: string; title: string }>();
  const [sourcesOpen, showSources] = useState(false);
  const [following, follow] = useState(false);

  const overview = useQuery({
    queryKey: ["papers", "overview"],
    queryFn: ({ signal }) => api<Overview>("/papers", signal),
    refetchInterval: (query) =>
      query.state.data?.refresh.running ? 1000 : false,
  });
  const data = overview.data;
  const running = !!data?.refresh.running;
  const fresh = data?.follows.reduce((sum, item) => sum + item.new, 0);
  const list = useInfiniteQuery({
    queryKey: ["papers", "search", tab, q, source, topic, sort, only],
    queryFn: ({ signal, pageParam }) =>
      api<Schema["PaperResults"]>(
        "/papers/search?" +
          new URLSearchParams({
            tab,
            q,
            source,
            topic,
            sort,
            follow: only || "0",
            offset: String(pageParam),
          }),
        signal,
      ),
    initialPageParam: 0,
    getNextPageParam: (last) => {
      const next = last.offset + last.items.length;
      return next < last.total ? next : undefined;
    },
    placeholderData: keepPreviousData,
  });
  const cards = list.data?.pages.flatMap((page) => page.items) ?? [];
  // A list still loading was asked for before the change: drop it, then reread.
  const reread = async () => {
    await client.cancelQueries({ queryKey: ["papers"] });
    await client.invalidateQueries({ queryKey: ["papers"] });
  };

  const refresh = useMutation({
    mutationFn: (automatic: boolean) => post("/papers/refresh", { automatic }),
    onSuccess: reread,
  });
  // Opening the page may refresh, at most daily and never the first time.
  const asked = useRef(false);
  const { mutate } = refresh;
  useEffect(() => {
    if (!asked.current) mutate(true);
    asked.current = true;
  }, [mutate]);
  // New papers appear when a refresh ends.
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !running) void reread();
    was.current = running;
  });

  const change = useMutation({
    mutationFn: ({ id, ...body }: Change & { id: string }) =>
      post("/papers/item", { id, ...body }),
    onSuccess: reread,
  });
  const following_ = useMutation({
    mutationFn: ({ path, body }: { path: string; body: object }) =>
      post("/papers/follows" + path, body),
    onSuccess: reread,
  });
  const hide = (paper: Card) => {
    change.mutate({ id: paper.id, hidden: !paper.hidden });
    setUndo(paper.hidden ? undefined : { id: paper.id, title: paper.title });
    go({ paper: "" });
  };

  // The first paper is shown beside the list; a small screen waits for a choice.
  const selected = chosen || cards[0]?.id || "";
  const days: [string, Card[]][] = [];
  for (const card of cards) {
    const name =
      sort === "best"
        ? "Best match first"
        : sort === "cited"
          ? "Most cited first"
          : dayName(card);
    const last = days.at(-1);
    if (last?.[0] === name) last[1].push(card);
    else days.push([name, [card]]);
  }
  const followed = data?.topics.filter((item) => item.followed) ?? [];
  const chips = (
    followed.length
      ? [
          ...followed,
          ...(data?.topics.filter(
            (item) => item.id === "rates-and-macro" && !item.followed,
          ) ?? []),
        ]
      : (data?.topics.filter((item) => item.count).slice(0, 6) ?? [])
  ).concat(
    data?.topics.filter(
      (item) =>
        item.id === topic &&
        !item.followed &&
        item.id !== "rates-and-macro" &&
        followed.length,
    ) ?? [],
  );
  const errors = data?.sources.filter((item) => item.error) ?? [];

  return (
    <div className={"papers" + (chosen ? " pp-open" : "")}>
      <div className="pp-head">
        <div>
          <h1>Papers</h1>
          <p className="muted">
            New trading and finance research, matched to the work you follow.
          </p>
        </div>
        {data && (
          <div className="row">
            <span className="muted" role="status">
              {running
                ? `Refreshing: ${data.refresh.done} of ${data.refresh.total} sources`
                : data.updated_at
                  ? when(data.updated_at)
                  : data.downloaded
                    ? "No source has answered yet"
                    : "Nothing downloaded"}
            </span>
            <button
              aria-pressed={sourcesOpen}
              onClick={() => showSources(!sourcesOpen)}
            >
              Sources
            </button>
            {running ? (
              <button
                onClick={() => void post("/papers/refresh/cancel").then(reread)}
              >
                Cancel
              </button>
            ) : (
              <button
                disabled={refresh.isPending}
                onClick={() => refresh.mutate(false)}
              >
                <RefreshCw /> Refresh
              </button>
            )}
          </div>
        )}
      </div>
      {[overview.error, list.error, refresh.error, change.error]
        .filter((error) => !!error)
        .map((error) => (
          <p role="alert" key={error!.message}>
            {error!.message}
          </p>
        ))}
      {!!errors.length && !running && (
        <p role="status">
          {errors.length === 1
            ? errors[0].name + " could not be read. "
            : errors.length + " sources could not be read. "}
          What you already have is kept.
        </p>
      )}
      {sourcesOpen && data && <Sources data={data} />}

      {data && !data.downloaded && !running ? (
        <section className="panel pad stack pp-first">
          <h2>Nothing downloaded yet</h2>
          <p>
            Studio will ask arXiv, RePEc and NBER for new finance research. No
            account or key is needed. Papers are stored on this computer and no
            PDF is downloaded. After this, it refreshes at most once a day when
            you open this page.
          </p>
          <button className="primary" onClick={() => refresh.mutate(false)}>
            Download papers
          </button>
        </section>
      ) : (
        <>
          <div className="pp-tabs" role="group" aria-label="View">
            {tabs.map(([id, name]) => (
              <button
                key={id}
                aria-pressed={tab === id}
                onClick={() =>
                  go({ tab: id === "for_you" ? "" : id, paper: "" })
                }
              >
                {name}
                {id === "following" && !!fresh && (
                  <span className="pp-count">{fresh} new</span>
                )}
                {id === "reading" && !!data?.reading && (
                  <span className="pp-count">{data.reading}</span>
                )}
              </button>
            ))}
          </div>
          <div className="pp-filters">
            <input
              type="search"
              aria-label="Search papers"
              placeholder="Search titles, authors and abstracts…"
              value={q}
              onChange={(e) => go({ q: e.target.value, paper: "" }, true)}
            />
            <label>
              Source
              <select
                value={source}
                onChange={(e) => go({ source: e.target.value, paper: "" })}
              >
                <option value="">All sources</option>
                {Object.entries(sources).map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Sort
              <select
                value={sort}
                onChange={(e) =>
                  go({
                    sort: e.target.value === "best" ? "" : e.target.value,
                    paper: "",
                  })
                }
              >
                {tab !== "classics" && <option value="best">Best match</option>}
                <option value="newest">Newest</option>
                <option value="oldest">Oldest</option>
                <option value="cited">Most cited</option>
              </select>
            </label>
          </div>
          <div className="pp-topics" role="group" aria-label="Topic">
            <button
              aria-pressed={!topic}
              onClick={() => go({ topic: "", paper: "" })}
            >
              All
            </button>
            {chips.map((item) => (
              <button
                key={item.id}
                aria-pressed={topic === item.id}
                onClick={() => go({ topic: item.id, paper: "" })}
              >
                {item.name}
              </button>
            ))}
            <button className="quiet" onClick={() => follow(true)}>
              Choose what you follow
            </button>
          </div>
          {q && tab !== "following" && (
            <button
              className="quiet"
              onClick={() =>
                following_.mutate({
                  path: "",
                  body: { kind: "search", value: q },
                })
              }
            >
              Follow this search
            </button>
          )}
          {following_.error && <p role="alert">{following_.error.message}</p>}
          {tab === "following" && data && (
            <section className="stack" aria-label="Followed">
              <p className="muted">
                Authors and searches you follow. Names are matched as written:
                different people can share one, and one person can be written
                several ways.
              </p>
              {!data.follows.length && (
                <p className="muted">
                  Open a paper to follow an author, or search and follow the
                  search.
                </p>
              )}
              {data.follows.map((item) => (
                <div className="row" key={item.id}>
                  <button
                    aria-pressed={only === String(item.id)}
                    onClick={() => {
                      go({ follow: String(item.id), paper: "" });
                      following_.mutate({
                        path: "/seen",
                        body: { id: item.id },
                      });
                    }}
                  >
                    {item.kind === "author" ? "Author: " : "Search: "}
                    {item.value}
                  </button>
                  <span className="muted">
                    {item.new ? `${item.new} new · ` : ""}
                    {item.total} papers
                  </span>
                  <button
                    className="quiet"
                    aria-label={"Stop following " + item.value}
                    onClick={() => {
                      go({ follow: "", paper: "" });
                      following_.mutate({
                        path: "/remove",
                        body: { id: item.id },
                      });
                    }}
                  >
                    Stop following
                  </button>
                </div>
              ))}
            </section>
          )}
          {tab === "classics" && (
            <p className="muted">
              The most cited articles of the chosen journals, counted by
              Crossref. Not advice, and not checked by FinThesis.
            </p>
          )}
          {sort === "cited" && tab !== "classics" && (
            <p className="muted">
              Most new papers have no count yet, so they follow by date.
            </p>
          )}
          {data && !followed.length && tab === "for_you" && (
            <p className="muted">
              You follow nothing yet, so all finance papers are shown.
            </p>
          )}
          {undo && (
            <p role="status" className="row">
              Hidden: {undo.title}
              <button
                onClick={() => {
                  change.mutate({ id: undo.id, hidden: false });
                  setUndo(undefined);
                }}
              >
                Undo
              </button>
            </p>
          )}
          <div className="pp-columns">
            <section aria-label="Paper list" className="pp-list">
              {days.map(([name, items]) => (
                <div key={name}>
                  <h2>{name}</h2>
                  <ul>
                    {items.map((card) => (
                      <li key={card.id}>
                        <button
                          aria-pressed={selected === card.id}
                          onClick={() => go({ paper: card.id })}
                        >
                          <strong>{card.title}</strong>
                          <span className="muted">
                            {names(card.authors.slice(0, 4))}
                            {card.authors.length > 4 && " and others"}
                          </span>
                          <span className="pp-tags">
                            {card.topic && (
                              <span className="pp-topic">{card.topic}</span>
                            )}
                            <span>{sources[card.source]}</span>
                            {card.citations != null && (
                              <span>
                                {card.citations.toLocaleString("en")} citations
                              </span>
                            )}
                            {card.code && (
                              <span className="pp-code">
                                <Code aria-hidden="true" /> Code available
                              </span>
                            )}
                            {card.reading && (
                              <span className="pp-saved">In reading list</span>
                            )}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              {list.isPending && <p role="status">Reading papers…</p>}
              {list.isSuccess && !cards.length && (
                <p className="muted">{empty(tab, !!(q || source || topic))}</p>
              )}
              {list.hasNextPage && (
                <button onClick={() => void list.fetchNextPage()}>
                  Show more ({list.data!.pages[0].total - cards.length} left)
                </button>
              )}
            </section>
            {selected && (
              <Reader
                key={selected}
                id={selected}
                projects={projects}
                navigate={navigate}
                followAuthor={(value) =>
                  following_.mutate({
                    path: "",
                    body: { kind: "author", value },
                  })
                }
                back={() => go({ paper: "" })}
                hide={hide}
                change={(body) => change.mutate({ id: selected, ...body })}
              />
            )}
          </div>
        </>
      )}
      {following && data && (
        <Following data={data} close={() => follow(false)} />
      )}
    </div>
  );
}

function empty(tab: string, filtered: boolean) {
  if (filtered) return "No paper matches. Try fewer filters.";
  if (tab === "with_code")
    return "No paper here links to code in its abstract or comments.";
  if (tab === "reading") return "Your reading list is empty.";
  if (tab === "hidden") return "You have hidden nothing.";
  return "No paper to show yet.";
}

function Sources({ data }: { data: Overview }) {
  const client = useQueryClient();
  const reread = () => client.invalidateQueries({ queryKey: ["papers"] });
  const [picked, pick] = useState<Record<string, boolean>>({});
  const toggle = useMutation({
    mutationFn: (body: { group: string; enabled: boolean }) =>
      post("/papers/sources", body),
    onSettled: reread,
    onError: () => pick({}),
  });
  const [url, setUrl] = useState("");
  const preview = useMutation({
    mutationFn: () =>
      post<Schema["FeedPreview"]>("/papers/feeds/preview", { url }),
  });
  const add = useMutation({
    mutationFn: (address: string) => post("/papers/feeds", { url: address }),
    onSuccess: () => {
      setUrl("");
      preview.reset();
      return reread();
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => post("/papers/feeds/remove", { id }),
    onSuccess: reread,
  });
  const on = (group: Schema["PaperSwitch"]) =>
    picked[group.id] ?? group.enabled;
  return (
    <section className="panel pad stack" aria-label="Sources">
      <div className="between">
        <h2>Where papers come from</h2>
        <span className="muted">
          {data.switches.filter(on).length} on. All free, no account needed.
        </span>
      </div>
      <ul className="pp-sources">
        {data.switches.map((group) => {
          const members = data.sources.filter((s) => s.group === group.id);
          const last = Math.max(0, ...members.map((s) => s.succeeded_at ?? 0));
          const failed = members.filter((s) => s.error);
          return (
            <li key={group.id}>
              <label>
                <input
                  type="checkbox"
                  checked={on(group)}
                  onChange={(e) => {
                    const enabled = e.target.checked;
                    pick((old) => ({ ...old, [group.id]: enabled }));
                    toggle.mutate({ group: group.id, enabled });
                  }}
                />
                <strong>{group.name}</strong>
              </label>
              <span>{about[group.id][0]}</span>
              <span className="muted">{about[group.id][1]}</span>
              <span className="muted">
                {last ? when(last) : "Not read yet"}
              </span>
              {!!failed.length && on(group) && (
                <span role="alert">
                  {failed[0].name}: {failed[0].error}
                  {failed.length > 1 && ` (and ${failed.length - 1} more)`}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <form
        className="row pp-feed"
        onSubmit={(e) => {
          e.preventDefault();
          preview.mutate();
        }}
      >
        <input
          type="url"
          required
          aria-label="Feed address"
          placeholder="https://example.org/feed.xml"
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            preview.reset();
          }}
        />
        <button disabled={preview.isPending}>
          {preview.isPending ? "Reading…" : "Preview feed"}
        </button>
      </form>
      {preview.data && (
        <div className="stack">
          <strong>
            {preview.data.title}: {preview.data.count} entries
          </strong>
          <ul>
            {preview.data.titles.map((title, i) => (
              <li key={i}>{title}</li>
            ))}
          </ul>
          <button
            className="primary"
            disabled={add.isPending}
            onClick={() => add.mutate(preview.data.url)}
          >
            Add this feed
          </button>
        </div>
      )}
      {[preview.error, add.error, remove.error, toggle.error]
        .filter((error) => !!error)
        .map((error) => (
          <p role="alert" key={error!.message}>
            {error!.message}
          </p>
        ))}
      {data.feeds.map((feed) => (
        <p className="row" key={feed.id}>
          <span>
            {feed.title} <span className="muted">{feed.url}</span>
          </span>
          <button onClick={() => remove.mutate(feed.id)}>Remove feed</button>
        </p>
      ))}
      {data.notices.map((notice) => (
        <p className="muted" key={notice}>
          {notice}
        </p>
      ))}
    </section>
  );
}

function Following({ data, close }: { data: Overview; close: () => void }) {
  const client = useQueryClient();
  const [picked, pick] = useState<Record<string, boolean>>({});
  const follow = useMutation({
    mutationFn: ({ id, following }: { id: string; following: boolean }) =>
      post(`/discover/specializations/${id}/following`, { following }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["papers"] }),
    onError: (_, { id }) =>
      pick((old) => {
        const next = { ...old };
        delete next[id];
        return next;
      }),
  });
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content className="app-dialog panel pad stack">
          <Dialog.Title asChild>
            <h2>Choose what you follow</h2>
          </Dialog.Title>
          <Dialog.Description className="muted">
            This is the same list Discover uses. Discover also searches GitHub
            for what you follow when you refresh it.
          </Dialog.Description>
          <div className="pp-follow">
            {[...data.topics]
              .filter((item) => item.id !== "rates-and-macro")
              .sort((a, b) => a.name.localeCompare(b.name))
              .map((item) => (
                <label key={item.id}>
                  <input
                    type="checkbox"
                    checked={picked[item.id] ?? item.followed}
                    onChange={(e) => {
                      const following = e.target.checked;
                      // Ticks at once; a failure puts it back.
                      pick((old) => ({ ...old, [item.id]: following }));
                      follow.mutate({ id: item.id, following });
                    }}
                  />
                  {item.name}
                  <small className="muted">{item.count}</small>
                </label>
              ))}
          </div>
          {follow.error && <p role="alert">{follow.error.message}</p>}
          <Dialog.Close asChild>
            <button className="primary">Done</button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Reader({
  id,
  back,
  hide,
  change,
  projects,
  navigate,
  followAuthor,
}: {
  projects: Workspace["projects"];
  navigate: Workspace["navigate"];
  followAuthor: (name: string) => void;
  id: string;
  back: () => void;
  hide: (paper: Card) => void;
  change: (body: Change) => void;
}) {
  const paper = useQuery({
    queryKey: ["papers", "item", id],
    queryFn: ({ signal }) =>
      api<Detail>("/papers/item?" + new URLSearchParams({ id }), signal),
  });
  const [copied, setCopied] = useState("");
  const [starting, start] = useState(false);
  const discover = useMutation({
    mutationFn: async (code: Schema["PaperCode"]) =>
      code.repository ??
      (
        await post<{ id: number }>("/discover/github/repository", {
          full_name: code.name,
        })
      ).id,
    onSuccess: (repository) => navigate("/discover/repository/" + repository),
  });
  const data = paper.data;
  if (!data)
    return (
      <article aria-label="Selected paper" className="pp-reader panel pad">
        <button className="pp-back" onClick={back}>
          <ArrowLeft /> Back
        </button>
        <p role={paper.error ? "alert" : "status"}>
          {paper.error?.message ?? "Opening…"}
        </p>
      </article>
    );
  const link = data.links[0];
  const copy = (label: string, text: string) =>
    void navigator.clipboard.writeText(text).then(() => setCopied(label));
  return (
    <article aria-label="Selected paper" className="pp-reader panel pad stack">
      <button className="pp-back" onClick={back}>
        <ArrowLeft /> Back
      </button>
      <div className="between">
        <span className="muted">
          {data.arxiv_id ? "arXiv " + data.arxiv_id : sources[data.source]}
        </span>
        <span className={"pp-status pp-" + data.status}>
          {statuses[data.status]}
        </span>
      </div>
      <div>
        <h2>{data.title}</h2>
        <p className="muted">{names(data.authors) || "Authors not given"}</p>
      </div>
      <div className="row">
        <button
          aria-pressed={!!data.reading}
          onClick={() => change({ reading: data.reading ? "none" : "to_read" })}
        >
          {data.reading ? "Remove from reading list" : "Add to reading list"}
        </button>
        {data.reading && (
          <select
            aria-label="Read status"
            value={data.reading}
            onChange={(e) => change({ reading: e.target.value })}
          >
            {Object.entries(readings).map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        )}
        <a
          className="app-link"
          href={link.url}
          target="_blank"
          rel="noreferrer"
        >
          {data.source === "journals"
            ? "Open journal page"
            : `Read on ${places[data.source]}`}{" "}
          <ExternalLink aria-hidden="true" />
        </a>
        <button onClick={() => hide(data)}>
          {data.hidden ? "Restore" : "Hide"}
        </button>
      </div>
      <PaperLine id={data.id} text={data.title + "\n" + data.abstract} />
      <p className={data.abstract ? "pp-abstract" : "muted"}>
        {data.abstract || "No abstract from this source"}
      </p>
      {!!data.repositories.length && (
        <div className="pp-codebox">
          <strong>Code for this paper</strong>
          {data.repositories.map((code) => (
            <div className="pp-repo" key={code.url}>
              <a href={code.url} target="_blank" rel="noreferrer">
                {code.name}
              </a>
              <button
                disabled={discover.isPending}
                onClick={() => discover.mutate(code)}
              >
                Open in Discover
              </button>
              <small className="muted">
                Found because it is {code.how.join("; and ")}.
              </small>
            </div>
          ))}
          <small className="muted">
            A link is not a check of the code. Read it before you run it.
          </small>
          {discover.error && <p role="alert">{discover.error.message}</p>}
        </div>
      )}
      <div className="row">
        <button onClick={() => start(true)}>Start research</button>
        {!!data.authors.length && (
          <select
            aria-label="Follow an author"
            value=""
            onChange={(e) => followAuthor(e.target.value)}
          >
            <option value="">Follow an author…</option>
            {[...new Set(data.authors)].map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        )}
      </div>
      {starting && (
        <StartResearch
          paper={data}
          projects={projects}
          navigate={navigate}
          close={() => start(false)}
        />
      )}
      <dl>
        <dt>Why you see it</dt>
        <dd>{data.reason}</dd>
        <dt>Subjects</dt>
        <dd>{data.subjects.join(", ") || "Not stated"}</dd>
        {data.journal && (
          <>
            <dt>Journal</dt>
            <dd>{data.journal}</dd>
          </>
        )}
        <dt>Length</dt>
        <dd>{data.length}</dd>
        <dt>Citations</dt>
        <dd>{cited(data.citations)}</dd>
        {data.links.length > 1 && (
          <>
            <dt>Also listed</dt>
            <dd>
              {data.links.slice(1).map((other) => (
                <a
                  key={other.url}
                  href={other.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {other.source}{" "}
                </a>
              ))}
            </dd>
          </>
        )}
      </dl>
      <label>
        Your notes
        <textarea
          rows={3}
          maxLength={20000}
          placeholder="Only stored on this computer"
          defaultValue={data.note}
          onBlur={(e) => {
            if (e.target.value !== data.note) change({ note: e.target.value });
          }}
        />
      </label>
      <div className="row">
        <button className="quiet" onClick={() => copy("text", data.citation)}>
          {copied === "text" ? "Citation copied" : "Copy citation"}
        </button>
        <button className="quiet" onClick={() => copy("bib", data.bibtex)}>
          {copied === "bib" ? "BibTeX copied" : "Copy BibTeX"}
        </button>
      </div>
    </article>
  );
}

function StartResearch({
  paper,
  projects,
  navigate,
  close,
}: {
  paper: Detail;
  projects: Workspace["projects"];
  navigate: Workspace["navigate"];
  close: () => void;
}) {
  const [project, setProject] = useState(projects[0]?.id ?? "");
  const [editor, setEditor] = useState("marimo");
  const [name, setName] = useState(
    () =>
      paper.title
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .slice(0, 60)
        .replace(/^-+|-+$/g, "") || "paper",
  );
  const create = useMutation({
    mutationFn: () =>
      post<Schema["Researched"]>("/papers/research", {
        id: paper.id,
        project,
        editor,
        name,
      }),
  });
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content className="app-dialog panel pad stack">
          <Dialog.Title asChild>
            <h2>Start research</h2>
          </Dialog.Title>
          <Dialog.Description className="muted">
            A new notebook with the paper’s details, then Question, Data, Method
            and Results. Nothing is run.
          </Dialog.Description>
          {!projects.length && (
            <>
              <p>Make a project first.</p>
              <NewProject created={setProject} />
            </>
          )}
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <label>
              Project
              <select
                required
                value={project || projects[0]?.id || ""}
                onChange={(e) => setProject(e.target.value)}
              >
                {projects.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Editor
              <select
                value={editor}
                onChange={(e) => setEditor(e.target.value)}
              >
                <option value="marimo">marimo</option>
                <option value="jupyter">Jupyter</option>
              </select>
            </label>
            <label>
              Notebook name
              <input
                required
                value={name}
                pattern="[A-Za-z0-9][A-Za-z0-9_\-]{0,95}"
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            {create.error && <p role="alert">{create.error.message}</p>}
            {create.data ? (
              <p role="status">
                Created {create.data.notebook}.{" "}
                <button
                  type="button"
                  onClick={() =>
                    navigate(
                      `/projects/${project || projects[0].id}?file=` +
                        encodeURIComponent(create.data.notebook),
                    )
                  }
                >
                  Open it
                </button>
              </p>
            ) : (
              <button className="primary" disabled={create.isPending}>
                Create notebook
              </button>
            )}
          </form>
          <Dialog.Close asChild>
            <button>Close</button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
