import Profiles from "./Profiles";
import { Bindings } from "./WorkflowBindings";
import { Composer, type Form } from "./WorkflowComposer";
import { Picker } from "./WorkflowPicker";
import { Library, Archived } from "./WorkflowLibrary";
import Imports from "./Imports";
import { useEffect, useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  ExternalLink,
  FileCode2,
  GitMerge,
  History,
  Layers,
  RefreshCw,
  Save,
  Workflow,
  ChevronRight,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import {
  title,
  ErrorNotice,
  Submit,
  type Nav,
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
function Stages({ configured }: { configured: boolean }) {
  const stages = [
    [Download, "Acquire", "Verified raw archives", "cyan"],
    [Layers, "Normalize", "Primary Parquet files", "violet"],
    [GitMerge, "Merge", "Merged publication", "green"],
    [RefreshCw, "Convert", "Indexed conversion", "orange"],
  ] as const;
  return (
    <div className="op-flow panel">
      {stages
        .slice(0, configured ? 4 : 3)
        .map(([Icon, name, result, color], index) => (
          <div className="op-stage" key={name}>
            {index > 0 && <ChevronRight className="muted" />}
            <Icon style={{ color: "var(--" + color + ")" }} />
            <div>
              <h3>{name}</h3>
              <small className="muted">{result}</small>
            </div>
          </div>
        ))}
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

function RequestTable({
  fields,
  busy,
  update,
}: {
  fields: { key: string; value: string }[];
  busy: boolean;
  update: { mutate: (changes: Record<string, string>) => void };
}) {
  const byIndex = new Map<number, Record<string, string>>();
  for (const field of fields) {
    const match = /^requests\.(\d+)\.(.+)$/.exec(field.key);
    if (!match) continue;
    const row = byIndex.get(Number(match[1])) ?? {};
    row[match[2]] = field.value;
    byIndex.set(Number(match[1]), row);
  }
  if (!byIndex.size) return null;
  const rows = [...byIndex.entries()].sort((a, b) => a[0] - b[0]);
  const seen = new Set<string>();
  const duplicates = new Set<number>();
  for (const [index, row] of rows) {
    const key = [row.exchange, row["scope.identifier"], row.data_type].join(
      "|",
    );
    if (seen.has(key)) duplicates.add(index);
    seen.add(key);
  }
  const cell = (index: number, name: string, type: string = "text") => (
    <input
      type={type}
      aria-label={`Request ${index} ${name}`}
      defaultValue={byIndex.get(index)?.[name] ?? ""}
      disabled={busy}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
      }}
      onBlur={(event) => {
        if (event.target.value !== (byIndex.get(index)?.[name] ?? ""))
          update.mutate({
            [`requests.${index + 1}.${name}`]: event.target.value,
          });
      }}
    />
  );
  return (
    <section className="panel table-wrap">
      <table>
        <thead>
          <tr>
            <th>Exchange</th>
            <th>Instrument</th>
            <th>Market category</th>
            <th>Instrument type</th>
            <th>Data type</th>
            <th>Start</th>
            <th>End</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([index, row]) => (
            <tr
              key={index}
              className={duplicates.has(index) ? "op-warning-row" : ""}
            >
              <td>{cell(index, "exchange")}</td>
              <td>{cell(index, "scope.identifier")}</td>
              <td>{cell(index, "market_category")}</td>
              <td>{cell(index, "instrument_type")}</td>
              <td>
                <select
                  aria-label={`Request ${index} data type`}
                  defaultValue={row.data_type ?? ""}
                  disabled={busy}
                  onChange={(event) =>
                    update.mutate({
                      [`requests.${index + 1}.data_type`]: event.target.value,
                    })
                  }
                >
                  <option value="">Select…</option>
                  <option value="trades">Trades</option>
                  <option value="order_book_l2">Depth</option>
                </select>
              </td>
              <td>{cell(index, "start")}</td>
              <td>{cell(index, "end")}</td>
              <td>
                {duplicates.has(index)
                  ? "Duplicate"
                  : !row.data_type
                    ? "Incomplete"
                    : "Ready"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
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
  const [action, setAction] = useState(workflow.actions[0]);
  const [flag, setFlag] = useState(false);
  const [rate, setRate] = useState("");
  const [limit, setLimit] = useState("100");
  const [editing, setEditing] = useState(false);
  const dirty = draft.text !== source.text;
  const stale = draft.version !== source.version;
  const change = (text: string) => {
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
    enabled: !editing,
    placeholderData: (previous) => previous,
    retry: false,
    gcTime: 0,
  });
  const update = useMutation({
    mutationFn: (changes: Record<string, string>) =>
      post<Form>("/workflows/form", { text: draft.text, changes }),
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
  const request: Request = {
    family,
    reference: recipe,
    version: source.version,
    action,
  };
  let option = "";
  if (family === "pipeline" && action === "run") {
    option = "Stop after normalization preparation";
    request.stop_after_prepare = flag;
  }
  if (family === "acquisition" && action === "plan") {
    option = "Verify local archives";
    request.verify_local = flag;
    request.limit = Number(limit);
  }
  if (family === "acquisition" && ["map", "download"].includes(action)) {
    option = "Refresh provider metadata";
    request.refresh = flag;
    if (rate) request.rate = Number(rate);
  }
  if (family === "normalize" && action === "run") {
    option = "Allow partial registration";
    request.allow_partial = flag;
  }
  if (action === "prepare") {
    option = "Preview without writing";
    request.dry_run = flag;
  }
  const [composing, setComposing] = useState(false);
  const busy =
    save.isPending || update.isPending || composing || form.isPlaceholderData;
  return (
    <>
      {family === "pipeline" && (
        <Stages configured={/^\s*\[convert[.\]]/m.test(draft.text)} />
      )}
      {form.data && !editing && (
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
      {recipe && !dirty && !stale && !editing && form.data && (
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
      <div className="op-editor panel">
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
          {editing ? (
            <p className="muted">
              Finish editing TOML to refresh the settings. Keep original
              identifiers and comments when extending a recipe.
            </p>
          ) : (
            <>
              <ErrorNotice error={form.error || update.error} />
              {appendError && <p role="alert">{appendError}</p>}
              {form.data && (
                <>
                  <RequestTable
                    fields={form.data.fields}
                    busy={busy}
                    update={update}
                  />
                  <div className="op-fields">
                    {form.data.fields
                      .filter((field) => !field.key.startsWith("requests."))
                      .map((field) => (
                        <label
                          key={draft.text.length + field.key + field.value}
                        >
                          <span className="muted">{field.key}</span>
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
                                  [field.key]: event.target.value,
                                });
                            }}
                          />
                        </label>
                      ))}
                  </div>
                </>
              )}
              <p className="muted">
                Apply a field with Enter. Intervals include the start and
                exclude the end. Edit TOML for additional options.
              </p>
            </>
          )}
        </section>
        <section className="stack pad op-source">
          <div className="between">
            <h3 className="row">
              <FileCode2 />
              {name || "untitled"}.toml
            </h3>
            <button
              disabled={busy}
              aria-pressed={editing}
              onClick={() => {
                update.reset();
                setEditing(!editing);
              }}
            >
              {editing ? "Refresh form" : "Edit TOML"}
            </button>
          </div>
          <textarea
            aria-label="Recipe TOML"
            className="mono"
            spellCheck={false}
            readOnly={!editing || busy}
            value={draft.text}
            onChange={(event) => change(event.target.value)}
            wrap="off"
          />
          <div className="between">
            <span className="muted">
              {stale
                ? "File changed outside this draft"
                : dirty || !recipe
                  ? "Unsaved · kept in this tab"
                  : "Saved · " + source.version.slice(0, 12)}
            </span>
            <div className="row">
              {(dirty || stale) && (
                <button
                  disabled={busy}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Discard your draft and reload this recipe?",
                      )
                    ) {
                      drafts.delete(key);
                      setDraft(source);
                      setEditing(false);
                      save.reset();
                      update.reset();
                    }
                  }}
                >
                  Discard
                </button>
              )}
              <button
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
        </section>
      </div>
      {!dirty && !stale && !editing && recipe && (
        <Library
          key={JSON.stringify(request)}
          request={request}
          workspace={workspace}
          saved={{ family, name: recipe, version: source.version }}
          text={source.text}
        />
      )}
      <section className="stack panel pad">
        <div className="between">
          <h2>Action</h2>
          <div className="row">
            {workflow.actions.map((item) => (
              <button
                key={item}
                aria-pressed={action === item}
                onClick={() => {
                  setAction(item);
                  setFlag(false);
                }}
              >
                {title(item)}
              </button>
            ))}
          </div>
        </div>
        {family === "acquisition" && action === "plan" && (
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
        {family === "acquisition" && ["map", "download"].includes(action) && (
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
        {option && (
          <label className="row">
            <input
              type="checkbox"
              checked={flag}
              onChange={(event) => setFlag(event.target.checked)}
            />
            {option}
          </label>
        )}
        {!recipe || dirty || stale || busy || editing || update.isError ? (
          <p className="muted">
            Finish editing and save the current recipe to review an action.
          </p>
        ) : (
          <Submit
            key={JSON.stringify(request)}
            request={request}
            navigate={navigate}
          />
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
