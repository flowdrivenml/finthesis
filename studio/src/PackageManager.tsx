import { useEffect, useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post } from "./api";
import type { components } from "./schema";
import {
  IMPORT_ALIASES,
  formatSize,
  explainFailure,
  normalizeName,
  packageStatus,
  recentNames,
  parseRequirements,
  requirementName,
} from "./packages";

type Schema = components["schemas"];
export type Pending = {
  name: string;
  requirement: string;
  remove?: boolean;
  upgrade?: boolean;
  /** The user chose to remove the saved version constraint. */
  unconstrain?: boolean;
};
const root = "/environments";

/** A saved requirement as words: absent, unrestricted or its constraint. */
function describe(requirement: string | null | undefined): string {
  if (!requirement) return "Not required directly";
  return /[<>=~!]/.test(requirement) ? requirement : "Unrestricted";
}

/** What this selection would do, without promising a change that will not happen. */
function pendingStatus(
  pending: Pending,
  installed: ReadonlyMap<string, string>,
  managed: ReadonlySet<string>,
) {
  if (!installed.has(pending.name)) return "Install";
  const unchanged =
    !pending.upgrade && normalizeName(pending.requirement) === pending.name;
  return unchanged
    ? packageStatus(pending.name, installed, managed)
    : `Change from ${installed.get(pending.name)}`;
}

/** Add or replace one selection; a package is never pending twice. */
export function addPending(list: Pending[], item: Pending): Pending[] {
  return [...list.filter((other) => other.name !== item.name), item];
}

function useDebounced(value: string, delay = 200) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}

const NONE: ReadonlySet<string> = new Set();
const RECENT_KEY = "finthesis:recent-packages";

