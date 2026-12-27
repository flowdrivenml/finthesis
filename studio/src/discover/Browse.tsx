import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import {
  Bookmark,
  FilterX,
  LayoutGrid,
  List,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { post, request } from "../api";
import {
  PACKAGE_STATES,
  SORTS,
  STATUSES,
  TYPES,
  chips,
  describeError,
  emptyFilters,
  facetLabel,
  toParams,
  toggle,
  within,
  type Fixed,
  type Facet,
  type Filters,
  type Schema,
  type Sort,
} from "./model";
import { useDiscovery } from "./context";
import { RepositoryCard, RepositoryTable } from "./Repositories";

export type Scope = {
  scope: "all" | "saved" | "collection" | "stars" | "ids";
  reference?: string;
  ids?: number[];
};

// The query key cancels superseded searches through the abort signal.
export function useSearch(body: Schema["SearchRequest"], enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["discover", "search", body],
    queryFn: ({ signal }) =>
      request<Schema["SearchResponse"]>("/discover/search", {
        method: "POST",
        signal,
        headers: {
          "Content-Type": "application/json",
          "X-FinThesis": "studio",
        },
        body: JSON.stringify(body),
      }),
    placeholderData: keepPreviousData,
  });
}

function Results({
  items,
  table,
  sort,
  order,
}: {
  items: Schema["Card"][];
  table: boolean;
  sort: Sort;
  order: (sort: Sort) => void;
}) {
  if (table && items.length)
    return <RepositoryTable items={items} sort={sort} order={order} />;
  return (
    <div className="dc-grid">
      {items.map((item) => (
        <RepositoryCard key={item.id} item={item} sort={sort} />
      ))}
    </div>
  );
}

function Pages({
  label,
  page,
  data,
  go,
}: {
  label: string;
  page: number;
  data: Schema["SearchResponse"] | undefined;
  go: (page: number) => void;
}) {
  const pages = data ? Math.ceil(data.total / data.page_size) : 0;
  if (pages <= 1) return null;
  return (
    <nav className="dc-pages" aria-label={label}>
      <button type="button" disabled={page <= 1} onClick={() => go(page - 1)}>
        Previous
      </button>
      <span>
        Page {page} of {pages}
      </span>
      <button
        type="button"
        disabled={page >= pages}
        onClick={() => go(page + 1)}
      >
        Next
      </button>
    </nav>
  );
}

/** General technology matching the same search, always below the trading results. */
function GeneralTools({
  body,
  table,
  order,
}: {
  body: Schema["SearchRequest"];
  table: boolean;
  order: (sort: Sort) => void;
}) {
  const [page, turn] = useState(1);
  const filters = JSON.stringify(body.filters);
  useEffect(() => turn(1), [filters]);
  const search = useSearch({ ...body, page, relevance: "tool" });
  const data = search.data;
  return (
    <section className="dc-tools" aria-label="General tools">
      <h2>General tools</h2>
      <p className="muted">
        {data
          ? `${data.total.toLocaleString("en")} without trading evidence.`
          : "Reading the catalogue…"}
      </p>
      {search.error && <p role="alert">{describeError(search.error)}</p>}
      <Results
        items={data?.results ?? []}
        table={table}
        sort={data?.sort ?? "stars"}
        order={order}
      />
      <Pages label="General tool pages" page={page} data={data} go={turn} />
    </section>
  );
}

const FACETS: [Facet, string][] = [
  ["specializations", "Specialization"],
  ["categories", "Category"],
  ["languages", "Language"],
  ["types", "Resource type · inferred"],
  ["ecosystems", "Ecosystem"],
  ["packages", "Environment"],
  ["status", "Repository status"],
  ["licenses", "License"],
];
const KNOWN: Partial<Record<Facet, string[]>> = {
  types: Object.keys(TYPES),
  status: Object.keys(STATUSES),
  packages: Object.keys(PACKAGE_STATES),
};

