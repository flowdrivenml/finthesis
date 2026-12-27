import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Compass, RefreshCw, Settings2, Square } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { EnvironmentSelect, useEnvironments } from "./Environments";
import { usePersistentState } from "./persistence";
import { Browse } from "./discover/Browse";
import { Categories } from "./discover/Categories";
import { CollectionActions, Collections } from "./discover/Collections";
import { DiscoveryContext, type Selected } from "./discover/context";
import { environmentKey, savedEnvironment } from "./discover/environment";
import { Explore } from "./discover/Explore";
import { Specialization } from "./discover/Specialization";
import { Specializations } from "./discover/Specializations";
import { RepositoryPage } from "./discover/Detail";
import { GitHubLogin } from "./discover/GitHubLogin";
import { GitHubView } from "./discover/GitHubView";
import {
  HiddenList,
  RemovalNotice,
  decide,
  type Reason,
  type Removal,
} from "./discover/Decisions";
import { SelectionTray } from "./discover/Install";
import { SafetyNotes } from "./discover/Safety";
import {
  ago,
  describeError,
  fromParams,
  toParams,
  type Card,
  type Filters,
  type Overview,
  type Schema,
} from "./discover/model";
import "./Environments.css";
import "./discover/Discover.css";

const VIEWS = [
  ["", "Explore"],
  ["specializations", "Specializations"],
  ["categories", "Categories"],
  ["collections", "Collections"],
  ["saved", "Saved"],
  ["github", "GitHub"],
] as const;
function current() {
  return location.pathname + location.search;
}

function SyncBar({
  overview,
  sync,
  start,
  stop,
}: {
  overview: Overview;
  sync: Schema["SyncStatus"];
  start: () => void;
  stop: () => void;
}) {
  const running = sync.state === "running";
  const last = sync.last_success
    ? "Updated " + ago(sync.last_success)
    : "Never synchronized";
  return (
    <div className="dc-sync" role="status" aria-label="Synchronization">
      {running ? (
        <>
          <progress
            max={Math.max(1, sync.total)}
            value={sync.done}
            aria-label="Refresh progress"
          />
          <span>
            {sync.stage ?? "Working"} · {sync.done}/{sync.total}
            {!!sync.queued && ` · ${sync.queued} categories queued`}
            {sync.retry_at &&
              ` · resumes ${new Date(sync.retry_at * 1000).toLocaleTimeString()}`}
          </span>
          <button type="button" onClick={stop}>
            <Square />
            Cancel
          </button>
        </>
      ) : (
        <>
          {!!sync.queued && <span>{sync.queued} categories queued</span>}
          <span title={sync.message ?? undefined}>
            {sync.state === "offline"
              ? "Offline · " + last.toLowerCase()
              : sync.state === "rate_limited"
                ? "GitHub rate limit · " + last.toLowerCase()
                : sync.state === "partial" || sync.state === "failed"
                  ? "Partly refreshed · " + last.toLowerCase()
                  : last}
          </span>
          <button type="button" onClick={start}>
            <RefreshCw />
            {overview.repositories ? "Refresh" : "Build catalogue"}
          </button>
        </>
      )}
    </div>
  );
}