function PackageSearch({
  installed,
  managed,
  python,
  offline,
  add,
}: {
  installed: Map<string, string>;
  managed: ReadonlySet<string>;
  python: string;
  offline: boolean;
  add: (items: Pending[]) => void;
}) {
  const [text, setText] = useState("");
  const [picked, setPicked] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [choice, setChoice] = useState("compatible");
  const [prereleases, setPrereleases] = useState(false);
  const list = useId();
  const [recent, setRecent] = useState(() =>
    recentNames(localStorage.getItem(RECENT_KEY)),
  );
  const remember = (names: string[]) => {
    const next = recentNames(localStorage.getItem(RECENT_KEY), names);
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
    setRecent(next);
  };
  const bare = /^[A-Za-z0-9._-]+$/.test(text.trim()) ? text.trim() : "";
  const query = useDebounced(bare);
  // Keyed by query, so a slow earlier response cannot replace current results.
  const search = useQuery({
    queryKey: ["package-search", query, offline],
    queryFn: ({ signal }) =>
      api<Schema["PackageSearchResponse"]>(
        `${root}/packages/search?q=${encodeURIComponent(query)}&offline=${offline}&limit=10`,
        signal,
      ),
    enabled: query.length > 1 && open,
    staleTime: 60_000,
    refetchInterval: (state) =>
      state.state.data?.state === "refreshing" ? 2000 : false,
  });
  const info = useQuery({
    queryKey: ["package-info", picked, python, offline, prereleases],
    queryFn: ({ signal }) =>
      api<Schema["PyPIProject"]>(
        `${root}/packages/${encodeURIComponent(picked)}/metadata?python=${python}&offline=${offline}&include_prereleases=${prereleases}`,
        signal,
      ),
    enabled: !!picked,
    staleTime: 300_000,
    retry: false,
  });
  const refresh = useMutation({
    mutationFn: () => post(root + "/packages/refresh"),
    onSuccess: () => search.refetch(),
  });
  const alias = IMPORT_ALIASES[bare.toLowerCase()];
  const found = search.data && query === bare ? search.data.results : [];
  const options = [
    ...(alias ? [{ name: alias, note: `provides “${bare}”` }] : []),
    ...found
      .filter((item) => item.name !== alias)
      .map((item) => ({
        name: item.name,
        note: item.fuzzy ? "similar name" : item.category,
      })),
  ];
  const select = (name: string) => {
    setPicked(name);
    setText(name);
    setChoice("compatible");
    setOpen(false);
    setActive(-1);
  };
  const clear = () => {
    setText("");
    setPicked("");
    setOpen(false);
  };
  const submit = () => {
    const name = normalizeName(picked);
    if (picked) {
      const version =
        choice === "stable"
          ? info.data?.latest_stable
          : choice === "compatible"
            ? null
            : choice;
      add([
        {
          name,
          requirement: version ? `${picked}==${version}` : picked,
        },
      ]);
      remember([name]);
    } else {
      const items = parseRequirements(text).map((requirement) => ({
        name: requirementName(requirement),
        requirement,
      }));
      add(items);
      remember(items.map((item) => item.name));
    }
    clear();
  };
  const current = picked ? installed.get(normalizeName(picked)) : undefined;
  const isManaged = !!picked && managed.has(normalizeName(picked));
  const status = (name: string) => packageStatus(name, installed, managed);
  const selectable = info.data?.versions?.filter((v) => v.selectable) ?? [];
  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        if (text.trim()) submit();
      }}
    >
      <div className="row env-search">
        <div className="env-combobox">
          <input
            role="combobox"
            aria-label="Package names"
            aria-expanded={open && options.length > 0}
            aria-controls={list}
            aria-autocomplete="list"
            aria-activedescendant={
              active >= 0 ? `${list}-${active}` : undefined
            }
            autoComplete="off"
            placeholder="Search packages or type numpy>=2"
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setPicked("");
              setOpen(true);
              setActive(-1);
            }}
            onBlur={() => setOpen(false)}
            onKeyDown={(event) => {
              if (event.key === "Escape") setOpen(false);
              else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                setOpen(true);
                const step = event.key === "ArrowDown" ? 1 : -1;
                setActive((i) =>
                  options.length
                    ? (Math.max(i, step > 0 ? -1 : 0) + step + options.length) %
                      options.length
                    : -1,
                );
              } else if (event.key === "Enter" && open && options[active]) {
                event.preventDefault();
                select(options[active].name);
              }
            }}
          />
          {open && bare.length > 1 && (
            <ul id={list} role="listbox" aria-label="Package suggestions">
              {options.map((option, i) => (
                <li
                  key={option.name}
                  id={`${list}-${i}`}
                  role="option"
                  aria-selected={i === active}
                  // Keep focus in the input until the choice is made.
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => select(option.name)}
                >
                  <strong>{option.name}</strong>
                  <span className="muted">{option.note}</span>
                  {status(option.name) && (
                    <span className="env-ready">{status(option.name)}</span>
                  )}
                </li>
              ))}
              {!options.length && (
                <li className="muted">
                  {search.isFetching || query !== bare
                    ? "Searching…"
                    : (search.data?.message ?? "No matching packages.")}
                </li>
              )}
              {search.data?.message && options.length > 0 && (
                <li className="muted">{search.data.message}</li>
              )}
            </ul>
          )}
        </div>
        <select
          aria-label="Version"
          disabled={!picked}
          value={choice}
          onChange={(event) => setChoice(event.target.value)}
        >
          <option value="compatible">Latest compatible</option>
          {info.data?.latest_stable && (
            <option value="stable">
              Latest stable · {info.data.latest_stable}
            </option>
          )}
          {selectable.map((v) => (
            <option key={v.version} value={v.version}>
              {v.version}
              {v.pre_release ? " · pre-release" : ""}
            </option>
          ))}
        </select>
        <button className="primary" disabled={!text.trim()}>
          Add
        </button>
      </div>
      {!text && recent.length > 0 && (
        <div className="row" aria-label="Recent packages">
          <span className="muted">Recent</span>
          {recent.map((name) => (
            <button type="button" key={name} onClick={() => select(name)}>
              {name}
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              localStorage.removeItem(RECENT_KEY);
              setRecent([]);
            }}
          >
            Clear recent
          </button>
        </div>
      )}
      {search.data?.state !== "ready" && open && !offline && (
        <button
          type="button"
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => refresh.mutate()}
        >
          Refresh package index
        </button>
      )}
      {picked && (
        <div className="env-package-info">
          {isManaged && (
            <span role="note">
              {status(picked)}. FinThesis keeps this version so notebooks and
              the application stay compatible. Adding it changes nothing, and
              another version is refused at review.
            </span>
          )}
          {info.isPending && <span role="status">Reading {picked}…</span>}
          {info.data && !info.data.available && (
            <span role="alert">
              {offline
                ? "Package information is unavailable offline."
                : `No information for ${picked}: ${info.data.error}`}
            </span>
          )}
          {info.data?.available && (
            <>
              <span>
                <strong>{info.data.name}</strong> {info.data.summary}
              </span>
              <span className="muted">
                {current ? `Installed ${current}` : "Not installed"} · latest
                stable {info.data.latest_stable ?? "none"} · compatible with
                Python {python}: {info.data.latest_compatible ?? "no wheel"}
                {info.data.requires_python &&
                  ` · requires Python ${info.data.requires_python}`}
              </span>
              <span className="row">
                <label className="row">
                  <input
                    type="checkbox"
                    checked={prereleases}
                    onChange={(e) => setPrereleases(e.target.checked)}
                  />
                  Show pre-releases
                </label>
                <a href={info.data.pypi_url} target="_blank" rel="noreferrer">
                  PyPI ↗
                </a>
                <span className="muted">uv confirms compatibility</span>
              </span>
            </>
          )}
        </div>
      )}
    </form>
  );
}