function FacetGroup({
  facet,
  title,
  counts,
  filters,
  change,
}: {
  facet: Facet;
  title: string;
  counts: Record<string, number>;
  filters: Required<Filters>;
  change: (next: Required<Filters>) => void;
}) {
  const { categories, specializations } = useDiscovery();
  const label = (value: string) =>
    facetLabel(facet, value, categories, specializations);
  const [all, showAll] = useState(false);
  const [text, setText] = useState("");
  const selected = filters[facet] as string[];
  const known = KNOWN[facet];
  const values = [...new Set([...Object.keys(counts), ...selected])]
    .filter((v) => label(v).toLowerCase().includes(text.toLowerCase()))
    .sort(
      (a, b) =>
        Number(selected.includes(b)) - Number(selected.includes(a)) ||
        (known
          ? known.indexOf(a) - known.indexOf(b)
          : (counts[b] ?? 0) - (counts[a] ?? 0) || a.localeCompare(b)),
    );
  const shown = all || text ? values : values.slice(0, 6);
  return (
    <details
      className="dc-facet"
      open={
        selected.length > 0 ||
        facet === "categories" ||
        facet === "languages" ||
        undefined
      }
    >
      <summary>
        {title}
        {selected.length > 0 && <b>{selected.length}</b>}
      </summary>
      {facet === "categories" && (
        <>
          <input
            aria-label="Filter category list"
            placeholder="Find a category"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          {selected.length > 1 && (
            <div
              className="dc-segment"
              role="group"
              aria-label="Category match"
            >
              {(["any", "all"] as const).map((mode) => (
                <button
                  type="button"
                  key={mode}
                  aria-pressed={filters.category_mode === mode}
                  onClick={() => change({ ...filters, category_mode: mode })}
                >
                  Match {mode}
                </button>
              ))}
            </div>
          )}
        </>
      )}
      <div className={facet === "categories" ? "dc-facet-scroll" : undefined}>
        {shown.map((value) => (
          <label key={value}>
            <input
              type="checkbox"
              checked={selected.includes(value)}
              onChange={() =>
                change({
                  ...filters,
                  [facet]: toggle(selected, value),
                })
              }
            />
            <span>{label(value)}</span>
            <em>{counts[value] ?? 0}</em>
          </label>
        ))}
        {!values.length && <p className="muted">No values</p>}
      </div>
      {!text && values.length > 6 && (
        <button type="button" className="dc-more" onClick={() => showAll(!all)}>
          {all ? "Show fewer" : `Show all ${values.length}`}
        </button>
      )}
    </details>
  );
}

function SaveSearch({ filters }: { filters: Required<Filters> }) {
  const { changed, go } = useDiscovery();
  const [name, setName] = useState<string>();
  const save = useMutation({
    mutationFn: () =>
      post<{ id: string }>("/discover/collections", {
        name,
        kind: "smart",
        filters,
      }),
    onSuccess: async ({ id }) => {
      await changed();
      go("/discover/collections/" + id);
    },
  });
  if (name === undefined)
    return (
      <button type="button" onClick={() => setName("")}>
        <Bookmark />
        Save search
      </button>
    );
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <input
        autoFocus
        required
        maxLength={80}
        aria-label="Smart collection name"
        placeholder="Collection name"
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setName(undefined)}
      />
      <button className="primary" disabled={save.isPending}>
        Create smart collection
      </button>
      <button type="button" onClick={() => setName(undefined)}>
        Cancel
      </button>
      {save.error && <span role="alert">{describeError(save.error)}</span>}
    </form>
  );
}

