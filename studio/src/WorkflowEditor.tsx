import Profiles from "./Profiles";
import { Bindings } from "./WorkflowBindings";
import { Composer, type Form } from "./WorkflowComposer";
import { Picker } from "./WorkflowPicker";
import { humanizeEnum, settingLabel } from "./settingsPresentation";
import { Library, Archived } from "./WorkflowLibrary";
import Imports from "./Imports";
import { useEffect, useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ExternalLink,
  History,
  Save,
  Workflow,
  ChevronRight,
  RefreshCw,
  Download,
  Layers,
  GitMerge,
  ArrowLeftRight,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import {
  title,
  ErrorNotice,
  Submit,
  type Nav,
  type Operation,
  type Request,
} from "./OperationControls";
type Family = {
  family: string;
  actions: string[];
  recipes: string[];
  template: string | null;
};
type Source = { text: string; version: string };

const guides: Record<string, string> = {
  acquisition: "acquisition",
  registration: "acquisition/external-data",
  import: "acquisition/external-data",
  normalize: "normalization",
  merge: "merge",
  convert: "conversion",
  pipeline: "pipeline",
};
const DATA_TYPE_LABELS: Record<string, string> = {
  trades: "Trades",
  order_book_l2: "Depth",
};

function formatMemory(mb: string): string {
  const value = Number(mb);
  if (Number.isFinite(value) && value >= 1024 && value % 1024 === 0)
    return `${value / 1024} GiB`;
  return `${mb} MiB`;
}

type StageDef = {
  name: string;
  icon: typeof Download;
  line1: string;
  line2: string;
  prefixes: string[];
};

function Stages({
  configured,
  fields,
  update,
  busy,
  recipe,
  dirty,
  environment,
}: {
  configured: boolean;
  fields: { key: string; value: string }[];
  update: FormMutation;
  busy: boolean;
  recipe: string;
  dirty: boolean;
  environment: string;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const operations = useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) =>
      api<{ operations: Operation[] }>("/operations", signal),
    enabled: !!recipe && !dirty,
    refetchInterval: 4000,
  });
  const latest = (operations.data?.operations ?? [])
    .filter((op) => op.reference === recipe && op.environment === environment)
    .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))[0];
  const stageStates = new Map<string, string>();
  const progressStages = (
    latest?.progress as
      { stages?: { name: string; state: string }[] } | undefined
  )?.stages;
  if (Array.isArray(progressStages)) {
    for (const stage of progressStages)
      stageStates.set(stage.name.toLowerCase(), stage.state);
  }
  const value = (key: string) => fields.find((f) => f.key === key)?.value;
  const instruments = new Set(
    fields
      .filter((f) => /^requests\.\d+\.scope\.identifier$/.test(f.key))
      .map((f) => f.value),
  );
  const requestCount = fields.filter((f) =>
    /^requests\.\d+\.data_type$/.test(f.key),
  ).length;
  const dataTypes = [
    ...new Set(
      fields
        .filter((f) => /^requests\.\d+\.data_type$/.test(f.key))
        .map((f) => DATA_TYPE_LABELS[f.value] ?? f.value.replaceAll("_", " ")),
    ),
  ];
  const workers = value("normalize.workers");
  const memory = value("normalize.memory_limit_mb");
  const normalizeFormatRaw =
    value("normalize.output_format") ?? value("normalize.format");
  const normalizeFormat = normalizeFormatRaw
    ? humanizeEnum(normalizeFormatRaw)
    : undefined;
  const mergeStrategyRaw =
    value("merge.strategy") ?? value("merge.partitioning");
  const mergeStrategy = mergeStrategyRaw
    ? humanizeEnum(mergeStrategyRaw)
    : undefined;
  const convertTargetRaw =
    value("conversion.target_format") ?? value("convert.target_format");
  const convertTarget = convertTargetRaw
    ? humanizeEnum(convertTargetRaw)
    : undefined;
  const hasPrefix = (prefixes: string[]) =>
    fields.some((f) => prefixes.some((prefix) => f.key.startsWith(prefix)));
  const all: StageDef[] = [
    {
      name: "Acquire",
      icon: Download,
      line1: `${instruments.size} instrument${instruments.size === 1 ? "" : "s"} · ${requestCount} request${requestCount === 1 ? "" : "s"}`,
      line2: dataTypes.join(" + ") || "No instruments yet",
      prefixes: [],
    },
    {
      name: "Normalize",
      icon: Layers,
      line1:
        workers || memory
          ? `${workers ? `${workers} workers` : ""}${workers && memory ? " · " : ""}${memory ? formatMemory(memory) : ""}`
          : "Global settings",
      line2: normalizeFormat ?? "",
      prefixes: ["normalize."],
    },
    {
      name: "Merge",
      icon: GitMerge,
      line1: mergeStrategy ?? "Global settings",
      line2: "Merged publication",
      prefixes: ["merge."],
    },
    {
      name: "Convert",
      icon: ArrowLeftRight,
      line1: convertTarget ?? "Global settings",
      line2: "",
      prefixes: ["convert.", "conversion."],
    },
  ];
  const stages = all.slice(0, configured ? 4 : 3);
  const active = stages.find((stage) => stage.name === open);
  return (
    <div>
      <div className="op-flow" role="list">
        {stages.map((stage, index) => {
          const Icon = stage.icon;
          const state = stageStates.get(stage.name.toLowerCase());
          return (
            <div className="op-stage" role="listitem" key={stage.name}>
              {index > 0 && <ChevronRight className="muted op-connector" />}
              <button
                aria-expanded={open === stage.name}
                onClick={() => setOpen(open === stage.name ? null : stage.name)}
              >
                <span className="op-stage-head">
                  <Icon aria-hidden />
                  <h3>{stage.name}</h3>
                  {state && (
                    <span className="op-stage-state">{title(state)}</span>
                  )}
                </span>
                <small>{stage.line1}</small>
                {stage.line2 && <small className="muted">{stage.line2}</small>}
              </button>
            </div>
          );
        })}
      </div>
      {active && (
        <section
          className="panel pad stack op-stage-panel"
          aria-label={`${active.name} configuration`}
        >
          <h3>{active.name} configuration</h3>
          {active.name === "Acquire" ? (
            <>
              <p className="muted">
                Acquisition is configured in the instrument table. Add or remove
                instruments, choose data types, and set per-request dates there.
              </p>
              <div>
                <button
                  onClick={() => {
                    document
                      .getElementById("instruments")
                      ?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                >
                  View instruments
                </button>
              </div>
            </>
          ) : (
            <>
              {hasPrefix(active.prefixes) ? (
                <div className="op-fields">
                  {fields
                    .filter((field) =>
                      active.prefixes.some((prefix) =>
                        field.key.startsWith(prefix),
                      ),
                    )
                    .map((field) => (
                      <label key={field.key + field.value}>
                        <span className="muted">
                          {settingLabel(field.key)}{" "}
                          <span className="op-override">Recipe override</span>
                        </span>
                        <input
                          defaultValue={field.value}
                          disabled={busy}
                          onKeyDown={(event) => {
                            if (event.key === "Enter")
                              event.currentTarget.blur();
                          }}
                          onBlur={(event) => {
                            if (event.target.value !== field.value)
                              update.mutate({
                                changes: { [field.key]: event.target.value },
                              });
                          }}
                        />
                      </label>
                    ))}
                </div>
              ) : (
                <p className="muted">
                  Global settings — no recipe-specific overrides. Effective
                  values come from global configuration; editing them here would
                  not change global configuration.
                </p>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}

// Keep unsaved work scoped to this tab, without persisting recipe content to disk.
const drafts = new Map<string, Source>();
export type AppendRequest = {
  exchange: string;
  instrument_type: string;
  market_category: string;
  identifier: string;
  data_type: "trades" | "order_book_l2";
};

const UNSAVED_DRAFT_KEY = "finthesis:unsaved-draft";

function recordUnsavedDraft(family: string, recipe: string, key: string) {
  try {
    if (recipe)
      sessionStorage.setItem(
        UNSAVED_DRAFT_KEY,
        JSON.stringify({ family, recipe, key }),
      );
    else if (sessionStorage.getItem(UNSAVED_DRAFT_KEY)?.includes(key))
      sessionStorage.removeItem(UNSAVED_DRAFT_KEY);
  } catch {
    // Session storage is a convenience only; drafts live in memory.
  }
}

type FormMutation = {
  mutate: (body: {
    changes?: Record<string, string>;
    append?: AppendRequest | AppendRequest[];
    remove?: number[];
  }) => void;
};

function RequestTable({
  fields,
  busy,
  update,
  onAdd,
  undoText,
  onUndo,
}: {
  fields: { key: string; value: string }[];
  busy: boolean;
  update: FormMutation;
  onAdd: () => void;
  undoText: string | null;
  onUndo: () => void;
}) {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const byIndex = new Map<number, Record<string, string>>();
  for (const field of fields) {
    const match = /^requests\.(\d+)\.(.+)$/.exec(field.key);
    if (!match) continue;
    const row = byIndex.get(Number(match[1])) ?? {};
    row[match[2]] = field.value;
    byIndex.set(Number(match[1]), row);
  }
  // Group requests by instrument identity when every other parameter
  // matches; differing requests stay separate rows.
  type Group = {
    id: string;
    identity: Record<string, string>;
    indices: number[];
    trades?: number;
    depth?: number;
  };
  const groups: Group[] = [];
  for (const [index, row] of [...byIndex.entries()].sort(
    (a, b) => a[0] - b[0],
  )) {
    const identity = {
      exchange: row.exchange ?? "",
      market_category: row.market_category ?? "",
      instrument_type: row.instrument_type ?? "",
      identifier: row["scope.identifier"] ?? "",
      start: row.start ?? "",
      end: row.end ?? "",
    };
    const signature = JSON.stringify(identity);
    const group = groups.find((g) => g.id === signature);
    if (group) {
      group.indices.push(index);
      if (row.data_type === "trades") group.trades = index;
      if (row.data_type === "order_book_l2") group.depth = index;
    } else {
      groups.push({
        id: signature,
        identity,
        indices: [index],
        ...(row.data_type === "trades" ? { trades: index } : {}),
        ...(row.data_type === "order_book_l2" ? { depth: index } : {}),
      });
    }
  }
  const removeIndices = (indices: number[]) => {
    update.mutate({ remove: indices });
    setSelected(new Set());
  };
  const toggleType = (
    group: Group,
    type: "trades" | "order_book_l2",
    on: boolean,
  ) => {
    const current = type === "trades" ? group.trades : group.depth;
    if (on && current === undefined) {
      update.mutate({
        append: {
          exchange: group.identity.exchange,
          market_category: group.identity.market_category,
          instrument_type: group.identity.instrument_type,
          identifier: group.identity.identifier,
          data_type: type,
        },
      });
    } else if (!on && current !== undefined) {
      removeIndices([current]);
    }
  };
  const cell = (index: number, name: string) => (
    <input
      type="text"
      aria-label={`Request ${index} ${name}`}
      defaultValue={byIndex.get(index)?.[name] ?? ""}
      disabled={busy}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
      }}
      onBlur={(event) => {
        if (event.target.value !== (byIndex.get(index)?.[name] ?? ""))
          update.mutate({
            changes: { [`requests.${index}.${name}`]: event.target.value },
          });
      }}
    />
  );
  return (
    <section className="stack" id="instruments">
      <div className="between">
        <h3>Instruments · {groups.length}</h3>
        <div className="row">
          {undoText && <button onClick={onUndo}>Undo removal</button>}
          {selected.size > 0 && (
            <button
              className="danger"
              disabled={busy}
              onClick={() =>
                removeIndices(
                  groups
                    .filter((g) => selected.has(g.id))
                    .flatMap((g) => g.indices),
                )
              }
            >
              Remove {selected.size} selected
            </button>
          )}
          <button className="primary" onClick={onAdd}>
            Add instruments
          </button>
        </div>
      </div>
      {!groups.length ? (
        <div className="panel pad stack">
          <p>No instruments selected.</p>
          <p className="muted">
            Add instruments from the catalogue or paste symbols to build this
            recipe. Nothing is saved until you save the recipe.
          </p>
          <div>
            <button className="primary" onClick={onAdd}>
              Add instruments
            </button>
          </div>
        </div>
      ) : (
        <div className="panel table-wrap">
          <table>
            <thead>
              <tr>
                <th>
                  <input
                    type="checkbox"
                    aria-label="Select all instruments"
                    checked={
                      groups.length > 0 &&
                      groups.every((g) => selected.has(g.id))
                    }
                    onChange={(event) =>
                      setSelected(
                        event.target.checked
                          ? new Set(groups.map((g) => g.id))
                          : new Set(),
                      )
                    }
                  />
                </th>
                <th>Instrument</th>
                <th>Exchange</th>
                <th>Market category</th>
                <th>Instrument type</th>
                <th>Trades</th>
                <th>Depth</th>
                <th>Start</th>
                <th>End</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((group) => (
                <tr key={group.id}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Select " + group.identity.identifier}
                      checked={selected.has(group.id)}
                      onChange={(event) =>
                        setSelected((current) => {
                          const next = new Set(current);
                          if (event.target.checked) next.add(group.id);
                          else next.delete(group.id);
                          return next;
                        })
                      }
                    />
                  </td>
                  <td>{cell(group.indices[0], "scope.identifier")}</td>
                  <td>{cell(group.indices[0], "exchange")}</td>
                  <td>{cell(group.indices[0], "market_category")}</td>
                  <td>{cell(group.indices[0], "instrument_type")}</td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Trades for " + group.identity.identifier}
                      checked={group.trades !== undefined}
                      disabled={busy || group.depth === undefined}
                      onChange={(event) =>
                        toggleType(group, "trades", event.target.checked)
                      }
                    />
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Depth for " + group.identity.identifier}
                      checked={group.depth !== undefined}
                      disabled={busy || group.trades === undefined}
                      onChange={(event) =>
                        toggleType(group, "order_book_l2", event.target.checked)
                      }
                    />
                  </td>
                  <td>{cell(group.indices[0], "start")}</td>
                  <td>{cell(group.indices[0], "end")}</td>
                  <td>
                    <button
                      className="danger"
                      disabled={busy}
                      aria-label={"Remove " + group.identity.identifier}
                      onClick={() => removeIndices(group.indices)}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function PeriodEditor({
  fields,
  busy,
  update,
}: {
  fields: { key: string; value: string }[];
  busy: boolean;
  update: FormMutation;
}) {
  const start = fields.find((f) => f.key === "interval.start")?.value ?? "";
  const end = fields.find((f) => f.key === "interval.end")?.value ?? "";
  const apply = (nextStart: string, nextEnd: string) => {
    update.mutate({
      changes: { "interval.start": nextStart, "interval.end": nextEnd },
    });
  };
  const preset = (days: number | "ytd") => {
    const now = new Date();
    const endDate = new Date(
      Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()),
    );
    const startDate =
      days === "ytd"
        ? new Date(Date.UTC(now.getUTCFullYear(), 0, 1))
        : new Date(endDate.getTime() - days * 86_400_000);
    apply(
      startDate.toISOString().replace(/\.\d{3}Z$/, "Z"),
      endDate.toISOString().replace(/\.\d{3}Z$/, "Z"),
    );
  };
  const duration = (() => {
    const a = Date.parse(start);
    const b = Date.parse(end);
    if (Number.isNaN(a) || Number.isNaN(b) || b <= a) return null;
    const days = Math.round((b - a) / 86_400_000);
    return days === 1 ? "1 day" : `${days} days`;
  })();
  return (
    <section className="stack">
      <h3>Historical period (UTC)</h3>
      <div className="row period-presets">
        {(
          [
            ["Previous 7 days", 7],
            ["Previous 30 days", 30],
            ["Previous 90 days", 90],
            ["Previous 365 days", 365],
            ["Year to date", "ytd"],
          ] as const
        ).map(([label, value]) => (
          <button key={label} disabled={busy} onClick={() => preset(value)}>
            {label}
          </button>
        ))}
      </div>
      <div className="row period-dates">
        <label>
          Start (UTC, inclusive)
          <input
            type="text"
            aria-label="Period start"
            defaultValue={start}
            disabled={busy}
            onKeyDown={(event) => {
              if (event.key === "Enter") event.currentTarget.blur();
            }}
            onBlur={(event) => {
              if (event.target.value !== start) {
                update.mutate({
                  changes: { "interval.start": event.target.value },
                });
              }
            }}
          />
        </label>
        <label>
          End (UTC, exclusive)
          <input
            type="text"
            aria-label="Period end"
            defaultValue={end}
            disabled={busy}
            onKeyDown={(event) => {
              if (event.key === "Enter") event.currentTarget.blur();
            }}
            onBlur={(event) => {
              if (event.target.value !== end) {
                update.mutate({
                  changes: { "interval.end": event.target.value },
                });
              }
            }}
          />
        </label>
        {duration && <span className="muted">{duration}</span>}
      </div>
    </section>
  );
}

function Editor({
  workflow,
  workspace,
  inventory,
  scope,
  recipe,
  source,
  navigate,
  append,
}: {
  workspace: Workspace;
  inventory: Family[];
  workflow: Family;
  scope: string;
  recipe: string;
  source: Source;
  append?: AppendRequest | AppendRequest[] | null;
} & Nav) {
  const family = workflow.family;
  const key = scope + "/" + family + "/" + recipe;
  const query = useQueryClient();
  const [draft, setDraft] = useState(drafts.get(key) ?? source);
  const [name, setName] = useState(recipe);
  const action = workflow.actions[0];
  const [flag, setFlag] = useState(false);
  const [rate, setRate] = useState("");
  const [limit, setLimit] = useState("100");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [undoText, setUndoText] = useState<string | null>(null);
  const dirty = draft.text !== source.text;
  const stale = draft.version !== source.version;
  const change = (text: string) => {
    if (text !== draft.text) setUndoText(draft.text);
    const next = { text, version: draft.version };
    setDraft(next);
    if (text !== source.text) {
      drafts.set(key, next);
      recordUnsavedDraft(family, recipe, key);
    } else {
      drafts.delete(key);
      if (sessionStorage.getItem(UNSAVED_DRAFT_KEY)?.includes(key))
        sessionStorage.removeItem(UNSAVED_DRAFT_KEY);
    }
  };
  const [appendError, setAppendError] = useState<string | null>(null);
  const appliedAppend = useRef<string | null>(null);
  useEffect(() => {
    if (!append || appliedAppend.current === JSON.stringify(append)) return;
    appliedAppend.current = JSON.stringify(append);
    let cancelled = false;
    post<Form>("/workflows/form", {
      text: draft.text,
      changes: {},
      append,
    })
      .then((next) => {
        if (cancelled) return;
        if (next.appended === 0)
          setAppendError("Already configured for the selected data types.");
        else change(next.text);
      })
      .catch((error: Error) => {
        if (!cancelled) setAppendError(error.message);
      });
    return () => {
      cancelled = true;
    };
    // Runs once per append request; Editor remounts when append changes.
  }, [append]);
  useEffect(() => {
    if (!dirty) return;
    const prevent = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [dirty]);
  const form = useQuery({
    queryKey: ["recipe-form", key, draft.text],
    queryFn: () =>
      post<Form>("/workflows/form", { text: draft.text, changes: {} }),
    enabled: true,
    placeholderData: (previous) => previous,
    retry: false,
    gcTime: 0,
  });
  const update = useMutation({
    mutationFn: (body: {
      changes?: Record<string, string>;
      append?: AppendRequest | AppendRequest[];
      remove?: number[];
    }) =>
      post<Form>("/workflows/form", {
        text: draft.text,
        changes: body.changes ?? {},
        ...(body.append ? { append: body.append } : {}),
        ...(body.remove ? { remove: body.remove } : {}),
      }),
    onSuccess: (next) => {
      query.setQueryData(["recipe-form", key, next.text], next);
      change(next.text);
    },
  });
  const save = useMutation({
    mutationFn: () =>
      post<{ version: string }>(
        "/workflows/" + family + "/" + encodeURIComponent(name) + "/save",
        draft,
      ),
    onSuccess: async (result) => {
      drafts.delete(key);
      recordUnsavedDraft(family, recipe, key);
      const next = { ...draft, version: result.version };
      query.setQueryData(["recipe", family, name], next);
      setDraft(next);
      await query.invalidateQueries({ queryKey: ["workflows"] });
      if (!recipe) navigate("/workflows?family=" + family + "&recipe=" + name);
    },
  });
  const requestFor = (item: string): Request => {
    const request: Request = {
      family,
      reference: recipe,
      version: source.version,
      action: item,
    };
    if (family === "pipeline" && item === "run") {
      request.stop_after_prepare = flag;
    }
    if (family === "acquisition" && item === "plan") {
      request.verify_local = flag;
      request.limit = Number(limit);
    }
    if (family === "acquisition" && ["map", "download"].includes(item)) {
      request.refresh = flag;
      if (rate) request.rate = Number(rate);
    }
    if (family === "normalize" && item === "run") {
      request.allow_partial = flag;
    }
    if (item === "prepare") {
      request.dry_run = flag;
    }
    return request;
  };
  const request = requestFor(action);
  const [composing, setComposing] = useState(false);
  const busy =
    save.isPending || update.isPending || composing || form.isPlaceholderData;
  return (
    <>
      {family === "pipeline" && (
        <Stages
          configured={/^\s*\[convert[.\]]/m.test(draft.text)}
          fields={form.data?.fields ?? []}
          update={update}
          busy={busy}
          recipe={recipe}
          dirty={dirty}
          environment={workspace.context.environment}
        />
      )}
      {form.data && (
        <Composer
          scope={key}
          family={family}
          inventory={inventory}
          testing={workspace.context.environment === "testing"}
          form={form.data}
          change={change}
          busy={busy}
          pending={setComposing}
        />
      )}
      {recipe && !dirty && !stale && form.data && (
        <Bindings
          key={source.version}
          scope={key}
          saved={{ family, name: recipe, version: source.version }}
          form={form.data}
          busy={busy}
          pending={setComposing}
          updated={(next) => {
            drafts.delete(key);
            query.setQueryData(["recipe", family, recipe], next);
            setDraft(next);
          }}
        />
      )}
      <div className="op-editor op-editor--single panel">
        <section className="pad stack">
          <div className="between">
            <h2>Recipe settings</h2>
            <a
              className="op-link row"
              target="_blank"
              rel="noreferrer"
              href={
                "https://flowdrivenml.github.io/finthesis/workflows/" +
                guides[family] +
                "/"
              }
            >
              Guide <ExternalLink />
            </a>
          </div>
          {!recipe && (
            <label>
              New recipe name
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="my_recipe"
                disabled={busy}
              />
            </label>
          )}
          {
            <>
              <ErrorNotice error={form.error || update.error} />
              {appendError && <p role="alert">{appendError}</p>}
              {form.data && (
                <>
                  <PeriodEditor
                    fields={form.data.fields}
                    busy={busy}
                    update={update}
                  />
                  <RequestTable
                    fields={form.data.fields}
                    busy={busy}
                    update={update}
                    onAdd={() => setPickerOpen(true)}
                    undoText={undoText}
                    onUndo={() => {
                      if (undoText) change(undoText);
                      setUndoText(null);
                    }}
                  />
                  {pickerOpen && (
                    <Picker
                      view="Markets"
                      scope={key}
                      canAppend
                      onApply={(_, requests, mode) => {
                        setPickerOpen(false);
                        post<{ text: string }>("/composer/requests", {
                          family,
                          text: draft.text,
                          action: mode === "append" ? "add" : "replace",
                          requests,
                        }).then((result) => change(result.text));
                      }}
                    />
                  )}
                  <div className="op-fields">
                    {form.data.fields
                      .filter(
                        (field) =>
                          !field.key.startsWith("requests.") &&
                          !field.key.startsWith("interval.") &&
                          !(
                            family === "pipeline" &&
                            [
                              "normalize.",
                              "merge.",
                              "convert.",
                              "conversion.",
                            ].some((prefix) => field.key.startsWith(prefix))
                          ),
                      )
                      .map((field) => (
                        <label
                          key={draft.text.length + field.key + field.value}
                        >
                          <span className="muted">
                            {settingLabel(field.key)}
                          </span>
                          <input
                            defaultValue={field.value}
                            disabled={busy}
                            onKeyDown={(event) => {
                              if (event.key === "Enter")
                                event.currentTarget.blur();
                            }}
                            onBlur={(event) => {
                              if (event.target.value !== field.value)
                                update.mutate({
                                  changes: { [field.key]: event.target.value },
                                });
                            }}
                          />
                        </label>
                      ))}
                  </div>
                </>
              )}
            </>
          }
        </section>
      </div>
      <div className="between save-bar">
        <span role="status">
          {save.isPending
            ? "Saving…"
            : save.isError
              ? "Save failed"
              : dirty || !recipe
                ? "Unsaved changes"
                : "Saved"}
        </span>
        <div className="row">
          {(dirty || stale) && (
            <button
              disabled={busy}
              onClick={() => {
                drafts.delete(key);
                setDraft(source);
                save.reset();
                update.reset();
              }}
            >
              Discard
            </button>
          )}
          <button
            className="primary"
            disabled={
              busy ||
              (!!recipe && !dirty) ||
              update.isError ||
              stale ||
              !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$/.test(name)
            }
            onClick={() => save.mutate()}
          >
            <Save /> Save recipe
          </button>
        </div>
      </div>
      <ErrorNotice error={save.error} />
      {!dirty && !stale && recipe && (
        <Library
          key={JSON.stringify(request)}
          request={request}
          workspace={workspace}
          saved={{ family, name: recipe, version: source.version }}
          text={source.text}
        />
      )}
      <section className="stack panel pad">
        <h2>Execute</h2>
        <div className="row">
          {family === "acquisition" && (
            <label>
              Result limit
              <input
                type="number"
                min={1}
                max={10000}
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              />
            </label>
          )}
          {family === "acquisition" && (
            <label>
              Requests per second
              <input
                type="number"
                step="any"
                placeholder="Provider default"
                value={rate}
                onChange={(event) => setRate(event.target.value)}
              />
            </label>
          )}
          <label className="row">
            <input
              type="checkbox"
              checked={flag}
              onChange={(event) => setFlag(event.target.checked)}
            />
            {family === "pipeline"
              ? "Stop after normalization preparation"
              : family === "acquisition"
                ? "Refresh provider metadata"
                : "Allow partial registration"}
          </label>
        </div>
        {!recipe || dirty || stale || busy || update.isError ? (
          <p className="muted">
            Save the current recipe to run an action. Unsaved drafts never
            execute stale saved configuration.
          </p>
        ) : (
          <div className="row execute-actions">
            {workflow.actions.map((item) => (
              <Submit
                key={item}
                inline
                label={
                  family === "pipeline" && item === "run"
                    ? "Run pipeline"
                    : undefined
                }
                request={requestFor(item)}
                navigate={navigate}
              />
            ))}
          </div>
        )}
      </section>
    </>
  );
}

function Conversion({
  inventory,
  navigate,
  scope,
}: { inventory: Family[]; scope: string } & Nav) {
  const [kind, setKind] = useState("publication");
  const [ref, setRef] = useState("");
  const [target, setTarget] = useState("USD");
  const [name, setName] = useState("");
  const query = useQueryClient();
  const publication = kind === "publication";
  const file = useQuery({
    queryKey: ["recipe", kind, ref],
    queryFn: ({ signal }) =>
      api<Source>("/workflows/" + kind + "/" + encodeURIComponent(ref), signal),
    enabled: !publication && !!ref,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () =>
      post<{ name: string }>("/workflows/convert/create", {
        name,
        kind,
        reference: ref,
        target,
        version: publication ? "" : file.data?.version,
      }),
    onSuccess: async (result) => {
      await query.invalidateQueries({ queryKey: ["workflows"] });
      navigate("/workflows?family=convert&recipe=" + result.name);
    },
  });
  return (
    <section className="panel pad stack">
      <h2>Bind a conversion source</h2>
      <p className="muted">
        Choose a registered merge publication or an upstream recipe. This saves
        its fingerprint in a new TOML file. Review reference data before
        preparing the conversion.
      </p>
      <div className="row">
        <label className="stack">
          Source type
          <select
            value={kind}
            onChange={(event) => {
              setRef("");
              setKind(event.target.value);
              create.reset();
            }}
          >
            {["publication", "merge", "normalize", "acquisition"].map(
              (type) => (
                <option key={type} value={type}>
                  {title(type)}
                </option>
              ),
            )}
          </select>
        </label>
        {publication ? (
          <label className="stack">
            Registry publication ID
            <input
              placeholder="From Datasets"
              inputMode="numeric"
              value={ref}
              onChange={(event) => setRef(event.target.value)}
            />
          </label>
        ) : (
          <label className="stack">
            Source recipe
            <select
              value={ref}
              onChange={(event) => setRef(event.target.value)}
            >
              <option value="">Select a recipe</option>
              {inventory
                .find((item) => item.family === kind)
                ?.recipes.map((recipe) => (
                  <option key={recipe}>{recipe}</option>
                ))}
            </select>
          </label>
        )}
        <label className="stack">
          Target quote
          <input
            value={target}
            onChange={(event) => setTarget(event.target.value.toUpperCase())}
          />
        </label>
        <label className="stack">
          Conversion recipe name
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="my_conversion"
          />
        </label>
      </div>
      {publication && (
        <details className="wf-tools">
          <summary>Browse merged publications</summary>
          <Picker
            view="Merged"
            scope={scope + "/conversion"}
            single
            onApply={([selected]) => setRef(selected)}
          />
        </details>
      )}
      {!publication && file.data && (
        <details>
          <summary>
            Review {ref}.toml · {file.data.version.slice(0, 12)}
          </summary>
          <pre>{file.data.text}</pre>
        </details>
      )}
      <ErrorNotice error={create.error || file.error} />
      <div>
        <button
          disabled={
            create.isPending ||
            !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$/.test(name) ||
            !/^[A-Z0-9]{1,32}$/.test(target) ||
            (publication ? !/^[1-9][0-9]{0,18}$/.test(ref) : !file.data)
          }
          onClick={() => create.mutate()}
        >
          <Save /> Create conversion recipe
        </button>
      </div>
    </section>
  );
}

export function Workflows(props: Workspace) {
  const { navigate, context } = props;
  const url = new URLSearchParams(location.search);
  const inventory = useQuery({
    queryKey: ["workflows"],
    queryFn: ({ signal }) => api<Family[]>("/workflows", signal),
  });
  const family = url.get("family") || url.get("operation") || "pipeline";
  const workflow = inventory.data?.find((item) => item.family === family);
  const instrument =
    family === "acquisition" || family === "pipeline"
      ? url.get("instrument")
      : null;
  const recipe = instrument
    ? ""
    : (url.get("recipe") ?? workflow?.recipes[0] ?? "");
  const scope = context.environment + "/" + context.registry;
  const dataType = url.get("data_type");
  const selection = instrument
    ? {
        "requests.1.exchange": url.get("exchange"),
        "requests.1.instrument_type": url.get("instrument_type"),
        "requests.1.market_category": url.get("market_category"),
        "requests.1.scope.identifier": instrument,
        ...(dataType === "trades" || dataType === "order_book_l2"
          ? { "requests.1.data_type": dataType }
          : {}),
      }
    : null;
  const validAppend = (item: unknown): item is AppendRequest => {
    if (!item || typeof item !== "object") return false;
    const candidate = item as Record<string, unknown>;
    return (
      typeof candidate.exchange === "string" &&
      candidate.exchange.length > 0 &&
      typeof candidate.instrument_type === "string" &&
      candidate.instrument_type.length > 0 &&
      typeof candidate.market_category === "string" &&
      candidate.market_category.length > 0 &&
      typeof candidate.identifier === "string" &&
      candidate.identifier.length > 0 &&
      (candidate.data_type === "trades" ||
        candidate.data_type === "order_book_l2")
    );
  };
  let append: AppendRequest | AppendRequest[] | null = null;
  try {
    const parsed = JSON.parse(url.get("append") ?? "null") as unknown;
    if (Array.isArray(parsed) && parsed.length && parsed.every(validAppend))
      append = parsed as AppendRequest[];
    else if (validAppend(parsed)) append = parsed;
  } catch {
    append = null;
  }
  // A new recipe created with both data types: the market draft carries the
  // first type; append the second as an unsaved edit on top of it.
  if (!append && instrument && url.get("data_types")) {
    const types = url
      .get("data_types")!
      .split(",")
      .filter((t) => t === "trades" || t === "order_book_l2");
    if (types.length === 2) {
      append = {
        exchange: url.get("exchange") ?? "",
        instrument_type: url.get("instrument_type") ?? "",
        market_category: url.get("market_category") ?? "",
        identifier: instrument,
        data_type: types[1] as AppendRequest["data_type"],
      };
    }
  }
  const market = useQuery({
    // Family distinguishes acquisition and pipeline templates: the same
    // instrument selection must never reuse another family's draft.
    queryKey: ["market-draft", family, scope, selection],
    queryFn: () => {
      if (
        !selection ||
        !Object.values(selection).every((value) => value && value.length <= 128)
      )
        throw new Error(
          "Return to Markets or Catalogue to select the exchange, instrument type and market category.",
        );
      return post<Form>("/workflows/form", {
        text: workflow?.template?.replace(
          /^# Working example.*$/m,
          "# Draft from instrument. Confirm eligibility and coverage.",
        ),
        changes: selection,
      });
    },
    enabled: !!instrument && !!workflow?.template,
    retry: false,
  });
  const identity = scope + "/" + JSON.stringify(selection);

  const file = useQuery({
    queryKey: ["recipe", family, recipe],
    queryFn: ({ signal }) =>
      api<Source>(
        "/workflows/" + family + "/" + encodeURIComponent(recipe),
        signal,
      ),
    enabled: !!workflow && !!recipe,
    retry: false,
  });
  const source = instrument
    ? market.data
      ? { text: market.data.text, version: "" }
      : null
    : recipe
      ? file.data
      : workflow?.template
        ? { text: workflow.template, version: "" }
        : null;
  return (
    <>
      <div className="between">
        <h1>Workflows</h1>
        <button onClick={() => navigate("/runs")}>
          <History />
          Runs
        </button>
      </div>
      <div className="row">
        {inventory.data?.map((item) => (
          <button
            key={item.family}
            aria-pressed={item === workflow}
            onClick={() => navigate("/workflows?family=" + item.family)}
          >
            {title(item.family)}
          </button>
        ))}
      </div>
      <ErrorNotice error={inventory.error || file.error || market.error} />
      {family === "normalize" && <Profiles context={context} />}
      {(family === "import" || family === "registration") && (
        <Imports key={family} {...props} />
      )}
      {workflow && (
        <>
          <div className="between">
            <label className="row">
              <Workflow /> Managed recipe
              <select
                value={recipe}
                disabled={
                  !workflow.template &&
                  family !== "convert" &&
                  !workflow.recipes.length
                }
                onChange={(event) =>
                  navigate(
                    "/workflows?family=" +
                      family +
                      "&recipe=" +
                      event.target.value,
                  )
                }
              >
                {!workflow.template &&
                  family !== "convert" &&
                  !workflow.recipes.length && (
                    <option value="">No saved recipes</option>
                  )}
                {workflow.recipes.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
                {(workflow.template || family === "convert") && (
                  <option value="">+ New recipe</option>
                )}
              </select>
            </label>
            <Archived key={family} family={family} workspace={props} />
            <button
              onClick={() => {
                inventory.refetch();
                if (recipe) file.refetch();
              }}
            >
              <RefreshCw />
              Refresh
            </button>
          </div>

          {instrument && (
            <p className="op-warning">
              Draft from instrument · {instrument}. Review the dates and data
              type before saving.
            </p>
          )}
          {source ? (
            <Editor
              workspace={props}
              inventory={inventory.data ?? []}
              workflow={workflow}
              scope={identity}
              key={
                identity +
                family +
                "/" +
                recipe +
                JSON.stringify(append) +
                (url.get("nonce") ?? "")
              }
              recipe={recipe}
              source={source}
              append={append}
              navigate={navigate}
            />
          ) : (
            family === "convert" &&
            !recipe &&
            inventory.data && (
              <Conversion
                scope={scope}
                inventory={inventory.data}
                navigate={navigate}
              />
            )
          )}
        </>
      )}
    </>
  );
}