export default function Discover(workspace: Workspace) {
  const scope = workspace.context.environment;
  const [, redraw] = useState(0);
  const client = useQueryClient();
  const segments = location.pathname.split("/").filter(Boolean);
  const view = segments[1] ?? "";
  const argument = segments[2] ?? "";
  const repository = view === "repository" ? Number(argument) : 0;
  // The list underneath an open repository keeps its URL, state and scroll.
  const list = useRef(repository ? "/discover" : current());
  const scroll = useRef(0);
  const opened = useRef(false);
  if (!repository) list.current = current();
  const listed = new URL(list.current, location.origin);
  const listView = listed.pathname.split("/")[2] ?? "";
  const listArgument = listed.pathname.split("/")[3] ?? "";
  const { filters, page } = fromParams(listed.search);
  const editing = new URLSearchParams(listed.search).get("editing") ?? "";

  const [environment, setEnvironment] = useState(() => savedEnvironment(scope));
  const environments = useEnvironments();
  const known = environments.data?.some((e) => e.id === environment);
  const target = environments.data && !known ? "standard" : environment;
  const choose = (id: string) => {
    setEnvironment(id);
    localStorage.setItem(environmentKey(scope), id);
  };
  const [selection, select] = usePersistentState<Selected[]>(
    "discover:selection:" + scope,
    [],
  );

  const [tools, setTools] = useState(
    () => localStorage.getItem("discover:tools") === "on",
  );
  const showTools = (show: boolean) => {
    setTools(show);
    localStorage.setItem("discover:tools", show ? "on" : "off");
  };

  const sync = useQuery({
    queryKey: ["discover", "sync"],
    queryFn: ({ signal }) =>
      api<Schema["SyncStatus"]>("/discover/sync", signal),
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 1500 : false,
  });
  const overview = useQuery({
    queryKey: ["discover", "overview", target],
    queryFn: ({ signal }) =>
      api<Overview>("/discover?environment=" + target, signal),
    staleTime: 30_000,
  });
  const changed = () => client.invalidateQueries({ queryKey: ["discover"] });
  // Show new entries while a refresh runs, and once it ends.
  const progress = `${sync.data?.state}:${Math.floor((sync.data?.done ?? 0) / 4)}`;
  const seen = useRef("");
  useEffect(() => {
    if (!sync.data) return;
    if (seen.current && seen.current !== progress) {
      void client.invalidateQueries({ queryKey: ["discover", "overview"] });
      void client.invalidateQueries({ queryKey: ["discover", "search"] });
    }
    seen.current = progress;
  }, [progress, sync.data, client]);

  const refresh = useMutation({
    // Tool readers also want the general searches a refresh otherwise skips.
    mutationFn: (body: { mode: string; categories?: string[] }) =>
      post<Schema["SyncStatus"]>("/discover/sync", { ...body, tools }),
    onSuccess: (status) => client.setQueryData(["discover", "sync"], status),
  });
  const cancel = useMutation({
    mutationFn: () => post<Schema["SyncStatus"]>("/discover/sync/cancel"),
    onSuccess: (status) => client.setQueryData(["discover", "sync"], status),
  });
  // Refresh stale results once per visit; a no-op until a first manual build.
  const automatic = refresh.mutate;
  useEffect(() => automatic({ mode: "stale" }), [automatic]);

  useEffect(() => {
    const pop = () => redraw((n) => n + 1);
    addEventListener("popstate", pop);
    return () => removeEventListener("popstate", pop);
  }, []);
  useLayoutEffect(() => {
    window.scrollTo(0, repository ? 0 : scroll.current);
  }, [repository]);

  function go(path: string) {
    workspace.navigate(path);
    redraw((n) => n + 1);
  }
  function open(id: number) {
    if (!repository) scroll.current = window.scrollY;
    opened.current = true;
    go("/discover/repository/" + id);
  }
  function back() {
    if (opened.current) history.back();
    else go("/discover");
  }
  function change(next: Required<Filters>, nextPage = 1) {
    const base = listed.pathname;
    let query = toParams(next, nextPage);
    // The page's own choices are not filters; a filter change keeps them.
    for (const key of ["editing", "section", "view"]) {
      const value = new URLSearchParams(listed.search).get(key);
      if (value)
        query += (query ? "&" : "?") + key + "=" + encodeURIComponent(value);
    }
    history.replaceState(null, "", base + query);
    redraw((n) => n + 1);
  }

  const [removal, setRemoval] = useState<Removal>();
  const judge = useMutation({
    mutationFn: (next: Removal & { undo?: boolean }) =>
      next.undo
        ? decide(next.id, next.previous)
        : decide(next.id, "hidden", next.reason),
    onSuccess: changed,
  });
  function remove(item: Card) {
    const next = {
      id: item.id,
      name: item.full_name,
      previous: item.decision ?? null,
      reason: null,
    };
    setRemoval(next);
    judge.mutate(next);
  }
  function explain(reason: Reason) {
    if (!removal) return;
    const next = { ...removal, reason };
    setRemoval(next);
    judge.mutate(next);
  }
  function undo() {
    if (!removal) return;
    judge.mutate(
      { ...removal, undo: true },
      { onSuccess: () => setRemoval(undefined) },
    );
  }

  // Nothing is offered for install until OSV was asked about it.
  const vet = useMutation({
    mutationFn: async (item: Selected) => {
      const checked = await post<Schema["Checked"][]>(
        "/discover/packages/safety",
        {
          packages: [
            { distribution: item.distribution, version: item.version },
          ],
        },
      ).catch(() => [
        {
          distribution: item.distribution,
          state: "unavailable" as const,
          reports: [],
        },
      ]);
      if (checked[0]?.state !== "blocked")
        select((all) => [
          ...all.filter((s) => s.distribution !== item.distribution),
          item,
        ]);
      return checked;
    },
  });
  const categories = useMemo(
    () => new Map(overview.data?.categories.map((c) => [c.id, c.name]) ?? []),
    [overview.data],
  );
  const specializations = useMemo(
    () =>
      new Map(
        overview.data?.specializations?.map((s) => [s.id, s.label]) ?? [],
      ),
    [overview.data],
  );
  const value = {
    specializations,
    overview: overview.data,
    environment: target,
    categories,
    selection,
    choose: (item: Selected) => vet.mutate(item),
    drop: (distribution: string) =>
      select((all) => all.filter((s) => s.distribution !== distribution)),
    go,
    open,
    remove,
    tools,
    showTools,
    changed,
  };
  const data = overview.data;
  const collection = data?.collections.find((c) => c.id === listArgument);
  const editingName = data?.collections.find((c) => c.id === editing)?.name;
  const update = useMutation({
    mutationFn: () => post(`/discover/collections/${editing}`, { filters }),
    onSuccess: async () => {
      await changed();
      go("/discover/collections/" + editing);
    },
  });
  const firstUse = (
    <>
      <Compass />
      <h2>Build your research catalogue</h2>
      <p>
        Discover searches GitHub with your category rules and keeps the results
        on this computer. No account is needed. GitHub allows about ten searches
        a minute without one, so the first build takes several minutes and fills
        in as it goes; you can leave this page.
      </p>
      <button
        type="button"
        className="primary"
        disabled={sync.data?.state === "running"}
        onClick={() => refresh.mutate({ mode: "full" })}
      >
        {sync.data?.state === "running"
          ? "Building the catalogue…"
          : "Build catalogue"}
      </button>
    </>
  );
  const pristine = !toParams(filters);
  const shown = listView === "for" ? "specializations" : listView;
  return (
    <DiscoveryContext.Provider value={value}>
      <div className="dc">
        <div className="dc-header">
          <div>
            <h1>Discover</h1>
            <p className="muted">
              Open research tools, searched on GitHub and kept on this computer.
            </p>
          </div>
          <div className="dc-header-tools">
            <EnvironmentSelect
              label="Target environment"
              value={target}
              onChange={choose}
            />
            {data && sync.data && (
              <SyncBar
                overview={data}
                sync={sync.data}
                start={() => refresh.mutate({ mode: "full" })}
                stop={() => cancel.mutate()}
              />
            )}
            <details className="dc-menu">
              <summary className="button icon" aria-label="Discovery settings">
                <Settings2 />
              </summary>
              <div className="panel pad stack">
                <button
                  type="button"
                  onClick={() => go("/discover/categories")}
                >
                  Edit discovery rules
                </button>
                <button
                  type="button"
                  onClick={() => refresh.mutate({ mode: "metadata" })}
                >
                  Refresh repository details
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void post("/discover/cache/clear")
                      .then(changed)
                      .catch(() => undefined)
                  }
                >
                  Clear downloaded metadata
                </button>
                <a
                  className="button"
                  href="/discover/hidden"
                  onClick={(e) => {
                    if (e.metaKey || e.ctrlKey) return;
                    e.preventDefault();
                    e.currentTarget.closest("details")!.open = false;
                    scroll.current = 0;
                    go("/discover/hidden");
                  }}
                >
                  Hidden repositories ({data?.hidden ?? 0})
                </a>
                <GitHubLogin />
                <small className="muted">
                  Clearing keeps bookmarks, collections, rules and popularity
                  history.
                </small>
              </div>
            </details>
          </div>
        </div>
        <nav className="dc-tabs" aria-label="Discover views">
          {VIEWS.map(([key, label]) => (
            <a
              key={key}
              href={"/discover" + (key ? "/" + key : "")}
              aria-current={
                (repository
                  ? shown
                  : view === "for"
                    ? "specializations"
                    : view) === key
                  ? "page"
                  : undefined
              }
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey) return;
                e.preventDefault();
                scroll.current = 0;
                go("/discover" + (key ? "/" + key : ""));
              }}
            >
              {label}
              {key === "saved" && !!data?.saved && <b>{data.saved}</b>}
            </a>
          ))}
        </nav>
        {[overview.error, refresh.error, sync.error].map(
          (error, i) =>
            error && (
              <p role="alert" key={i}>
                {describeError(error)}
              </p>
            ),
        )}
        {sync.data?.message && sync.data.state !== "complete" && (
          <p className="dc-note">{sync.data.message}</p>
        )}
        {data?.rules_problem && <p role="alert">{data.rules_problem}</p>}
        {!!repository && (
          <RepositoryPage key={repository} id={repository} back={back} />
        )}
        <div hidden={!!repository}>
          {listView === "" && (
            <div className="stack">
              {editing && (
                <div className="dc-selectionbar row">
                  <span>
                    Editing smart collection <strong>{editingName}</strong>
                  </span>
                  <button
                    type="button"
                    className="primary"
                    onClick={() => update.mutate()}
                  >
                    Update collection
                  </button>
                  <button
                    type="button"
                    onClick={() => go("/discover/collections/" + editing)}
                  >
                    Cancel
                  </button>
                  {update.error && (
                    <span role="alert">{describeError(update.error)}</span>
                  )}
                </div>
              )}
              {pristine && !!data?.repositories && (
                <>
                  <Explore />
                  <h2>Browse the catalogue</h2>
                </>
              )}
              <Browse
                suggestions
                scope={{ scope: "all" }}
                filters={filters}
                page={page}
                change={change}
                empty={firstUse}
              />
            </div>
          )}
          {listView === "specializations" && <Specializations />}
          {listView === "for" && (
            <Specialization
              id={listArgument}
              search={listed.search}
              filters={filters}
              page={page}
              change={change}
              refresh={(ids) =>
                refresh.mutate({ mode: "categories", categories: ids })
              }
            />
          )}
          {listView === "categories" && (
            <Categories
              refresh={(ids) =>
                refresh.mutate({ mode: "categories", categories: ids })
              }
            />
          )}
          {listView === "collections" && !listArgument && <Collections />}
          {listView === "collections" && listArgument && (
            <div className="stack">
              {collection ? (
                <>
                  <div className="between">
                    <div>
                      <p className="eyebrow">
                        {collection.kind === "smart"
                          ? "Smart collection"
                          : "Collection"}
                      </p>
                      <h2>{collection.name}</h2>
                    </div>
                    <CollectionActions
                      item={collection}
                      removed={() => go("/discover/collections")}
                    />
                  </div>
                  <Browse
                    key={collection.id}
                    suggestions={collection.kind === "smart"}
                    scope={{ scope: "collection", reference: collection.id }}
                    filters={filters}
                    page={page}
                    change={change}
                    placeholder="Search within this collection…"
                    empty={
                      <>
                        <h2>This collection is empty</h2>
                        <p>Open a repository and choose “Add to collection”.</p>
                      </>
                    }
                  />
                </>
              ) : (
                data && <p role="alert">This collection no longer exists.</p>
              )}
            </div>
          )}
          {listView === "saved" && (
            <Browse
              scope={{ scope: "saved" }}
              filters={filters}
              page={page}
              change={change}
              placeholder="Search your saved repositories…"
              empty={
                <>
                  <h2>Nothing saved yet</h2>
                  <p>
                    Use the bookmark on any repository. Saving is local and
                    needs no GitHub account.
                  </p>
                  <button type="button" onClick={() => go("/discover")}>
                    Explore the catalogue
                  </button>
                </>
              }
            />
          )}
          {listView === "github" && <GitHubView />}
          {listView === "hidden" && <HiddenList />}
        </div>
        <div className="dc-dock">
          {vet.data?.some((item) => item.state !== "no-report") && (
            <div className="panel dc-safety-note">
              <SafetyNotes checked={vet.data} />
              <button type="button" onClick={() => vet.reset()}>
                Close
              </button>
            </div>
          )}
          {removal && (
            <RemovalNotice
              removal={removal}
              error={judge.error}
              explain={explain}
              undo={undo}
              close={() => setRemoval(undefined)}
            />
          )}
          <SelectionTray target={target} setTarget={choose} />
        </div>
      </div>
    </DiscoveryContext.Provider>
  );
}
