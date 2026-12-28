import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  BookOpen,
  ExternalLink,
  GitFork,
  PackagePlus,
  Search,
  Star,
} from "lucide-react";
import { api, post } from "../api";
import {
  PACKAGE_STATES,
  TYPES,
  ago,
  describeError,
  growth,
  precise,
  type Schema,
} from "./model";
import { useDiscovery } from "./context";
import { HiddenLabel, RemoveButton, TradingButton, verdict } from "./Decisions";
import { Avatar, Language, Save } from "./Repositories";
import { OpenHere } from "./OpenHere";
import { Readme } from "./Readme";
import { BotWarning } from "./Safety";
import { licenseOf, Notes } from "./Notes";

type Detail = Schema["RepositoryDetail"];
type PackageDetail = Schema["PackageDetail"];
const TABS = [
  "Overview",
  "README",
  "Packages",
  "Releases",
  "Repository",
] as const;
type Tab = (typeof TABS)[number];

function Versions({ item, detail }: { item: PackageDetail; detail: Detail }) {
  const { environment, selection, choose, drop } = useDiscovery();
  const [open, setOpen] = useState(false);
  const [version, setVersion] = useState("");
  const environments = useQuery({
    queryKey: ["environments"],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentSummary"][]>("/environments", signal),
  });
  const python =
    environments.data?.find((e) => e.id === environment)?.python ?? "3.13";
  const info = useQuery({
    queryKey: ["package-info", item.distribution, python, false, false],
    queryFn: ({ signal }) =>
      api<Schema["PyPIProject"]>(
        `/environments/packages/${encodeURIComponent(item.distribution)}/metadata?python=${python}`,
        signal,
      ),
    enabled: open,
  });
  const chosen = selection.find((s) => s.distribution === item.distribution);
  if (item.state === "managed")
    return (
      <p className="muted">
        FinThesis manages this version to keep notebooks compatible.
      </p>
    );
  return (
    <div className="stack">
      <div className="row">
        {!open ? (
          <button type="button" onClick={() => setOpen(true)}>
            Inspect versions
          </button>
        ) : (
          <label className="row">
            Version
            <select
              aria-label={"Version of " + item.distribution}
              value={version}
              onChange={(e) => setVersion(e.target.value)}
            >
              <option value="">Latest compatible</option>
              {info.data?.versions
                ?.filter((v) => v.selectable)
                .map((v) => (
                  <option key={v.version} value={v.version}>
                    {v.version}
                  </option>
                ))}
            </select>
          </label>
        )}
        <button
          type="button"
          className="primary"
          disabled={item.state === "incompatible"}
          onClick={() =>
            choose({
              distribution: item.distribution,
              version: version || null,
              repository: detail.card.full_name,
            })
          }
        >
          <PackagePlus />
          {chosen ? "Update selection" : "Add to environment"}
        </button>
        {chosen && (
          <button type="button" onClick={() => drop(item.distribution)}>
            Remove from selection
          </button>
        )}
      </div>
      {open && info.isPending && <p role="status">Reading PyPI…</p>}
      {info.data?.available && (
        <p className="muted">
          Requires Python {info.data.requires_python ?? "not stated"} · license{" "}
          {info.data.license ?? "not stated"} ·{" "}
          {info.data.direct_dependencies?.length ?? 0} declared dependencies
        </p>
      )}
      {info.data && !info.data.available && (
        <p role="alert">{info.data.error}</p>
      )}
      <p className="muted">
        uv resolves and you review every dependency change before anything is
        installed.
      </p>
    </div>
  );
}

