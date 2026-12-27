/** One specialization: its sections, its views and the shared catalogue browser. */
import { Browse } from "./Browse";
import { artOfProfile, drawingsFor } from "./art.ts";
import { useDiscovery } from "./context";
import { FollowButton } from "./FollowButton";
import { Link } from "./Link";
import { Picture } from "./Picture";
import { slug, specializationPath, type Filters, type Schema } from "./model";

type Item = Schema["SpecializationSummary"];

export const VIEW_NAMES = [
  ["", "Best fit"],
  ["emerging", "Emerging"],
  ["learn", "Learn"],
  ["trending", "Trending now"],
] as const;
const ROLE_NAMES = {
  core: "Core",
  supporting: "Supporting",
  foundation: "Foundation",
} as const;

export function Specialization({
  id,
  search,
  filters,
  page,
  change,
  refresh,
}: {
  id: string;
  /** The query of the page's address, holding the section and the view. */
  search: string;
  filters: Required<Filters>;
  page: number;
  change: (next: Required<Filters>, page?: number) => void;
  refresh: (categories: string[]) => void;
}) {
  const { overview, go } = useDiscovery();
  const item = overview?.specializations?.find((s) => s.id === id);
  const params = new URLSearchParams(search);
  const view = params.get("view") ?? "";
  if (!overview) return <p role="status">Reading the catalogue…</p>;
  if (!item)
    return (
      <p role="alert">
        This specialization no longer exists.{" "}
        <Link to="/discover/specializations">All specializations</Link>
      </p>
    );
  const section = item.sections.find(
    (s) => slug(s.name) === params.get("section"),
  );
  const open = (key: string, value: string) => {
    const next = new URLSearchParams(search);
    if (value) next.set(key, value);
    else next.delete(key);
    next.delete("page");
    const text = next.toString();
    go(specializationPath(id) + (text ? "?" + text : ""));
  };
  const all = item.sections.flatMap((s) => s.categories);
  const names = new Map(overview.categories.map((c) => [c.id, c.name]));
  return (
    <div className="stack">
      <p className="muted">
        <Link to="/discover/specializations">Specializations</Link> /{" "}
        {item.group}
      </p>
      <div className="dc-banner">
        <div className="dc-banner-text">
          <div>
            <h2>{item.label}</h2>
            <p className="muted">{item.summary}</p>
          </div>
          <div className="row">
            <FollowButton item={item} />
            <button type="button" onClick={() => refresh(all)}>
              Refresh this specialization
            </button>
          </div>
        </div>
        <Picture art={artOfProfile(item.id)} group={item.group} large />
      </div>
      <div className="dc-cats" role="group" aria-label="Categories">
        {drawingsFor([...new Set(all)]).map(([category, art], i) => {
          const within = item.sections.find((s) =>
            s.categories.includes(category),
          )!;
          return (
            <button
              type="button"
              key={category}
              title={"Show the " + within.name + " section"}
              aria-pressed={section?.categories.includes(category) ?? false}
              onClick={() => open("section", slug(within.name))}
            >
              <Picture art={art} group={item.group} turn={i} />
              <span>{names.get(category) ?? category}</span>
            </button>
          );
        })}
      </div>
      <div className="dc-sections" role="group" aria-label="Sections">
        <button
          type="button"
          aria-pressed={!section}
          onClick={() => open("section", "")}
        >
          All
        </button>
        {item.sections.map((s) => (
          <button
            type="button"
            key={s.name}
            aria-pressed={section === s}
            onClick={() => open("section", slug(s.name))}
          >
            {s.name} <small>{ROLE_NAMES[s.role]}</small>
          </button>
        ))}
      </div>
      <div className="dc-tabs" role="group" aria-label="Order">
        {VIEW_NAMES.map(([key, label]) => (
          <button
            type="button"
            key={key}
            aria-pressed={view === key}
            onClick={() => open("view", key)}
          >
            {label}
          </button>
        ))}
      </div>
      {view === "trending" && overview.history_days < 7 ? (
        <div className="dc-empty">
          <h2>
            Trending starts in {7 - overview.history_days}{" "}
            {overview.history_days === 6 ? "day" : "days"}
          </h2>
          <p>
            Trending compares star counts over a week, and this computer has
            recorded {overview.history_days} days so far.
          </p>
        </div>
      ) : (
        <Browse
          key={id + view + (section?.name ?? "")}
          suggestions
          scope={{ scope: "all" }}
          fixed={{
            specializations: [id],
            categories: section?.categories,
            emerging: view === "emerging",
            learn: view === "learn",
          }}
          order={view === "trending" ? "trending7" : null}
          filters={filters}
          page={page}
          change={change}
          empty={
            view === "emerging" ? (
              <>
                <h2>Nothing emerging yet</h2>
                <p>
                  This lists matching projects created since{" "}
                  {overview.emerging_since} with a few stars. They are searched
                  only for what you follow.
                </p>
              </>
            ) : view === "learn" ? (
              <h2>No learning material in the catalogue yet</h2>
            ) : (
              <Nothing item={item} name={section?.name} refresh={refresh} />
            )
          }
        />
      )}
      {!!item.related?.length && (
        <nav className="row" aria-label="Related specializations">
          <span className="muted">Related</span>
          {item.related?.map((other) => (
            <Link key={other} className="button" to={specializationPath(other)}>
              {overview.specializations?.find((s) => s.id === other)?.label ??
                other}
            </Link>
          ))}
        </nav>
      )}
    </div>
  );
}

function Nothing({
  item,
  name,
  refresh,
}: {
  item: Item;
  name: string | undefined;
  refresh: (categories: string[]) => void;
}) {
  if (item.refreshed_at != null) return <h2>No matching repositories yet.</h2>;
  const minutes = Math.ceil(item.extra_requests / 10);
  return (
    <>
      <h2>{name ?? item.label} has not been searched yet</h2>
      {!!minutes && (
        <p>
          About {minutes} {minutes === 1 ? "minute" : "minutes"} without a
          GitHub account.
        </p>
      )}
      <button
        type="button"
        className="primary"
        onClick={() => refresh(item.sections.flatMap((s) => s.categories))}
      >
        Refresh now
      </button>
    </>
  );
}