export function Browse({
  filters,
  page,
  change,
  scope,
  empty,
  placeholder = "Search libraries, repositories, topics and research methods…",
  extra,
  suggestions = false,
  fixed,
  order = null,
}: {
  filters: Required<Filters>;
  page: number;
  change: (next: Required<Filters>, page?: number) => void;
  scope: Scope;
  empty: React.ReactNode;
  placeholder?: string;
  extra?: React.ReactNode;
  /** A view that suggests repositories, so only trading ones by default. */
  suggestions?: boolean;
  /** Conditions the page owns. They are sent with every query and are never shown as chips. */
  fixed?: Fixed;
  /** The order when the reader chose none. */
  order?: Sort | null;
}) {
  const {
    environment,
    categories,
    specializations,
    overview,
    go,
    tools,
    showTools,
  } = useDiscovery();
  const [text, setText] = useState(filters.q);
  const [view, setView] = useState(() =>
    localStorage.getItem("discover:view") === "table" ? "table" : "gallery",
  );
  const [panel, showPanel] = useState(false);
  const latest = useRef({ filters, change });
  latest.current = { filters, change };
  // Follow navigation and chips; typing reaches the URL after a short pause.
  useEffect(() => setText(filters.q), [filters.q]);
  useEffect(() => {
    if (text === latest.current.filters.q) return;
    const timer = setTimeout(
      () => latest.current.change({ ...latest.current.filters, q: text }),
      120,
    );
    return () => clearTimeout(timer);
  }, [text]);
  const merged = within({ ...filters, sort: filters.sort ?? order }, fixed);
  const body: Schema["SearchRequest"] = {
    filters: merged,
    environment,
    page,
    page_size: 24,
    scope: scope.scope,
    reference: scope.reference ?? "",
    ids: scope.ids,
    relevance: "trading",
  };
  // The query key cancels superseded searches through the abort signal.
  const search = useSearch(body);
  const data = search.data;
  const matching = data?.tools ?? 0;
  const active = chips(filters, categories, specializations);
  const sort: Sort = data?.sort ?? "stars";
  const reset = () => change({ ...emptyFilters(), sort: filters.sort });
  return (
    <div className={"dc-browse" + (panel ? " dc-panel-open" : "")}>
      <div className="dc-searchbar">
        <Search aria-hidden />
        <input
          type="search"
          aria-label="Search the catalogue"
          placeholder={placeholder}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      <div className="dc-toolbar">
        <button
          type="button"
          className="dc-filter-toggle"
          aria-expanded={panel}
          onClick={() => showPanel(!panel)}
        >
          <SlidersHorizontal />
          Filters
        </button>
        <span className="dc-count" role="status">
          {data
            ? `${data.total.toLocaleString("en")} ${data.total === 1 ? "repository" : "repositories"}`
            : "Reading the catalogue…"}
        </span>
        <span className="dc-chiprow" aria-label="Active filters">
          {active.map((chip) => (
            <button
              type="button"
              key={chip.key}
              className="dc-filter-chip"
              aria-label={"Remove filter " + chip.label}
              onClick={() => change(chip.remove)}
            >
              {chip.label}
              <X />
            </button>
          ))}
          {active.length > 0 && (
            <button type="button" className="dc-more" onClick={reset}>
              Clear all
            </button>
          )}
        </span>
        <span className="row dc-view">
          {extra}
          {suggestions && (
            <label className="row dc-switch">
              <input
                type="checkbox"
                role="switch"
                checked={tools}
                onChange={(e) => showTools(e.target.checked)}
              />
              Show general tools
            </label>
          )}
          {scope.scope === "all" && (active.length > 0 || fixed) && (
            <SaveSearch filters={merged} />
          )}
          <select
            aria-label="Sort by"
            value={filters.sort ?? sort}
            onChange={(e) =>
              change({ ...filters, sort: e.target.value as Sort })
            }
          >
            {(Object.keys(SORTS) as Sort[])
              .filter(
                (value) =>
                  (value !== "relevance" || filters.q) &&
                  (value !== "fit" || merged.specializations.length),
              )
              .map((value) => (
                <option key={value} value={value}>
                  {SORTS[value]}
                </option>
              ))}
          </select>
          <span className="dc-segment" role="group" aria-label="Layout">
            {(
              [
                ["gallery", LayoutGrid, "Gallery view"],
                ["table", List, "Table view"],
              ] as const
            ).map(([value, Icon, label]) => (
              <button
                type="button"
                key={value}
                aria-label={label}
                aria-pressed={view === value}
                onClick={() => {
                  setView(value);
                  localStorage.setItem("discover:view", value);
                }}
              >
                <Icon />
              </button>
            ))}
          </span>
        </span>
      </div>
      <div className="dc-notes">
        {!!data?.bots_left_out && (
          <p className="dc-note">
            {data.bots_left_out} trading{" "}
            {data.bots_left_out === 1 ? "bot is" : "bots are"} not suggested
            here. Open a bot category or search by name.
          </p>
        )}
        {!!data?.results.some((item) => item.bot) &&
          !["name", "updated", "created"].includes(sort) && (
            <p className="dc-note">
              Bots are ordered by recent activity, after other repositories, not
              by stars or forks. Those can be bought, and scam bots often show
              many.
            </p>
          )}
        {overview?.specializations
          ?.filter((item) => merged.specializations.includes(item.id))
          .flatMap((item) => item.links ?? [])
          .map((link) => (
            <p className="dc-note" key={link.name}>
              <button
                type="button"
                className="dc-more"
                onClick={() =>
                  go(
                    "/discover" +
                      toParams({
                        ...emptyFilters(),
                        categories: link.categories,
                      }),
                  )
                }
              >
                {link.name}
              </button>{" "}
              are kept out of this list and opened separately.
            </p>
          ))}
        {(sort === "trending7" ||
          sort === "trending30" ||
          sort === "growth") && (
          <p className="dc-note">
            {sort === "growth"
              ? "Fastest growing ranks 30-day star change relative to the earlier count, for repositories that had at least 50 stars."
              : `Trending ranks the change in stars over ${sort === "trending7" ? 7 : 30} days.`}{" "}
            History is recorded on this computer from each refresh
            {overview ? ` (${overview.history_days} days so far)` : ""}.
            Repositories without enough history show “—” and sort last.
          </p>
        )}
      </div>
      <aside className="dc-facets" aria-label="Filters">
        {FACETS.filter(
          // A page that owns the specialization does not offer to change it.
          ([facet]) =>
            facet !== "specializations" || (scope.scope === "all" && !fixed),
        ).map(([facet, title]) => (
          <FacetGroup
            key={facet}
            facet={facet}
            title={title}
            counts={
              facet === "specializations"
                ? Object.fromEntries(
                    (overview?.specializations ?? []).map((item) => [
                      item.id,
                      item.count,
                    ]),
                  )
                : (data?.facets[facet] ?? {})
            }
            filters={filters}
            change={change}
          />
        ))}
        <div className="dc-facet dc-ranges">
          <label>
            Minimum stars
            <select
              value={filters.min_stars}
              onChange={(e) =>
                change({ ...filters, min_stars: Number(e.target.value) })
              }
            >
              {[...new Set([0, 50, 100, 500, 1000, 5000, filters.min_stars])]
                .sort((a, b) => a - b)
                .map((value) => (
                  <option key={value} value={value}>
                    {value ? value.toLocaleString("en") + "+" : "Any"}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Updated within
            <select
              value={filters.updated_within}
              onChange={(e) =>
                change({ ...filters, updated_within: Number(e.target.value) })
              }
            >
              {[...new Set([0, 30, 90, 180, 365, filters.updated_within])]
                .sort((a, b) => a - b)
                .map((value) => (
                  <option key={value} value={value}>
                    {value ? value + " days" : "Any time"}
                  </option>
                ))}
            </select>
          </label>
        </div>
      </aside>
      <div className="dc-results" aria-busy={search.isFetching}>
        {search.error && <p role="alert">{describeError(search.error)}</p>}
        {data?.problem && <p role="alert">{data.problem}</p>}
        {suggestions &&
          !tools &&
          matching > 0 &&
          (active.length > 0 || !data?.total) && (
            <p className="dc-note">
              {matching.toLocaleString("en")} general{" "}
              {matching === 1 ? "tool also matches" : "tools also match"}.{" "}
              <button
                type="button"
                className="dc-more"
                onClick={() => showTools(true)}
              >
                Show them
              </button>
            </p>
          )}
        {data && !data.results.length && !data.problem && (
          <div className="dc-empty">
            {active.length > 0 || matching > 0 ? (
              <>
                <FilterX />
                <h2>No matching repositories</h2>
                <p>
                  Nothing about trading in the local catalogue satisfies this.
                  Remove a filter, or search GitHub directly.
                </p>
                {active.length > 0 && (
                  <button type="button" onClick={reset}>
                    Clear all filters
                  </button>
                )}
              </>
            ) : (
              empty
            )}
          </div>
        )}
        <Results
          items={data?.results ?? []}
          table={view === "table"}
          sort={sort}
          order={(value) => change({ ...filters, sort: value })}
        />
        <Pages
          label="Result pages"
          page={page}
          data={data}
          go={(next) => change(filters, next)}
        />
        {suggestions && tools && (
          <GeneralTools
            body={body}
            table={view === "table"}
            order={(value) => change({ ...filters, sort: value })}
          />
        )}
      </div>
    </div>
  );
}