export function PackageManager({
  environment,
  python,
  installed,
  managed = NONE,
  requested,
  pending,
  setPending,
  inUse,
  disabled,
}: {
  environment: string;
  python: string;
  installed: Map<string, string>;
  managed?: ReadonlySet<string>;
  requested: string[];
  pending: Pending[];
  setPending: (next: (current: Pending[]) => Pending[]) => void;
  inUse: string[];
  disabled: boolean;
}) {
  const path = root + "/" + environment;
  const client = useQueryClient();
  const [offline, setOffline] = useState(false);
  const request = {
    requirements: pending.filter((p) => !p.remove).map((p) => p.requirement),
    remove: pending.filter((p) => p.remove).map((p) => p.name),
    upgrade: pending.filter((p) => p.upgrade && !p.remove).map((p) => p.name),
    unconstrain: pending
      .filter((p) => p.unconstrain && !p.remove)
      .map((p) => p.name),
    offline,
  };
  const signature = JSON.stringify(request);
  // Saved requirements that carry a constraint, by exact distribution name.
  const saved = new Map(
    requested
      .filter((item) => /[<>=~!]/.test(item))
      .map((item) => [requirementName(item), item]),
  );
  const preview = useMutation({
    mutationFn: async (submitted: string) => ({
      submitted,
      plan: await post<Schema["PackagePreview"]>(
        path + "/packages/preview",
        JSON.parse(submitted) as typeof request,
      ),
    }),
  });
  // A plan is only shown for exactly the selections it resolved.
  const plan =
    preview.data?.submitted === signature ? preview.data.plan : undefined;
  const apply = useMutation({
    mutationFn: (plan_id: string) =>
      post<Schema["ApplyResult"]>(path + "/packages/apply", { plan_id }),
    onSuccess: async () => {
      setPending(() => []);
      preview.reset();
      await client.invalidateQueries({ queryKey: ["environments"] });
    },
  });
  const busy = preview.isPending || apply.isPending;
  const progress = useQuery({
    queryKey: ["uv-stage"],
    queryFn: ({ signal }) => api<string | null>(root + "/progress", signal),
    refetchInterval: busy ? 500 : false,
    enabled: busy,
  });
  const edit = (name: string, change: Partial<Pending>) =>
    setPending((current) =>
      current.map((p) => (p.name === name ? { ...p, ...change } : p)),
    );
  const error = apply.error ?? preview.error;
  return (
    <section className="env-install stack" aria-label="Package changes">
      <PackageSearch
        installed={installed}
        managed={managed}
        python={python}
        offline={offline}
        add={(items) => {
          apply.reset();
          setPending((current) => items.reduce(addPending, current));
        }}
      />
      <label className="row">
        <input
          type="checkbox"
          checked={offline}
          onChange={(e) => setOffline(e.target.checked)}
        />
        Offline · cached packages only
      </label>
      {pending.length > 0 && (
        <fieldset disabled={busy || disabled} className="stack">
          <ul className="env-pending" aria-label="Pending changes">
            {pending.map((p) => (
              <li key={p.name}>
                <strong>{p.name}</strong>
                {p.remove ? (
                  <span className="muted">Remove</span>
                ) : (
                  <>
                    <input
                      aria-label={"Requirement for " + p.name}
                      value={p.requirement}
                      onChange={(e) =>
                        edit(p.name, {
                          requirement: e.target.value,
                          unconstrain: false,
                        })
                      }
                    />
                    <span className="muted">
                      {pendingStatus(p, installed, managed)}
                    </span>
                    {saved.has(p.name) && !p.unconstrain && (
                      <button
                        type="button"
                        title={
                          "Remove the saved constraint " + saved.get(p.name)
                        }
                        onClick={() =>
                          edit(p.name, {
                            requirement: p.name,
                            upgrade: true,
                            unconstrain: true,
                          })
                        }
                      >
                        Follow latest
                      </button>
                    )}
                  </>
                )}
                <button
                  type="button"
                  className="icon"
                  aria-label={"Drop " + p.name}
                  onClick={() =>
                    setPending((current) =>
                      current.filter((other) => other.name !== p.name),
                    )
                  }
                >
                  <X />
                </button>
              </li>
            ))}
          </ul>
          <div className="row">
            <button type="button" onClick={() => preview.mutate(signature)}>
              Review changes
            </button>
            <button type="button" onClick={() => setPending(() => [])}>
              Clear selection
            </button>
          </div>
        </fieldset>
      )}
      {busy && <p role="status">{progress.data || "Resolving with uv…"}</p>}
      {plan && (
        <div className="stack env-plan" aria-label="Dependency preview">
          <h3>Reviewed changes · {plan.package_count} packages after</h3>
          {(plan.changes?.length ?? 0) > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Package</th>
                  <th>Change</th>
                  <th>From</th>
                  <th>To</th>
                  <th>Kind</th>
                  <th>Size</th>
                </tr>
              </thead>
              <tbody>
                {plan.changes?.map((c) => (
                  <tr key={c.name + c.action}>
                    <td>{c.name}</td>
                    <td>{c.action}</td>
                    <td className="mono">{c.current_version ?? "—"}</td>
                    <td className="mono">{c.proposed_version ?? "—"}</td>
                    <td>{c.kind}</td>
                    <td className="mono">{formatSize(c.download_size)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!!plan.requirements?.length && (
            <table aria-label="Requirement changes">
              <thead>
                <tr>
                  <th>Package</th>
                  <th>Current requirement</th>
                  <th>Proposed requirement</th>
                </tr>
              </thead>
              <tbody>
                {plan.requirements.map((r) => (
                  <tr key={r.name}>
                    <td>{r.name}</td>
                    <td className="mono">{describe(r.current)}</td>
                    <td className="mono">{describe(r.proposed)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {plan.messages?.map((message) => (
            <p key={message}>{message}</p>
          ))}
          {inUse.length > 0 && (
            <p className="op-warning">
              Save open notebooks, then stop these sessions before applying:{" "}
              {inUse.join("; ")}.{" "}
              <a href="/notebooks" target="_blank" rel="noreferrer">
                Open Notebooks
              </a>
            </p>
          )}
          <button
            className="primary"
            disabled={busy || disabled || inUse.length > 0}
            onClick={() => apply.mutate(plan.plan_id)}
          >
            Apply reviewed changes
          </button>
        </div>
      )}
      {apply.data && !pending.length && (
        <p role="status">{apply.data.message}</p>
      )}
      {error && (
        <div role="alert">
          <p>{explainFailure(error.message).summary}</p>
          <p className="muted">
            The environment was not changed. Your selections are kept for
            correction and retry.
          </p>
          {explainFailure(error.message).detail && (
            <details>
              <summary>Technical details</summary>
              <pre className="env-diagnostic">
                {explainFailure(error.message).detail}
              </pre>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
