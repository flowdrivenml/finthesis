/** What Explore shows above the catalogue while nothing is filtered. */
import { useDiscovery } from "./context";
import { Link } from "./Link";
import { useSearch } from "./Browse";
import { artOfProfile } from "./art.ts";
import { emptyFilters, specializationPath } from "./model";
import { Picture } from "./Picture";
import { RepositoryCard } from "./Repositories";
import { Compass } from "lucide-react";

export function Explore() {
  const { overview, environment } = useDiscovery();
  const items = overview?.specializations ?? [];
  const followed = items.filter((item) => item.following);
  const forYou = useSearch(
    {
      filters: {
        ...emptyFilters(),
        specializations: followed.map((item) => item.id),
        sort: "fit",
      },
      environment,
      page: 1,
      page_size: 6,
      scope: "all",
      reference: "",
      relevance: "trading",
    },
    followed.length > 0,
  );
  if (!followed.length)
    return (
      <section className="panel pad between" aria-label="Specializations">
        <span>
          Follow the work you do, and Explore ranks repositories around it.
        </span>
        <Link className="button" to="/discover/specializations">
          Choose specializations
        </Link>
      </section>
    );
  const cards = forYou.data?.results ?? [];
  return (
    <>
      <section className="dc-explorer" aria-label="Your specializations">
        {followed.map((item) => (
          <Link
            key={item.id}
            className={"button dc-tile dc-" + item.color}
            to={specializationPath(item.id)}
          >
            <Picture art={artOfProfile(item.id)} group={item.group} />
            <span>
              <strong>{item.label}</strong>
              <small>
                {item.sections
                  .filter((s) => s.role === "core")
                  .map((s) => s.name)
                  .join(", ")}
              </small>
            </span>
          </Link>
        ))}
        <Link
          className="button dc-tile dc-slate"
          to="/discover/specializations"
        >
          <Compass />
          <span>
            <strong>All specializations</strong>
            <small>{items.length}</small>
          </span>
        </Link>
      </section>
      {!!cards.length && (
        <section className="stack" aria-label="For you">
          <h2>For you</h2>
          <div className="dc-grid">
            {cards.map((item) => (
              <RepositoryCard key={item.id} item={item} sort="fit" />
            ))}
          </div>
        </section>
      )}
    </>
  );
}
