/** The directory of every specialization, grouped as the definitions order them. */
import { artOfProfile } from "./art.ts";
import { useDiscovery } from "./context";
import { FollowButton } from "./FollowButton";
import { CategoryIcon } from "./icons";
import { grouped, specializationPath, type Schema } from "./model";
import { Link } from "./Link";
import { Picture } from "./Picture";

type Item = Schema["SpecializationSummary"];

function SpecializationCard({ item }: { item: Item }) {
  const core = item.sections.filter((section) => section.role === "core");
  return (
    <article
      className={
        "panel pad dc-spec dc-" +
        item.color +
        (item.following ? " dc-spec-on" : "")
      }
      aria-label={item.label}
    >
      <Picture art={artOfProfile(item.id)} group={item.group} />
      <div className="between">
        <h3>
          <CategoryIcon name={item.icon} />
          <Link to={specializationPath(item.id)}>{item.label}</Link>
        </h3>
        <FollowButton item={item} />
      </div>
      <p>{item.summary}</p>
      <p className="dc-spec-core">
        {core.map((section) => section.name).join(" · ")}
      </p>
      <p className="between muted dc-spec-foot">
        <span>{item.languages?.join(", ")}</span>
        <span>
          {item.following
            ? "In your refresh"
            : item.extra_requests
              ? `Adds ${item.extra_requests} searches`
              : ""}
        </span>
      </p>
    </article>
  );
}

export function Specializations() {
  const { overview } = useDiscovery();
  const items = overview?.specializations ?? [];
  const following = items.filter((item) => item.following).length;
  return (
    <div className="stack">
      <div className="between">
        <div>
          <h2>Specializations</h2>
          <p className="muted">
            Follow the work you do. Discover then searches those areas and ranks
            Explore around them.
          </p>
        </div>
        <strong>Following {following}</strong>
      </div>
      {overview?.specializations_problem && (
        <p role="alert">{overview.specializations_problem}</p>
      )}
      {!overview && <p role="status">Reading the catalogue…</p>}
      {grouped(items).map(([group, members]) => (
        <section className="stack" key={group} aria-label={group}>
          <h3>{group}</h3>
          <div className="dc-specs">
            {members.map((item) => (
              <SpecializationCard key={item.id} item={item} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