function Packages({ detail }: { detail: Detail }) {
  const { changed } = useDiscovery();
  const id = detail.card.id;
  const check = useMutation({
    mutationFn: () => post(`/discover/repositories/${id}/packages`),
    onSuccess: changed,
  });
  const search = `https://pypi.org/search/?q=${encodeURIComponent(detail.card.name)}`;
  return (
    <div className="stack">
      {detail.packages.map((item) => (
        <section className="panel pad stack" key={item.distribution}>
          <div className="between">
            <h3 className="mono">{item.distribution}</h3>
            <span
              className={
                "dc-state dc-state-" +
                (item.status === "confirmed" ? item.state : "unknown")
              }
            >
              {item.status === "confirmed" && item.state
                ? PACKAGE_STATES[item.state]
                : "Uncertain association"}
            </span>
          </div>
          {item.summary && <p>{item.summary}</p>}
          <p className="muted">
            {item.status === "confirmed" ? "Confirmed" : "Unconfirmed"} ·{" "}
            {item.evidence}
          </p>
          {item.status === "confirmed" && (
            <dl className="dc-facts">
              <dt>Installed</dt>
              <dd>{item.installed ?? "Not installed"}</dd>
              <dt>Latest compatible</dt>
              <dd>
                {item.compatible ??
                  (item.checked ? "No compatible wheel" : "Not checked")}
              </dd>
              <dt>Latest release</dt>
              <dd>{item.latest ?? "Not checked"}</dd>
            </dl>
          )}
          {item.status === "confirmed" ? (
            <Versions item={item} detail={detail} />
          ) : (
            <p className="muted">
              Not offered for installation. Inspect the project on PyPI before
              adding it yourself in Environments.
            </p>
          )}
          <a href={item.pypi_url} target="_blank" rel="noreferrer">
            Inspect on PyPI ↗
          </a>
        </section>
      ))}
      {!detail.packages.length && (
        <div className="dc-empty">
          <h2>
            {detail.packages_checked
              ? "No PyPI distribution found"
              : "Package not checked yet"}
          </h2>
          <p>
            {detail.packages_checked
              ? "Nothing on PyPI could be tied to this repository. It may not be a Python project, or publish under another name."
              : "Looking up reads PyPI metadata only. Nothing is installed or executed."}
          </p>
        </div>
      )}
      <div className="row">
        <button
          type="button"
          disabled={check.isPending}
          onClick={() => check.mutate()}
        >
          <Search />
          {check.isPending
            ? "Checking PyPI…"
            : detail.packages_checked
              ? "Check again"
              : "Find package and compatibility"}
        </button>
        <a href={search} target="_blank" rel="noreferrer">
          Search PyPI ↗
        </a>
      </div>
      {check.error && <p role="alert">{describeError(check.error)}</p>}
    </div>
  );
}

function ReadmeTab({ detail }: { detail: Detail }) {
  const { card } = detail;
  const readme = useQuery({
    queryKey: ["discover", "readme", card.id],
    queryFn: () =>
      post<Schema["Readme"]>(`/discover/repositories/${card.id}/readme`),
  });
  if (readme.isPending) return <p role="status">Fetching the README…</p>;
  if (readme.error)
    return (
      <div className="dc-empty">
        <h2>README unavailable</h2>
        <p>{describeError(readme.error)}</p>
        <a href={card.url} target="_blank" rel="noreferrer">
          Read it on GitHub ↗
        </a>
      </div>
    );
  if (!readme.data.html)
    return (
      <div className="dc-empty">
        <h2>No README</h2>
        <p>This repository does not publish one.</p>
      </div>
    );
  return (
    <>
      {readme.data.stale && (
        <p className="dc-note">
          Showing a cached copy. {readme.data.message ?? ""}
        </p>
      )}
      <article className="panel pad">
        <Readme html={readme.data.html} base={card.url + "/blob/HEAD/"} />
      </article>
    </>
  );
}

function Releases({ detail }: { detail: Detail }) {
  const releases = useQuery({
    queryKey: ["discover", "releases", detail.card.id],
    queryFn: () =>
      post<Schema["Release"][]>(
        `/discover/repositories/${detail.card.id}/releases`,
      ),
  });
  if (releases.isPending) return <p role="status">Fetching releases…</p>;
  if (releases.error)
    return <p role="alert">{describeError(releases.error)}</p>;
  if (!releases.data.length)
    return (
      <div className="dc-empty">
        <h2>No GitHub releases</h2>
        <p>The project may tag versions or publish only to a package index.</p>
      </div>
    );
  return (
    <div className="stack">
      {releases.data.map((release) => (
        <details className="panel pad" key={release.tag}>
          <summary>
            <strong>{release.name}</strong>{" "}
            <span className="muted">
              {release.tag} · {ago(release.published_at)}
              {release.prerelease ? " · pre-release" : ""}
            </span>
          </summary>
          <pre className="dc-notes">{release.notes ?? "No notes."}</pre>
          {release.url && (
            <a href={release.url} target="_blank" rel="noreferrer">
              Open release ↗
            </a>
          )}
        </details>
      ))}
    </div>
  );
}

