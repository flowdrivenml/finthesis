import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Archive,
  Bookmark,
  Check,
  ExternalLink,
  GitFork,
  PackagePlus,
  Star,
} from "lucide-react";
import { post } from "../api";
import {
  LANGUAGE_COLORS,
  PACKAGE_STATES,
  ago,
  compact,
  describeError,
  growth,
  precise,
  type Card,
  type Sort,
} from "./model";
import { useDiscovery } from "./context";
import { OpenHere } from "./OpenHere";
import {
  HiddenLabel,
  RemoveButton,
  TradingButton,
  Why,
  verdict,
} from "./Decisions";
import { BotWarning } from "./Safety";
import { licenseOf, Notes } from "./Notes";

export function Avatar({ item, size = 36 }: { item: Card; size?: number }) {
  const [failed, fail] = useState(false);
  if (item.avatar && !failed)
    return (
      <img
        className="dc-avatar"
        width={size}
        height={size}
        loading="lazy"
        alt=""
        src={"/api/v1/discover/avatars/" + item.owner_id}
        onError={() => fail(true)}
      />
    );
  return (
    <span
      className="dc-avatar dc-monogram"
      style={{
        width: size,
        height: size,
        // A stable hue per owner; decorative only.
        ["--hue" as string]: String((item.owner_id * 47) % 360),
      }}
      aria-hidden
    >
      {item.owner.slice(0, 1).toUpperCase()}
    </span>
  );
}

export function Language({ name }: { name: string | null }) {
  if (!name) return <span className="muted">No language</span>;
  return (
    <span className="dc-language">
      <i
        style={{ background: LANGUAGE_COLORS[name] ?? "var(--text-muted)" }}
        aria-hidden
      />
      {name}
    </span>
  );
}

export function Save({ item }: { item: Card }) {
  const { changed } = useDiscovery();
  const save = useMutation({
    mutationFn: () =>
      post(`/discover/repositories/${item.id}/bookmark`, {
        saved: !item.saved,
      }),
    onSuccess: changed,
  });
  return (
    <button
      type="button"
      className="icon dc-save"
      aria-pressed={item.saved}
      aria-label={(item.saved ? "Remove bookmark " : "Save ") + item.full_name}
      title={
        save.error
          ? describeError(save.error)
          : item.saved
            ? "Saved locally · click to remove"
            : "Save locally"
      }
      disabled={save.isPending}
      onClick={() => save.mutate()}
    >
      <Bookmark fill={item.saved ? "currentColor" : "none"} />
    </button>
  );
}

export function PackageBadge({ item, short }: { item: Card; short?: boolean }) {
  const { state, distribution, installed } = item.package;
  return (
    <span className={"dc-state dc-state-" + state}>
      {state === "installed" || state === "managed" ? <Check /> : null}
      {short && state === "unchecked" ? "Not checked" : PACKAGE_STATES[state]}
      {distribution && installed ? ` · ${installed}` : ""}
    </span>
  );
}

/** The one package action a card offers. Looking up never installs. */
export function PackageAction({
  item,
  short,
}: {
  item: Card;
  short?: boolean;
}) {
  const { selection, choose, drop, changed, environment, open } =
    useDiscovery();
  const check = useMutation({
    mutationFn: () => post(`/discover/repositories/${item.id}/packages`),
    onSuccess: changed,
  });
  const { state, distribution, others } = item.package;
  if (state === "unchecked")
    return (
      <button
        type="button"
        disabled={check.isPending}
        title={
          check.error
            ? describeError(check.error)
            : "Look up this repository on PyPI"
        }
        onClick={() => check.mutate()}
      >
        {check.isPending
          ? "Checking…"
          : check.error
            ? "Retry"
            : short
              ? "Check"
              : "Find package"}
      </button>
    );
  if (!distribution || !["available", "update", "unknown"].includes(state))
    return null;
  if (others > 0)
    return (
      <button type="button" onClick={() => open(item.id)}>
        {others + 1} packages
      </button>
    );
  const chosen = selection.some((s) => s.distribution === distribution);
  return (
    <button
      type="button"
      aria-pressed={chosen}
      aria-label={
        (chosen ? "Remove " : "Add ") + distribution + " to selection"
      }
      title={
        environment === "standard"
          ? "Standard research is protected; you can create a new environment"
          : "Nothing is installed until you review the changes"
      }
      onClick={() =>
        chosen
          ? drop(distribution)
          : choose({ distribution, version: null, repository: item.full_name })
      }
    >
      {chosen ? <Check /> : <PackagePlus />}
      {chosen ? "Selected" : state === "update" ? "Update" : "Add"}
    </button>
  );
}

