import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Copy,
  Download,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { api, post } from "../api";
import {
  SORTS,
  ago,
  describeError,
  emptyFilters,
  precise,
  toParams,
  toggle,
  type Category,
  type Schema,
} from "./model";
import { useDiscovery } from "./context";
import { COLORS, CategoryIcon, ICONS } from "./icons";

type Rule = Schema["Category"];

const LISTS = [
  ["topics_any", "Topics · any of", "order-book, limit-order-book"],
  ["topics_all", "Topics · all required", ""],
  ["context_topics", "Context topics · one also required", "finance"],
  ["keywords_any", "Keywords · any of", "order flow, market impact"],
  ["excluded_topics", "Excluded topics", "awesome-list"],
  ["excluded_keywords", "Excluded keywords", ""],
  ["languages", "Only these languages", "Python, Rust"],
  ["licenses", "Only these licenses (SPDX)", "MIT, Apache-2.0"],
] as const;
type ListField = (typeof LISTS)[number][0];

const split = (field: ListField, text: string) =>
  text
    .split(
      field.startsWith("keywords") || field === "excluded_keywords"
        ? /,/
        : /[,\n]/,
    )
    .map((item) => item.trim())
    .filter(Boolean)
    .map((item) =>
      field.includes("topics") ? item.toLowerCase().replace(/\s+/g, "-") : item,
    );

export function blank(): Rule {
  return {
    id: "",
    name: "",
    group: "Custom",
    description: "",
    icon: "compass",
    color: "slate",
    enabled: true,
    on_demand: false,
    revision: 1,
    topics_any: [],
    topics_all: [],
    context_topics: [],
    keywords_any: [],
    excluded_topics: [],
    excluded_keywords: [],
    repositories: [],
    shows_trading: [],
    languages: [],
    licenses: [],
    min_stars: 0,
    created_after: null,
    pushed_within_days: null,
    include_forks: false,
    include_archived: false,
    default_sort: "stars",
    search_pages: 1,
  };
}

/** The stored definition, without the counts and origin the listing adds. */
function definition(category: Category): Rule {
  const source = category as unknown as Record<string, unknown>;
  return Object.fromEntries(
    Object.entries(blank()).map(([key, value]) => [key, source[key] ?? value]),
  ) as Rule;
}

const slug = (value: string) =>
  value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 64);