function Collections({ detail }: { detail: Detail }) {
  const { overview, changed } = useDiscovery();
  const lists = overview?.collections.filter((c) => c.kind === "static") ?? [];
  const toggle = useMutation({
    mutationFn: (collection: string) =>
      post(`/discover/collections/${collection}/members`, {
        repository: detail.card.id,
        member: !detail.collections.includes(collection),
      }),
    onSuccess: changed,
  });
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: async () => {
      const { id } = await post<{ id: string }>("/discover/collections", {
        name,
        kind: "static",
      });
      await post(`/discover/collections/${id}/members`, {
        repository: detail.card.id,
        member: true,
      });
    },
    onSuccess: async () => {
      setName("");
      await changed();
    },
  });
  return (
    <details className="dc-menu">
      <summary className="button">
        Add to collection
        {detail.collections.length > 0 && ` (${detail.collections.length})`}
      </summary>
      <div className="panel pad stack">
        {lists.map((c) => (
          <label className="row" key={c.id}>
            <input
              type="checkbox"
              checked={detail.collections.includes(c.id)}
              onChange={() => toggle.mutate(c.id)}
            />
            {c.name}
          </label>
        ))}
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <input
            required
            maxLength={80}
            aria-label="New collection name"
            placeholder="New collection"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button disabled={create.isPending}>Create and add</button>
        </form>
        {(toggle.error || create.error) && (
          <p role="alert">{describeError(toggle.error ?? create.error)}</p>
        )}
      </div>
    </details>
  );
}

/** Papers linked to this repository, by the same evidence Papers shows. */
function LinkedPapers({ id }: { id: number }) {
  const { go } = useDiscovery();
  const papers = useQuery({
    queryKey: ["papers", "repository", id],
    queryFn: ({ signal }) =>
      api<Schema["RepositoryPaper"][]>("/papers/repository?id=" + id, signal),
  });
  if (!papers.data?.length) return null;
  return (
    <section className="panel pad stack" aria-label="Linked papers">
      <h3>Papers linked to this repository</h3>
      {papers.data.map((paper) => (
        <p key={paper.id}>
          <button
            className="link"
            onClick={() => go("/papers?paper=" + encodeURIComponent(paper.id))}
          >
            {paper.title}
          </button>
          <br />
          <small className="muted">
            {paper.authors.slice(0, 3).join(", ")} · {paper.how.join("; and ")}
          </small>
        </p>
      ))}
    </section>
  );
}