function Stat({
  label,
  value,
  children,
}: {
  label: string;
  value: number;
  children: React.ReactNode;
}) {
  return (
    <span title={`${precise(value)} ${label}`}>
      {children}
      <span aria-hidden>{compact(value)}</span>
      <span className="sr-only">
        {precise(value)} {label}
      </span>
    </span>
  );
}

const ROLES = {
  core: ["Core", "Core section, so it ranks first"],
  supporting: ["Supporting", "Supporting section, so it ranks after core ones"],
  foundation: ["Foundation", "Foundation section, so it ranks last"],
} as const;
const SIGNALS = {
  topic: "Topic matched",
  name: "Name contains",
  description: "Description contains",
} as const;

/** Where a repository fits a specialization, and the plain reasons. */
function FitLine({
  fit,
  category,
  specialization,
  language,
}: {
  language: string | null;
  fit: NonNullable<Card["fit"]>;
  category: string;
  specialization: string;
}) {
  const [role, reason] = ROLES[fit.role];
  return (
    <details className={"dc-fit dc-fit-" + fit.role}>
      <summary>
        <strong>{role}</strong> · {fit.section}
        {fit.language && language && ` · ${language}`}
      </summary>
      <p>
        {SIGNALS[fit.signal]}: {fit.matched}
      </p>
      <p>{reason}.</p>
      <p>
        Found in {category}, part of {specialization}.{" "}
        {fit.language
          ? "Written in a preferred language."
          : "Not in a preferred language."}
      </p>
    </details>
  );
}

export function RepositoryCard({ item, sort }: { item: Card; sort: Sort }) {
  const { open, categories, specializations } = useDiscovery();
  const href = "/discover/repository/" + item.id;
  return (
    <article className="dc-card" aria-label={item.full_name}>
      <div className="dc-card-head">
        <Avatar item={item} />
        <a
          href={href}
          className="dc-title"
          title={item.full_name}
          onClick={(event) => {
            if (event.metaKey || event.ctrlKey) return;
            event.preventDefault();
            open(item.id);
          }}
        >
          <small>{item.owner}</small>
          <strong>{item.name}</strong>
        </a>
        <span className="dc-head-actions">
          <Save item={item} />
          <RemoveButton item={item} />
        </span>
      </div>
      <p className="dc-description">
        {item.description ?? <em className="muted">No description.</em>}
      </p>
      <div className="dc-chips">
        <HiddenLabel item={item} />
        {item.archived && (
          <span className="dc-chip dc-warn">
            <Archive />
            Archived
          </span>
        )}
        {!item.fit &&
          item.categories.slice(0, 2).map((id) => (
            <span className="dc-chip dc-category" key={id}>
              {categories.get(id) ?? id}
            </span>
          ))}
        {!item.fit && item.categories.length > 2 && (
          <span
            className="dc-chip"
            title={item.categories
              .slice(2)
              .map((id) => categories.get(id) ?? id)
              .join(", ")}
          >
            +{item.categories.length - 2}
          </span>
        )}
        {item.categories.length === 0 &&
          item.topics.slice(0, 3).map((topic) => (
            <span className="dc-chip" key={topic}>
              {topic}
            </span>
          ))}
      </div>
      {item.fit && (
        <FitLine
          fit={item.fit}
          language={item.language}
          category={categories.get(item.fit.category) ?? item.fit.category}
          specialization={
            specializations.get(item.fit.specialization) ??
            item.fit.specialization
          }
        />
      )}
      <Why item={item} />
      <Notes notes={item.notes} />
      <BotWarning item={item} />
      <div className="dc-meta">
        <Language name={item.language} />
        <Stat label="stars" value={item.stars}>
          <Star />
        </Stat>
        <Stat label="forks" value={item.forks}>
          <GitFork />
        </Stat>
        {sort === "trending7" && <span>{growth(item.growth7)} / 7d</span>}
        {(sort === "trending30" || sort === "growth") && (
          <span>
            {growth(item.growth30)} / 30d
            {item.growth_percent != null && ` (${item.growth_percent}%)`}
          </span>
        )}
      </div>
      <div className="dc-meta muted">
        <span>Pushed {ago(item.pushed_at)}</span>
        <span>{licenseOf(item)}</span>
      </div>
      <div className="dc-card-foot">
        <PackageBadge item={item} short />
        <span className="row">
          <PackageAction item={item} />
          <OpenHere url={item.url} name={item.full_name} />
          <a
            className="button icon"
            href={item.url}
            target="_blank"
            rel="noreferrer"
            aria-label={"Open " + item.full_name + " on GitHub"}
          >
            <ExternalLink />
          </a>
        </span>
      </div>
    </article>
  );
}

