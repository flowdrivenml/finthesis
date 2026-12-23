import { lazy, Suspense, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileInput, NotebookPen, Plus, Search, Upload } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { label } from "./notebooks";
import { ManageDialog, type Change } from "./templates/ManageDialog";
import { TemplateCard } from "./templates/TemplateCard";
import { fields, TemplateForm, type Mode } from "./templates/TemplateForm";
import { UseDialog } from "./templates/UseDialog";
import {
  categories,
  identity,
  searchable,
  type Draft,
  type Item,
  type Preferences,
} from "./templates/model";
import { WholeProjects } from "./projects/Starters";
import "./Templates.css";

// Notebook rendering is only downloaded when someone opens a preview.
const TemplatePreview = lazy(() =>
  import("./templates/TemplatePreview").then((m) => ({
    default: m.TemplatePreview,
  })),
);

const collections = {
  all: "All templates",
  favorites: "Favorites",
  recent: "Recently used",
  mine: "My templates",
  builtin: "Built-in",
};
const sorts = {
  recommended: "Recommended",
  recent: "Recently used",
  modified: "Recently modified",
  alphabetical: "Alphabetical",
};
const nothing: Preferences = { favorites: [], recent: [] };

function Gallery({ project, projects, navigate, select }: Workspace) {
  const source = new URLSearchParams(location.search).get("source") ?? "";
  const client = useQueryClient();
  const [collection, setCollection] = useState("all");
  const [topic, setTopic] = useState("");
  const [editor, setEditor] = useState("");
  const [sort, setSort] = useState("recommended");
  const [search, setSearch] = useState("");
  const [active, setActive] = useState("");
  const [using, setUsing] = useState<{ id: string; environment: string }>();
  const [manage, setManage] = useState<{ id: string; change: Change }>();
  const [form, setForm] = useState<{ mode: Mode; draft: Draft } | null>(
    source ? { mode: "save", draft: fields(project, source) } : null,
  );
  const origin = useRef("");
  const items = useQuery({
    queryKey: ["templates", "gallery", project],
    queryFn: ({ signal }) =>
      api<Item[]>(
        "/templates" + (project ? "?project=" + project : ""),
        signal,
      ),
  });
  const drafts = useQuery({
    queryKey: ["templates", "drafts", project],
    queryFn: ({ signal }) =>
      api<Draft[]>("/templates/drafts?project=" + project, signal),
    enabled: !!project,
  });
  const preferences = useQuery({
    queryKey: ["template-preferences"],
    queryFn: ({ signal }) => api<Preferences>("/template-preferences", signal),
  });
  const prefer = useMutation({
    mutationFn: (body: object) =>
      post<Preferences>("/template-preferences", body),
    onSuccess: (value) => client.setQueryData(["template-preferences"], value),
  });
  const { favorites, recent } = {
    favorites: preferences.data?.favorites ?? nothing.favorites!,
    recent: preferences.data?.recent ?? nothing.recent!,
  };
  function refresh() {
    void client.invalidateQueries({ queryKey: ["templates"] });
    void client.invalidateQueries({ queryKey: ["projects"] });
  }
  const all = items.data ?? [];
  const rank = (t: Item) => {
    const index = recent.indexOf(identity(t));
    return index < 0 ? recent.length : index;
  };
  const byName = (a: Item, b: Item) =>
    a.title.localeCompare(b.title) || identity(a).localeCompare(identity(b));
  const order: Record<string, (a: Item, b: Item) => number> = {
    recommended: (a, b) => a.order - b.order || byName(a, b),
    recent: (a, b) => rank(a) - rank(b) || a.order - b.order || byName(a, b),
    modified: (a, b) => (b.modified ?? 0) - (a.modified ?? 0) || byName(a, b),
    alphabetical: byName,
  };
  const query = search.trim().toLowerCase();
  const inCollection = all.filter(
    (t) =>
      collection === "all" ||
      (collection === "favorites" && favorites.includes(identity(t))) ||
      (collection === "recent" && recent.includes(identity(t))) ||
      (collection === "mine" && t.scope !== "builtin") ||
      (collection === "builtin" && t.scope === "builtin"),
  );
  const visible = inCollection
    .filter(
      (t) =>
        (!editor || editor === t.editor) &&
        (!topic || topic === t.category) &&
        searchable(t).includes(query),
    )
    .sort(order[sort]);
  const populated = Object.entries(categories).filter(([key]) =>
    all.some((t) => t.category === key),
  );
  const filtered = collection !== "all" || !!topic || !!editor || !!query;
  const find = (id?: string) => all.find((t) => identity(t) === id);
  const current = find(active);
  const position = visible.findIndex((t) => identity(t) === active);
  const begin = (mode: Mode, draft: Draft) => {
    setActive("");
    setForm({ mode, draft });
  };
  const favorite = (t: Item) =>
    prefer.mutate({
      template: identity(t),
      favorite: !favorites.includes(identity(t)),
    });
  function reset() {
    setCollection("all");
    setTopic("");
    setEditor("");
    setSearch("");
  }
  const used = find(using?.id);
  const managed = find(manage?.id);
  return (
    <div className="stack gallery">
      <div className="between">
        <div>
          <div className="eyebrow">Research library</div>
          <h1>Templates</h1>
        </div>
        {!form && (
          <div className="row">
            <button onClick={() => begin("save", fields(project))}>
              <FileInput />
              From a notebook
            </button>
            <button onClick={() => begin("import", fields(project))}>
              <Upload />
              Import notebook
            </button>
            <button
              className="primary"
              onClick={() => begin("new", fields(project))}
            >
              <Plus />
              New template
            </button>
          </div>
        )}
      </div>
      {form ? (
        <TemplateForm
          mode={form.mode}
          initial={form.draft}
          projects={projects}
          close={() => {
            setForm(null);
            if (source) navigate("/templates");
          }}
          refresh={refresh}
          navigate={navigate}
        />
      ) : (
        <>
          {(items.error || drafts.error || prefer.error) && (
            <p role="alert">
              {items.error?.message ||
                drafts.error?.message ||
                prefer.error?.message}
            </p>
          )}
          <WholeProjects navigate={navigate} />
          <h2>Single notebooks</h2>
          {!!drafts.data?.length && (
            <div className="row">
              <span className="eyebrow">Unpublished drafts</span>
              {drafts.data.map((d) => (
                <button key={d.notebook} onClick={() => begin("edit", d)}>
                  <NotebookPen />
                  {d.name} · {label[d.editor]}
                </button>
              ))}
            </div>
          )}
          <div className="tpl-toolbar">
            <div className="row">
              <label className="tpl-search">
                <Search aria-hidden="true" />
                <input
                  type="search"
                  aria-label="Search templates"
                  placeholder="Search names, topics, tags or packages"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
              <select
                aria-label="Filter by editor"
                value={editor}
                onChange={(e) => setEditor(e.target.value)}
              >
                <option value="">All editors</option>
                <option value="marimo">marimo</option>
                <option value="jupyter">JupyterLab</option>
              </select>
              <select
                aria-label="Sort templates"
                value={sort}
                onChange={(e) => setSort(e.target.value)}
              >
                {Object.entries(sorts).map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
            <div className="tpl-chips" role="group" aria-label="Collection">
              {Object.entries(collections).map(([value, name]) => (
                <button
                  key={value}
                  aria-pressed={collection === value}
                  onClick={() => setCollection(value)}
                >
                  {name}
                </button>
              ))}
              {collection === "recent" && recent.length > 0 && (
                <button
                  className="tpl-link"
                  onClick={() => prefer.mutate({ clear_recent: true })}
                >
                  Clear recent history
                </button>
              )}
            </div>
            <div className="tpl-chips" role="group" aria-label="Topic">
              <button aria-pressed={!topic} onClick={() => setTopic("")}>
                All topics
              </button>
              {populated.map(([key, [name]]) => (
                <button
                  key={key}
                  data-category={key}
                  aria-pressed={topic === key}
                  onClick={() => setTopic(topic === key ? "" : key)}
                >
                  <i aria-hidden="true" />
                  {name}
                </button>
              ))}
            </div>
          </div>
          <p className="muted" role="status">
            {items.isPending
              ? "Loading templates…"
              : `${visible.length} ${visible.length === 1 ? "template" : "templates"}`}
          </p>
          {!items.isPending && !visible.length && !items.error && (
            <div className="tpl-none">
              <p>
                {collection === "favorites" && !favorites.length
                  ? "Star a template to keep it here."
                  : collection === "recent" && !recent.length
                    ? "Templates you create notebooks from appear here."
                    : "No templates match these filters."}
              </p>
              {filtered && <button onClick={reset}>Clear filters</button>}
            </div>
          )}
          <div className="tpl-grid">
            {visible.map((t) => (
              <TemplateCard
                key={identity(t)}
                item={t}
                favorite={favorites.includes(identity(t))}
                toggleFavorite={() => favorite(t)}
                open={() => {
                  origin.current = identity(t);
                  setActive(identity(t));
                }}
                use={() =>
                  setUsing({
                    id: identity(t),
                    environment: t.preferred_environment,
                  })
                }
                duplicate={() => begin("copy", fields(project, "", t))}
              />
            ))}
          </div>
        </>
      )}
      {current && (
        <Suspense fallback={<p role="status">Opening preview…</p>}>
          <TemplatePreview
            key={identity(current) + current.fingerprint}
            item={current}
            project={project}
            environment={
              projects.find((p) => p.id === project)?.environment ?? "standard"
            }
            favorite={favorites.includes(identity(current))}
            toggleFavorite={() => favorite(current)}
            previous={
              position > 0
                ? () => setActive(identity(visible[position - 1]))
                : undefined
            }
            next={
              position >= 0 && position < visible.length - 1
                ? () => setActive(identity(visible[position + 1]))
                : undefined
            }
            close={() => setActive("")}
            use={(environment) => {
              setActive("");
              setUsing({ id: identity(current), environment });
            }}
            duplicate={() => begin("copy", fields(project, "", current))}
            act={(action) => {
              if (action === "edit")
                begin("edit", fields(project, "", current, true));
              else {
                setActive("");
                setManage({ id: identity(current), change: action });
              }
            }}
            navigate={navigate}
            restoreFocus={() =>
              document
                .querySelector<HTMLElement>(
                  `[data-template="${CSS.escape(origin.current)}"]`,
                )
                ?.focus({ preventScroll: true })
            }
          />
        </Suspense>
      )}
      {used && using && (
        <UseDialog
          item={used}
          project={project}
          projects={projects}
          environment={using.environment}
          navigate={navigate}
          select={select}
          close={() => setUsing(undefined)}
          used={(id) => prefer.mutate({ template: id, used: true })}
        />
      )}
      {managed && manage && (
        <ManageDialog
          change={manage.change}
          item={managed}
          project={project}
          close={() => setManage(undefined)}
          done={() => {
            setManage(undefined);
            refresh();
          }}
        />
      )}
    </div>
  );
}
export default function Templates(props: Workspace) {
  return <Gallery key={props.project + location.search} {...props} />;
}