export function RepositoryPage({ id, back }: { id: number; back: () => void }) {
  const { environment, categories } = useDiscovery();
  const [tab, setTab] = useState<Tab>("Overview");
  const query = useQuery({
    queryKey: ["discover", "repository", id, environment],
    queryFn: ({ signal }) =>
      api<Detail>(
        `/discover/repositories/${id}?environment=${environment}`,
        signal,
      ),
  });
  const detail = query.data;
  const returnButton = (
    <button type="button" className="dc-back" onClick={back}>
      <ArrowLeft />
      Back to results
    </button>
  );
  if (query.error)
    return (
      <div className="stack">
        {returnButton}
        <p role="alert">{describeError(query.error)}</p>
      </div>
    );
  if (!detail) return <p role="status">Opening repository…</p>;
  const { card } = detail;
  return (
    <div className="dc-detail stack">
      {returnButton}
      <header className="panel pad dc-detail-head">
        <Avatar item={card} size={56} />
        <div className="stack">
          <div>
            <p className="eyebrow">{card.owner}</p>
            <h2>{card.name}</h2>
          </div>
          <p>{card.description ?? "No description."}</p>
          <div className="dc-meta">
            <Language name={card.language} />
            <span>
              <Star />
              {precise(card.stars)} stars
            </span>
            <span>
              <GitFork />
              {precise(card.forks)} forks
            </span>
            <span>Pushed {ago(card.pushed_at)}</span>
            <span>{licenseOf(card)}</span>
            {card.archived && <span className="dc-warn">Archived</span>}
            {card.unavailable && (
              <span className="dc-warn">No longer public on GitHub</span>
            )}
          </div>
          <div className="dc-chips">
            <HiddenLabel item={card} />
            {card.categories.map((key) => (
              <span className="dc-chip dc-category" key={key}>
                {categories.get(key) ?? key}
              </span>
            ))}
          </div>
          <div className="row">
            <a
              className="button"
              href={card.url}
              target="_blank"
              rel="noreferrer"
            >
              <ExternalLink />
              Open on GitHub
            </a>
            <OpenHere url={card.url} />
            {detail.homepage && (
              <a
                className="button"
                href={detail.homepage}
                target="_blank"
                rel="noreferrer"
              >
                <BookOpen />
                Website and documentation
              </a>
            )}
            <span className="row dc-save-label">
              <Save item={card} />
              {card.saved ? "Saved" : "Save"}
            </span>
            <Collections detail={detail} />
            <button type="button" onClick={() => setTab("Packages")}>
              <PackagePlus />
              Add to environment
            </button>
            <TradingButton item={card} />
            <RemoveButton item={card} text />
          </div>
          <BotWarning item={card} full />
          <Notes notes={card.notes} full />
        </div>
      </header>
      <div className="dc-tabs" role="tablist" aria-label="Repository sections">
        {TABS.map((name) => (
          <button
            type="button"
            role="tab"
            key={name}
            aria-selected={tab === name}
            onClick={() => setTab(name)}
          >
            {name}
          </button>
        ))}
      </div>
      <LinkedPapers id={id} />
      <div role="tabpanel" aria-label={tab}>
        {tab === "Overview" && (
          <div className="dc-overview">
            <section className="panel pad stack">
              <h3>Why it appears here</h3>
              <p>
                {verdict(card)}
                {(card.evidence?.length ?? 0) > 1 &&
                  ", " + card.evidence!.slice(1).join(", ")}
              </p>
              {detail.reasons.length ? (
                <dl className="dc-facts">
                  {detail.reasons.map((reason) => (
                    <div key={reason.category}>
                      <dt>
                        {categories.get(reason.category) ?? reason.category}
                      </dt>
                      <dd>{reason.matched.join(" · ")}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="muted">
                  No category rule matches. It reached the catalogue through a
                  direct search, a star import or a rule that has since changed.
                </p>
              )}
              <h3>Topics</h3>
              <div className="dc-chips dc-wrap">
                {detail.topics.length ? (
                  detail.topics.map((topic) => (
                    <span className="dc-chip" key={topic}>
                      {topic}
                    </span>
                  ))
                ) : (
                  <span className="muted">No topics.</span>
                )}
              </div>
            </section>
            <section className="panel pad stack">
              <h3>Popularity and activity</h3>
              <dl className="dc-facts">
                <dt>Stars</dt>
                <dd>{precise(card.stars)}</dd>
                <dt>7-day change</dt>
                <dd>{growth(card.growth7)}</dd>
                <dt>30-day change</dt>
                <dd>{growth(card.growth30)}</dd>
                <dt>History recorded</dt>
                <dd>{detail.history.length} days on this computer</dd>
              </dl>
              <p className="muted">
                Stars measure popularity. They say nothing about numerical
                correctness, security or suitability for your research.
              </p>
              <h3>Environment</h3>
              <p>
                {PACKAGE_STATES[card.package.state]}
                {card.package.distribution && ` · ${card.package.distribution}`}
              </p>
            </section>
          </div>
        )}
        {tab === "README" && <ReadmeTab detail={detail} />}
        {tab === "Packages" && <Packages detail={detail} />}
        {tab === "Releases" && <Releases detail={detail} />}
        {tab === "Repository" && (
          <section className="panel pad">
            <dl className="dc-facts">
              <dt>GitHub identifier</dt>
              <dd className="mono">{card.id}</dd>
              <dt>Resource type</dt>
              <dd>{TYPES[card.kind as keyof typeof TYPES]} (inferred)</dd>
              <dt>Created</dt>
              <dd>{card.created_at?.slice(0, 10) ?? "Unknown"}</dd>
              <dt>Last push</dt>
              <dd>{card.pushed_at?.slice(0, 10) ?? "Unknown"}</dd>
              <dt>First discovered here</dt>
              <dd>{card.first_seen.slice(0, 10)}</dd>
              <dt>Fork</dt>
              <dd>{card.fork ? "Yes" : "No"}</dd>
              <dt>Former names</dt>
              <dd>{detail.aliases.join(", ") || "None recorded"}</dd>
              <dt>Starred by</dt>
              <dd>{detail.starred_by.join(", ") || "No imported account"}</dd>
              <dt>Returned by searches</dt>
              <dd className="mono">{detail.found_by.join("  |  ") || "—"}</dd>
            </dl>
          </section>
        )}
      </div>
    </div>
  );
}