export function RepositoryTable({
  items,
  sort,
  order,
}: {
  items: Card[];
  sort: Sort;
  order: (sort: Sort) => void;
}) {
  const { open, categories } = useDiscovery();
  const header = (value: Sort, label: string, className?: string) => (
    <th
      className={className}
      aria-sort={sort === value ? "descending" : undefined}
    >
      <button type="button" className="dc-th" onClick={() => order(value)}>
        {label}
      </button>
    </th>
  );
  return (
    <div className="panel table-wrap">
      <table className="dc-table">
        <thead>
          <tr>
            {header("name", "Repository")}
            <th>Language</th>
            <th>Category</th>
            {header("stars", "Stars")}
            {header("trending30", "30-day growth")}
            {header("forks", "Forks", "dc-optional")}
            {header("updated", "Last activity")}
            <th className="dc-optional">License</th>
            <th>Installation</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td>
                <a
                  href={"/discover/repository/" + item.id}
                  className="dc-table-name"
                  title={`${item.full_name} · ${verdict(item)}`}
                  onClick={(event) => {
                    if (event.metaKey || event.ctrlKey) return;
                    event.preventDefault();
                    open(item.id);
                  }}
                >
                  <Avatar item={item} size={22} />
                  <span>
                    <strong>{item.name}</strong>
                    <small>{item.owner}</small>
                  </span>
                </a>
                <HiddenLabel item={item} />
                <BotWarning item={item} />
              </td>
              <td>
                <Language name={item.language} />
              </td>
              <td
                className="dc-table-category"
                title={item.categories
                  .map((id) => categories.get(id) ?? id)
                  .join(", ")}
              >
                {item.categories.length
                  ? (categories.get(item.categories[0]) ?? item.categories[0]) +
                    (item.categories.length > 1
                      ? ` +${item.categories.length - 1}`
                      : "")
                  : "—"}
              </td>
              <td title={precise(item.stars)}>{compact(item.stars)}</td>
              <td>{growth(item.growth30)}</td>
              <td className="dc-optional" title={precise(item.forks)}>
                {compact(item.forks)}
              </td>
              <td>{ago(item.pushed_at)}</td>
              <td className="dc-optional">
                {item.notes?.some((n) => n.kind === "license") || item.license
                  ? licenseOf(item)
                  : "—"}
              </td>
              <td>
                <PackageBadge item={item} short />
              </td>
              <td>
                <span className="dc-actions">
                  <Save item={item} />
                  <RemoveButton item={item} />
                  {item.relevance !== "trading" && (
                    <TradingButton item={item} compact />
                  )}
                  <PackageAction item={item} short />
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