function Editor({
  initial,
  creating,
  close,
}: {
  initial: Rule;
  creating: boolean;
  close: () => void;
}) {
  const { changed, overview } = useDiscovery();
  const [rule, setRule] = useState(initial);
  const [texts, setTexts] = useState(
    () =>
      Object.fromEntries(
        LISTS.map(([field]) => [field, (initial[field] ?? []).join(", ")]),
      ) as Record<ListField, string>,
  );
  const value: Rule = {
    ...rule,
    id: creating ? slug(rule.name) : rule.id,
    ...Object.fromEntries(
      LISTS.map(([field]) => [field, split(field, texts[field])]),
    ),
  };
  const clash = creating && overview?.categories.some((c) => c.id === value.id);
  const set = (change: Partial<Rule>) => setRule({ ...rule, ...change });
  const preview = useMutation({
    mutationFn: () =>
      post<Schema["RulePreview"]>("/discover/rules/preview", value),
  });
  const save = useMutation({
    mutationFn: () => post("/discover/rules", value),
    onSuccess: async () => {
      await changed();
      close();
    },
  });
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="panel dc-dialog dc-editor">
          <div className="between">
            <Dialog.Title asChild>
              <h2>{creating ? "New category" : "Edit " + initial.name}</h2>
            </Dialog.Title>
            <Dialog.Close className="icon" aria-label="Close editor">
              <X />
            </Dialog.Close>
          </div>
          <Dialog.Description className="muted">
            Discovery rules decide which repositories belong to a category.
            Exclusions win. Empty conditions restrict nothing.
          </Dialog.Description>
          <form
            className="dc-editor-body"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <div className="stack">
              <div className="dc-fields">
                <label>
                  Name
                  <input
                    required
                    maxLength={80}
                    value={rule.name}
                    onChange={(e) => set({ name: e.target.value })}
                  />
                </label>
                <label>
                  Group
                  <input
                    required
                    maxLength={60}
                    value={rule.group}
                    onChange={(e) => set({ group: e.target.value })}
                  />
                </label>
                <label className="dc-wide">
                  Description
                  <input
                    maxLength={400}
                    value={rule.description}
                    onChange={(e) => set({ description: e.target.value })}
                  />
                </label>
                <label>
                  Icon
                  <select
                    value={rule.icon}
                    onChange={(e) =>
                      set({ icon: e.target.value as Rule["icon"] })
                    }
                  >
                    {Object.keys(ICONS).map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Accent color
                  <select
                    value={rule.color}
                    onChange={(e) =>
                      set({ color: e.target.value as Rule["color"] })
                    }
                  >
                    {COLORS.map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </label>
                {LISTS.map(([field, label, hint]) => (
                  <label key={field}>
                    {label}
                    <textarea
                      rows={2}
                      placeholder={hint}
                      value={texts[field]}
                      onChange={(e) =>
                        setTexts({ ...texts, [field]: e.target.value })
                      }
                    />
                  </label>
                ))}
                <label>
                  Minimum stars
                  <input
                    type="number"
                    min={0}
                    value={rule.min_stars}
                    onChange={(e) => set({ min_stars: Number(e.target.value) })}
                  />
                </label>
                <label>
                  Pushed within (days)
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    value={rule.pushed_within_days ?? ""}
                    onChange={(e) =>
                      set({
                        pushed_within_days: e.target.value
                          ? Number(e.target.value)
                          : null,
                      })
                    }
                  />
                </label>
                <label>
                  Created after
                  <input
                    type="date"
                    value={rule.created_after ?? ""}
                    onChange={(e) =>
                      set({ created_after: e.target.value || null })
                    }
                  />
                </label>
                <label>
                  Default sort
                  <select
                    value={rule.default_sort}
                    onChange={(e) =>
                      set({
                        default_sort: e.target.value as Rule["default_sort"],
                      })
                    }
                  >
                    {(
                      ["stars", "forks", "updated", "created", "name"] as const
                    ).map((key) => (
                      <option key={key} value={key}>
                        {SORTS[key]}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Search depth (pages of 100)
                  <input
                    type="number"
                    min={1}
                    max={5}
                    value={rule.search_pages}
                    onChange={(e) =>
                      set({ search_pages: Number(e.target.value) })
                    }
                  />
                </label>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={rule.include_forks}
                    onChange={(e) => set({ include_forks: e.target.checked })}
                  />
                  Include forks
                </label>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={rule.include_archived}
                    onChange={(e) =>
                      set({ include_archived: e.target.checked })
                    }
                  />
                  Include archived
                </label>
              </div>
            </div>
            <aside className="stack dc-preview" aria-label="Rule preview">
              <button
                type="button"
                disabled={!value.id || preview.isPending}
                onClick={() => preview.mutate()}
              >
                {preview.isPending ? "Matching…" : "Preview matches"}
              </button>
              {preview.data ? (
                <>
                  <p>
                    <strong>{precise(preview.data.total)}</strong> of{" "}
                    {precise(preview.data.catalogue)} stored repositories ·{" "}
                    {precise(preview.data.unique)} in no other category
                  </p>
                  {preview.data.warnings.map((warning) => (
                    <p className="dc-warn" key={warning}>
                      {warning}
                    </p>
                  ))}
                  {preview.data.overlaps.length > 0 && (
                    <ul className="dc-overlaps" aria-label="Overlap">
                      {preview.data.overlaps.map((o) => (
                        <li key={o.category}>
                          {o.name}
                          <span>
                            {o.shared} · {Math.round(o.share * 100)}%
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <ul className="dc-matches" aria-label="Matching repositories">
                    {preview.data.sample.map((m) => (
                      <li key={m.id}>
                        <strong>{m.full_name}</strong>
                        <small>{m.matched.join(" · ")}</small>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="muted">
                  Preview runs against the local catalogue; it does not contact
                  GitHub.
                </p>
              )}
              {preview.error && (
                <p role="alert">{describeError(preview.error)}</p>
              )}
            </aside>
            <div className="row dc-wide">
              <button
                className="primary"
                disabled={save.isPending || !value.id || clash}
              >
                Save category
              </button>
              <button type="button" onClick={close}>
                Cancel
              </button>
              {clash && (
                <span role="alert">A category with this name exists.</span>
              )}
              {save.error && (
                <span role="alert">{describeError(save.error)}</span>
              )}
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Transfer() {
  const { changed } = useDiscovery();
  const [pending, setPending] = useState<string>();
  const exported = useQuery({
    queryKey: ["discover", "rules-export"],
    queryFn: () => api<{ text: string }>("/discover/rules/export"),
    enabled: false,
  });
  const load = useMutation({
    mutationFn: (replace: boolean) =>
      post<string[]>("/discover/rules/import", { text: pending, replace }),
    onSuccess: async () => {
      setPending(undefined);
      await changed();
    },
  });
  async function download() {
    const { data } = await exported.refetch();
    if (!data) return;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob([data.text], { type: "application/toml" }),
    );
    link.download = "discover-categories.toml";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  return (
    <>
      <button type="button" onClick={() => void download()}>
        <Download />
        Export
      </button>
      <label className="button">
        <Upload />
        Import
        <input
          type="file"
          accept=".toml"
          className="sr-only"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            load.reset();
            if (file && file.size <= 256 * 1024)
              void file.text().then(setPending);
          }}
        />
      </label>
      {pending !== undefined && (
        <span className="row">
          <button type="button" onClick={() => load.mutate(false)}>
            Import rules
          </button>
          {load.error && (
            <>
              <span role="alert">{describeError(load.error)}</span>
              <button type="button" onClick={() => load.mutate(true)}>
                Replace my versions
              </button>
            </>
          )}
          <button type="button" onClick={() => setPending(undefined)}>
            Cancel
          </button>
        </span>
      )}
    </>
  );
}

export function Categories({ refresh }: { refresh: (ids: string[]) => void }) {
  const { overview, changed, go } = useDiscovery();
  const [editing, edit] = useState<{ rule: Rule; creating: boolean }>();
  const [chosen, choose] = useState<string[]>([]);
  const [confirm, setConfirm] = useState("");
  const [text, setText] = useState("");
  const [closed, setClosed] = useState<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem("discover:closed-groups") ?? "[]");
    } catch {
      return [];
    }
  });
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) =>
      post("/discover/rules" + path, body),
    onSuccess: async () => {
      setConfirm("");
      await changed();
    },
  });
  if (!overview) return <p role="status">Reading categories…</p>;
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = overview.categories.filter((c) => {
    const haystack = [c.name, c.group, c.description, ...(c.topics_any ?? [])]
      .join(" ")
      .toLowerCase();
    return words.every((word) => haystack.includes(word));
  });
  const groups = [...new Set(shown.map((c) => c.group))];
  // A search opens what it found without forgetting what was collapsed.
  const fold = (group: string, open: boolean) => {
    if (words.length || open !== closed.includes(group)) return;
    const next = toggle(closed, group);
    setClosed(next);
    localStorage.setItem("discover:closed-groups", JSON.stringify(next));
  };
  const browse = (ids: string[], sort: string | null = null) =>
    go(
      "/discover" +
        toParams({
          ...emptyFilters(),
          categories: ids,
          sort: sort === "stars" ? null : (sort as never),
        }),
    );
  return (
    <div className="stack">
      <div className="between">
        <p className="muted">
          Browse categories are rules, not hand-picked lists. A repository can
          belong to several and is counted once in combined results.
        </p>
        <span className="row">
          <button
            type="button"
            className="primary"
            onClick={() => edit({ rule: blank(), creating: true })}
          >
            <Plus />
            New category
          </button>
          <Transfer />
          <button
            type="button"
            title="Re-enable built-ins and discard your changes to them. Custom categories remain."
            onClick={() =>
              confirm === "restore"
                ? action.mutate({ path: "/restore" })
                : setConfirm("restore")
            }
          >
            <RotateCcw />
            {confirm === "restore" ? "Confirm restore" : "Restore defaults"}
          </button>
        </span>
      </div>
      {overview.rules_problem && <p role="alert">{overview.rules_problem}</p>}
      {action.error && <p role="alert">{describeError(action.error)}</p>}
      {chosen.length > 0 && (
        <div className="dc-selectionbar row">
          <span>{chosen.length} selected</span>
          <button type="button" onClick={() => browse(chosen)}>
            Browse selected
          </button>
          <button type="button" onClick={() => refresh(chosen)}>
            <RefreshCw />
            Refresh selected from GitHub
          </button>
          <button type="button" onClick={() => choose([])}>
            Clear
          </button>
        </div>
      )}
      <input
        type="search"
        aria-label="Search categories"
        placeholder="Search categories by name, topic or group…"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      {!shown.length && <p className="muted">No category matches.</p>}
      {groups.map((group) => (
        <details
          // Drawn afresh when a search starts or ends, so it matches `open`.
          key={group + (words.length > 0)}
          className="dc-group"
          aria-label={group}
          open={words.length > 0 || !closed.includes(group)}
          // A search opens every group; that is not the reader unfolding it.
          onToggle={(e) => !words.length && fold(group, e.currentTarget.open)}
        >
          <summary>
            <h2>{group}</h2>
            <small className="muted">
              {shown.filter((c) => c.group === group).length}
            </small>
          </summary>
          <div className="dc-categories">
            {shown
              .filter((c) => c.group === group)
              .map((c) => (
                <article
                  key={c.id}
                  className={
                    "dc-category-card dc-" +
                    c.color +
                    (c.enabled ? "" : " dc-disabled")
                  }
                >
                  <div className="dc-card-head">
                    <span className="dc-category-icon">
                      <CategoryIcon name={c.icon} />
                    </span>
                    <button
                      type="button"
                      className="dc-category-name"
                      disabled={!c.enabled}
                      onClick={() => browse([c.id], c.default_sort)}
                    >
                      <strong>{c.name}</strong>
                      <small>
                        {c.enabled
                          ? `${precise(c.count)} repositories`
                          : "Disabled"}
                      </small>
                    </button>
                    <input
                      type="checkbox"
                      aria-label={"Select " + c.name}
                      disabled={!c.enabled}
                      checked={chosen.includes(c.id)}
                      onChange={() => choose(toggle(chosen, c.id))}
                    />
                  </div>
                  <p>{c.description}</p>
                  <small className="muted">
                    {c.origin === "custom"
                      ? "Custom · "
                      : c.origin === "override"
                        ? "Customized · "
                        : ""}
                    {c.refreshed_at
                      ? "Searched " + ago(c.refreshed_at)
                      : "Not searched yet"}
                    {c.limited > 0 &&
                      ` · top results only for ${c.limited} of ${c.queries} searches`}
                    {c.builtin_updated && " · a newer built-in version exists"}
                  </small>
                  <div className="dc-category-actions">
                    <label className="row">
                      <input
                        type="checkbox"
                        checked={c.enabled}
                        onChange={() =>
                          action.mutate({
                            path: `/${c.id}/enabled`,
                            body: { enabled: !c.enabled },
                          })
                        }
                      />
                      Enabled
                    </label>
                    <button
                      type="button"
                      className="icon"
                      aria-label={"Edit " + c.name}
                      title="Edit (built-ins are saved as your override)"
                      onClick={() =>
                        edit({ rule: definition(c), creating: false })
                      }
                    >
                      <Pencil />
                    </button>
                    <button
                      type="button"
                      className="icon"
                      aria-label={"Duplicate " + c.name}
                      title="Duplicate"
                      onClick={() =>
                        edit({
                          rule: { ...definition(c), name: c.name + " copy" },
                          creating: true,
                        })
                      }
                    >
                      <Copy />
                    </button>
                    {c.origin !== "builtin" && (
                      <button
                        type="button"
                        className="icon"
                        aria-label={
                          (c.origin === "custom" ? "Delete " : "Restore ") +
                          c.name
                        }
                        title={
                          c.origin === "custom"
                            ? "Delete custom category"
                            : "Restore the built-in definition"
                        }
                        onClick={() =>
                          confirm === c.id
                            ? action.mutate({ path: `/${c.id}/delete` })
                            : setConfirm(c.id)
                        }
                      >
                        {c.origin === "custom" ? <Trash2 /> : <RotateCcw />}
                        {confirm === c.id ? "Confirm" : ""}
                      </button>
                    )}
                  </div>
                </article>
              ))}
          </div>
        </details>
      ))}
      {editing && (
        <Editor
          initial={editing.rule}
          creating={editing.creating}
          close={() => edit(undefined)}
        />
      )}
    </div>
  );
}
