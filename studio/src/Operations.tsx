import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  Check,
  ChevronRight,
  Download,
  ExternalLink,
  FileCode2,
  GitMerge,
  History,
  Layers,
  RefreshCw,
  Save,
  ShieldCheck,
  Square,
  Workflow,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import "./Operations.css";

type Nav = Pick<Workspace, "navigate">;
type Family = {
  family: string;
  actions: string[];
  recipes: string[];
  template: string | null;
};
type Source = { text: string; version: string };
type Form = { text: string; fields: { key: string; value: string }[] };
type Request = {
  family: string;
  reference: string;
  action: string;
  version?: string;
  stop_after_prepare?: boolean;
  verify_local?: boolean;
  refresh?: boolean;
};
type Review = {
  action: string;
  effect: string;
  review: string;
  environment: string;
  registry: string;
  reference: string;
  version: string;
};
type Operation = {
  id: string;
  action: string;
  reference: string;
  run_id: string | null;
  state: string;
  active: boolean;
  started_at: string;
  finished_at: string | null;
  environment: string;
  error?: string;
  result?: unknown;
  progress?: unknown;
  events?: string[][];
};
type Run = {
  operation: string;
  action: string;
  recipe: string;
  status: string;
  liveness: string;
  elapsed: string;
  outcome: string;
};
type Fields = [string, string][];
type Table = {
  title: string;
  columns: string[];
  records: string[][];
  total: number;
};
type Detail = {
  run: Run & { identity: string };
  identity: Fields;
  timing: Fields;
  lifecycle: Fields;
  attempts: Table;
  attempt_evidence: Table;
  children: Table;
  resources: Table[];
  artifacts: Fields;
  messages: string[];
  commands: string[];
  parent: string | null;
};
type Report = {
  title: string;
  identity: Fields;
  status: string;
  lifecycle: Fields;
  inputs: Fields;
  outputs: Fields;
  tables: Table[];
  artifacts: Fields;
  diagnostics: string[];
  unknown_fields: string[];
  machine_command: string;
};
type Logs = {
  events: string[][];
  streams: { name: string; content: string; truncated: boolean }[];
  truncated: boolean;
  notice: string;
  history_removed: boolean;
};
type Diagnostics = {
  notices: string[];
  more: boolean;
  entries: {
    severity: string;
    message: string;
    stage: string;
    source: string;
    line: number;
    resolution: string;
  }[];
  stages: { name: string; state: string; child: string; phase: string }[];
};

const guides: Record<string, string> = {
  acquisition: "acquisition",
  registration: "acquisition/external-data",
  import: "acquisition/external-data",
  normalize: "normalization",
  merge: "merge",
  convert: "conversion",
  pipeline: "pipeline",
};
const title = (text: string) =>
  text.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const stamp = (value: string) => value.replace("T", " ").slice(0, 19);
function ErrorNotice({ error }: { error: Error | null }) {
  return (
    error && (
      <p className="op-warning" role="alert">
        {error.message}
      </p>
    )
  );
}
function Status({ state }: { state: string }) {
  const tone = /fail|error|interrupt|blocked/i.test(state)
    ? "red"
    : /success|complete|valid|verified|planned|registered/i.test(state)
      ? "green"
      : "orange";
  return (
    <span className="op-state" style={{ color: "var(--" + tone + ")" }}>
      {title(state)}
    </span>
  );
}

function Submit({ request, navigate }: { request: Request } & Nav) {
  const query = useQueryClient();
  const review = useMutation({
    mutationFn: () => post<Review>("/workflows/review", request),
  });
  const confirm = useMutation({
    mutationFn: (review: string) =>
      post<Operation>("/workflows/confirm", { review }),
    onSuccess: async (op) => {
      query.setQueryData(["operation", op.id], op);
      await query.invalidateQueries({ queryKey: ["operations"] });
      navigate("/runs?operation=" + op.id);
    },
  });
  const item = review.data;
  const flags = [
    request.stop_after_prepare && "Stop after normalization preparation",
    request.verify_local && "Verify local archives",
    request.refresh && "Refresh provider metadata",
  ].filter(Boolean);
  return (
    <div className="stack">
      {!item ? (
        <div className="row">
          <button
            className="primary"
            disabled={review.isPending}
            onClick={() => review.mutate()}
          >
            <ShieldCheck /> Review {request.action}
          </button>
          <span className="muted">Check the target before submitting.</span>
        </div>
      ) : (
        <div className="op-review stack" aria-live="polite">
          <div className="between">
            <h3>
              {title(item.action)} · {item.reference}
            </h3>
            <span className="op-env">{title(item.environment)}</span>
          </div>
          <div>
            {item.effect === "read"
              ? "Inspects the selected inputs."
              : item.effect === "network" ||
                  item.action === "pipeline run" ||
                  item.action === "pipeline resume"
                ? "May contact providers, download archives and write files and registry records. Check free disk space before starting."
                : "Writes local files or registry records. Existing ownership and verification checks apply."}{" "}
            {item.effect === "engine" &&
              "Engine processing may use significant CPU and disk."}
          </div>
          {flags.length > 0 && <strong>{flags.join(" · ")}</strong>}
          <div className="mono muted">
            Registry · {item.registry}
            <br />
            SHA-256 · {item.version}
          </div>
          <div className="row">
            <button
              disabled={confirm.isPending}
              className="primary"
              onClick={() => confirm.mutate(item.review)}
            >
              <Check />
              Confirm {request.action}
            </button>
            <button
              disabled={confirm.isPending}
              onClick={() => {
                review.reset();
                confirm.reset();
              }}
            >
              Back
            </button>
          </div>
        </div>
      )}
      <ErrorNotice error={review.error || confirm.error} />
    </div>
  );
}

function Stages({ configured }: { configured: boolean }) {
  const [explore, setExplore] = useState(false);
  const stages = [
    [Download, "Acquire", "Verified raw archives", "cyan"],
    [Layers, "Normalize", "Primary Parquet files", "violet"],
    [GitMerge, "Merge", "Merged publication", "green"],
    [
      RefreshCw,
      "Convert",
      configured ? "Indexed conversion" : "Optional · preview only",
      "orange",
    ],
  ] as const;
  return (
    <div className="op-flow panel">
      {stages
        .slice(0, configured || explore ? 4 : 3)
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
      {!configured && (
        <button aria-pressed={explore} onClick={() => setExplore(!explore)}>
          {explore ? "Hide preview" : "+ Optional conversion"}
        </button>
      )}
    </div>
  );
}

// Keep unsaved work scoped to this tab, without persisting recipe content to disk.
const drafts = new Map<string, Source>();
function Editor({
  workflow,
  scope,
  recipe,
  source,
  navigate,
}: { workflow: Family; scope: string; recipe: string; source: Source } & Nav) {
  const family = workflow.family;
  const key = scope + "/" + family + "/" + recipe;
  const query = useQueryClient();
  const [draft, setDraft] = useState(drafts.get(key) ?? source);
  const [name, setName] = useState(recipe);
  const [action, setAction] = useState(workflow.actions[0]);
  const [flag, setFlag] = useState(false);
  const [editing, setEditing] = useState(false);
  const dirty = draft.text !== source.text;
  const stale = draft.version !== source.version;
  const change = (text: string) => {
    const next = { text, version: draft.version };
    setDraft(next);
    if (text !== source.text) drafts.set(key, next);
    else drafts.delete(key);
  };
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
  }
  if (family === "acquisition" && ["map", "download"].includes(action)) {
    option = "Refresh provider metadata";
    request.refresh = flag;
  }
  const busy = save.isPending || update.isPending;
  return (
    <>
      {family === "pipeline" && (
        <Stages configured={/^\s*\[convert[.\]]/m.test(draft.text)} />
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
              {form.data && (
                <div className="op-fields">
                  {form.data.fields.map((field) => (
                    <label key={draft.text.length + field.key + field.value}>
                      <span className="muted">{field.key}</span>
                      <input
                        defaultValue={field.value}
                        disabled={busy}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") event.currentTarget.blur();
                        }}
                        onBlur={(event) => {
                          if (event.target.value !== field.value)
                            update.mutate({ [field.key]: event.target.value });
                        }}
                      />
                    </label>
                  ))}
                </div>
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

function Workflows(props: Workspace) {
  const { navigate, context } = props;
  const url = new URLSearchParams(location.search);
  const inventory = useQuery({
    queryKey: ["workflows"],
    queryFn: ({ signal }) => api<Family[]>("/workflows", signal),
  });
  const family = url.get("family") || url.get("operation") || "pipeline";
  const workflow = inventory.data?.find((item) => item.family === family);
  const instrument = family === "acquisition" ? url.get("instrument") : null;
  const recipe = instrument
    ? ""
    : (url.get("recipe") ?? workflow?.recipes[0] ?? "");
  const scope = context.environment + "/" + context.registry;
  const selection = instrument
    ? {
        "requests.1.exchange": url.get("exchange"),
        "requests.1.instrument_type": url.get("instrument_type"),
        "requests.1.market_category": url.get("market_category"),
        "requests.1.scope.identifier": instrument,
      }
    : null;
  const market = useQuery({
    queryKey: ["market-draft", scope, selection],
    queryFn: () => {
      if (
        !selection ||
        !Object.values(selection).every((value) => value && value.length <= 128)
      )
        throw new Error(
          "Return to Markets to select the exchange, instrument type and market category.",
        );
      return post<Form>("/workflows/form", {
        text: workflow?.template?.replace(
          /^# Working example.*$/m,
          "# Draft from Markets. Confirm eligibility and coverage.",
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
      {workflow && (
        <>
          <div className="between">
            <label className="row">
              <Workflow /> Managed recipe
              <select
                value={recipe}
                onChange={(event) =>
                  navigate(
                    "/workflows?family=" +
                      family +
                      "&recipe=" +
                      event.target.value,
                  )
                }
              >
                {workflow.recipes.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
                {workflow.template && <option value="">+ New recipe</option>}
              </select>
            </label>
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
              Draft from Markets · {instrument}. Review the dates and data type
              before saving.
            </p>
          )}
          {source ? (
            <Editor
              workflow={workflow}
              scope={identity}
              key={identity + recipe}
              recipe={recipe}
              source={source}
              navigate={navigate}
            />
          ) : (
            !instrument &&
            !recipe && (
              <div className="panel pad stack">
                <h2>Bind a local source first</h2>
                <p>
                  {family === "convert"
                    ? "Create a conversion recipe from a verified upstream source in the terminal workspace."
                    : "Choose a trusted file outside the browser. Edit its declaration locally, then refresh this library to validate and run it."}
                </p>
                {family !== "convert" && (
                  <code>
                    ft acquisition{" "}
                    {family === "registration" ? "register" : "import"} new
                    my_data --from ./recordings/trades.csv
                  </code>
                )}
                <a
                  className="op-link"
                  target="_blank"
                  rel="noreferrer"
                  href={
                    "https://flowdrivenml.github.io/finthesis/workflows/" +
                    guides[family] +
                    "/"
                  }
                >
                  Open the {family} guide ↗
                </a>
              </div>
            )
          )}
        </>
      )}
    </>
  );
}

function Facts({ heading, items }: { heading: string; items: Fields }) {
  if (!items.length) return null;
  return (
    <section className="op-facts">
      <h3>{heading}</h3>
      <dl>
        {items.map(([name, value], i) => (
          <div key={i}>
            <dt className="muted">{name}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
function EvidenceTable({ table }: { table: Table }) {
  if (!table.total) return null;
  return (
    <div>
      <h3>
        {table.title} · {table.total}
      </h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {table.columns.map((name, i) => (
                <th key={i}>{name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.records.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.total > table.records.length && (
        <p className="muted">
          Showing the first {table.records.length} records.
        </p>
      )}
    </div>
  );
}
function Messages({ items }: { items: string[] }) {
  return (
    <>
      {items.map((message, i) => (
        <p key={i} className="op-warning">
          {message}
        </p>
      ))}
    </>
  );
}
function DetailView({ detail, navigate }: { detail: Detail } & Nav) {
  const run = detail.run;
  const family = run.operation.toLowerCase();
  const recovery =
    family === "pipeline"
      ? "resume"
      : ["normalize", "merge"].includes(family)
        ? "register"
        : "";
  return (
    <>
      <div className="between">
        <h2>
          {run.operation} · {run.recipe || run.action}
        </h2>
        <Status state={run.status} />
      </div>
      {run.liveness && (
        <p className="op-warning">
          Process liveness {run.liveness}. An indexed run alone cannot establish
          that the process is active.
        </p>
      )}
      {detail.parent && (
        <button onClick={() => navigate("/runs/" + detail.parent)}>
          Open parent run · {detail.parent}
        </button>
      )}
      <Facts heading="Processing and publication" items={detail.lifecycle} />
      <Messages items={detail.messages} />
      {recovery &&
        !["running", "complete", "completed", "success", "registered"].includes(
          run.status,
        ) && (
          <section className="stack">
            <h3>Recovery</h3>
            <p className="muted">
              {recovery === "register"
                ? "Use only after physical verification when registration is pending. Forge checks the retained execution intent."
                : "Review this pipeline using its retained evidence. Processing stages may have artifacts without a separate child run."}
            </p>
            <Submit
              request={{ family, reference: run.identity, action: recovery }}
              navigate={navigate}
            />
          </section>
        )}
      <Facts heading="Run identity" items={detail.identity} />
      <Facts heading="Timing" items={detail.timing} />
      {[
        detail.attempts,
        detail.attempt_evidence,
        detail.children,
        ...detail.resources,
      ].map((table, i) => (
        <EvidenceTable key={i} table={table} />
      ))}
      <Facts heading="Retained artifacts" items={detail.artifacts} />
      {detail.commands.length > 0 && (
        <details>
          <summary>Inspect in the terminal</summary>
          <pre>{detail.commands.join("\n")}</pre>
        </details>
      )}
    </>
  );
}
function ReportView({ report }: { report: Report }) {
  return (
    <>
      <div className="between">
        <h2>{report.title}</h2>
        <Status state={report.status} />
      </div>
      <Messages items={report.diagnostics} />
      <Facts heading="Identity" items={report.identity} />
      <Facts heading="Lifecycle" items={report.lifecycle} />
      <Facts heading="Inputs" items={report.inputs} />
      <Facts heading="Outputs" items={report.outputs} />
      {report.tables.map((table, i) => (
        <EvidenceTable key={i} table={table} />
      ))}
      <Facts heading="Evidence" items={report.artifacts} />
      {report.unknown_fields.length > 0 && (
        <p className="muted">
          Additional fields · {report.unknown_fields.join(", ")}
        </p>
      )}
      {report.machine_command && <code>{report.machine_command}</code>}
    </>
  );
}
function LogView({ logs }: { logs: Logs }) {
  const [filter, setFilter] = useState("");
  const matches = (value: string) =>
    value.toLowerCase().includes(filter.toLowerCase());
  const events = logs.events.filter((row) => matches(row.join(" ")));
  return (
    <>
      <input
        type="search"
        aria-label="Search loaded logs"
        value={filter}
        placeholder="Search loaded events and output"
        onChange={(event) => setFilter(event.target.value)}
      />
      {logs.notice && <p className="op-warning">{logs.notice}</p>}
      {(logs.history_removed ||
        logs.truncated ||
        logs.streams.some((s) => s.truncated)) && (
        <p className="op-warning">
          History is partial. Some output was truncated or removed.
        </p>
      )}
      {!logs.events.length && !logs.streams.length && (
        <p className="muted">No retained logs available.</p>
      )}
      {logs.events.length > 0 && (
        <div>
          <h3>
            Events · {events.length} of {logs.events.length}
          </h3>
          <pre>{events.map((row) => row.join("  ")).join("\n")}</pre>
        </div>
      )}
      {logs.streams.map((stream, i) => (
        <div key={i}>
          <h3>{stream.name}</h3>
          <pre>
            {stream.content.split("\n").filter(matches).join("\n") ||
              "No matching output."}
          </pre>
        </div>
      ))}
    </>
  );
}
function DiagnosticView({ page }: { page: Diagnostics }) {
  const [stage, setStage] = useState("");
  const [severity, setSeverity] = useState("");
  const shown = page.entries.filter(
    (item) =>
      (!stage || item.stage === stage) &&
      (!severity || item.severity === severity),
  );
  return (
    <>
      <div>
        <h2>Diagnostic coverage</h2>
        <p className="muted">
          {page.more || page.notices.length
            ? "Partial evidence. "
            : "Bounded evidence scan. "}
          Missing reports and logs cannot establish success.
        </p>
      </div>
      <Messages items={page.notices} />
      <Facts
        heading="Reported stages"
        items={page.stages.map((s) => [
          s.name,
          [s.state, s.phase, s.child].filter(Boolean).join(" · "),
        ])}
      />
      <div className="row">
        <select
          aria-label="Filter by stage"
          value={stage}
          onChange={(event) => setStage(event.target.value)}
        >
          <option value="">All stages</option>
          {[...new Set(page.entries.map((item) => item.stage))].map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <select
          aria-label="Filter by severity"
          value={severity}
          onChange={(event) => setSeverity(event.target.value)}
        >
          <option value="">All severities</option>
          {[...new Set(page.entries.map((item) => item.severity))].map(
            (name) => (
              <option key={name}>{name}</option>
            ),
          )}
        </select>
        <span className="muted">
          {shown.length} of {page.entries.length} loaded
        </span>
      </div>
      {!shown.length && <p>No matching entries in the loaded evidence.</p>}
      {shown.map((entry, i) => (
        <article key={i} className="op-diagnostic">
          <div className="row">
            <Status state={entry.severity} />
            {entry.stage}
            <code>
              {entry.source} {entry.line}
            </code>
          </div>
          <p>{entry.message}</p>
          <p className="muted">{entry.resolution}</p>
        </article>
      ))}
      {page.more && (
        <p className="op-warning">
          Additional evidence remains. Continue in the terminal workspace for a
          deeper scan.
        </p>
      )}
    </>
  );
}
function RunPage({ run, navigate }: { run: string } & Nav) {
  const [view, setView] = useState("show");
  const [limit, setLimit] = useState(100);
  const record = useQuery({
    queryKey: ["run", run, view, limit],
    queryFn: ({ signal }) =>
      api<Detail | Report | Logs | Diagnostics>(
        "/runs/" +
          encodeURIComponent(run) +
          "?view=" +
          view +
          "&limit=" +
          limit,
        signal,
      ),
    retry: false,
  });
  const data = record.data;
  return (
    <>
      <div className="between">
        <button onClick={() => navigate("/runs")}>
          <ArrowLeft />
          Runs
        </button>
        <button onClick={() => record.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <div>
        <h1>Run evidence</h1>
        <code>{run}</code>
      </div>
      <div className="row">
        {["show", "report", "diagnostics", "logs"].map((item) => (
          <button
            key={item}
            aria-pressed={item === view}
            onClick={() => setView(item)}
          >
            {item === "show" ? "Overview" : title(item)}
          </button>
        ))}
        {view === "logs" && (
          <label>
            Record limit{" "}
            <select
              value={limit}
              onChange={(event) => setLimit(Number(event.target.value))}
            >
              {[25, 100, 250, 500].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      <ErrorNotice error={record.error} />
      {record.isFetching && <p role="status">Reading retained evidence…</p>}
      {data && (
        <div className="panel pad stack">
          {"run" in data ? (
            <DetailView detail={data} navigate={navigate} />
          ) : "streams" in data ? (
            <LogView logs={data} />
          ) : "entries" in data ? (
            <DiagnosticView page={data} />
          ) : (
            <ReportView report={data} />
          )}
        </div>
      )}
    </>
  );
}
function Activity({ value }: { value: unknown }) {
  if (!value || typeof value !== "object") return null;
  const data = value as { stages?: unknown; acquisition?: unknown };
  const stages = Array.isArray(data.stages)
    ? data.stages.filter(
        (
          stage,
        ): stage is {
          name: string;
          state: string;
          summary: string;
          phase: string;
        } =>
          stage &&
          typeof stage.name === "string" &&
          typeof stage.state === "string",
      )
    : [];
  const files = (data.acquisition ?? data) as {
    files?: Record<string, string>;
    requests?: { finished: string };
    total_requests?: string;
  };
  return (
    <>
      {stages.length > 0 && (
        <div className="op-flow panel">
          {stages.map((stage) => (
            <div key={stage.name}>
              <h3>{title(stage.name)}</h3>
              <Status state={stage.state} />
              <p className="muted">
                {stage.phase} · {stage.summary}
              </p>
            </div>
          ))}
        </div>
      )}
      {files.files && files.requests && (
        <Facts
          heading={
            "Acquisition · " +
            files.requests.finished +
            " of " +
            files.total_requests +
            " requests"
          }
          items={Object.entries(files.files).map(([field, count]) => [
            title(field),
            count,
          ])}
        />
      )}
    </>
  );
}
function Monitor({ id, navigate }: { id: string } & Nav) {
  const query = useQueryClient();
  const path = "/operations/" + encodeURIComponent(id);
  const status = useQuery({
    queryKey: ["operation", id],
    queryFn: ({ signal }) => api<Operation>(path, signal),
    retry: false,
    refetchInterval: (query) => (query.state.data?.active ? 1200 : false),
  });
  const stop = useMutation({
    mutationFn: () => post<Operation>(path + "/cancel"),
    onSuccess: (data) => query.setQueryData(["operation", id], data),
  });
  const item = status.data;
  useEffect(() => {
    if (item && !item.active) {
      void query.invalidateQueries({ queryKey: ["runs"] });
      void query.invalidateQueries({ queryKey: ["operations"] });
    }
  }, [item, query]);
  return (
    <section className="panel stack pad">
      <ErrorNotice error={status.error || stop.error} />
      {item && (
        <>
          <div className="between">
            <h2>
              {title(item.action)} · {item.reference}
            </h2>
            <Status state={item.state} />
          </div>
          <div className="between">
            <span className="muted">
              {title(item.environment)} · {stamp(item.started_at)} UTC
            </span>
            <div className="row">
              {item.run_id && (
                <button onClick={() => navigate("/runs/" + item.run_id)}>
                  Run evidence <ChevronRight />
                </button>
              )}
              {item.active && (
                <button
                  className="danger"
                  disabled={stop.isPending}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Interrupt this operation and wait for cleanup?",
                      )
                    )
                      stop.mutate();
                  }}
                >
                  <Square />
                  {stop.isPending ? "Waiting for cleanup…" : "Cancel"}
                </button>
              )}
            </div>
          </div>
          {item.events?.length ? (
            <div className="row">
              {item.events.map(([when, phase], index) => (
                <span className="mono muted" key={index}>
                  {stamp(when).slice(11)} · {phase}
                </span>
              ))}
            </div>
          ) : null}
          {item.error && (
            <p className="op-warning" role="alert">
              {item.error}
            </p>
          )}
          {item.progress != null && (
            <>
              <Activity value={item.progress} />
              <details>
                <summary>Progress</summary>
                <pre>{JSON.stringify(item.progress, null, 2)}</pre>
              </details>
            </>
          )}
          {item.result != null && (
            <details open>
              <summary>Result preview</summary>
              <pre>{JSON.stringify(item.result, null, 2)}</pre>
            </details>
          )}
        </>
      )}
    </section>
  );
}
function Runs({ navigate }: Nav) {
  const [search, setSearch] = useState("");
  const [operation, setOperation] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({
    search,
    operation,
    status,
    offset: String(offset),
    limit: "30",
  });
  type Page = {
    runs: (Run & { run_id: string; started_at: string })[];
    more: boolean;
  };
  const records = useQuery({
    queryKey: ["runs", params.toString()],
    queryFn: ({ signal }) => api<Page>("/runs?" + params, signal),
  });
  const history = useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) =>
      api<{ operations: Operation[] }>("/operations", signal),
    refetchInterval: 4000,
  });
  const items = history.data?.operations ?? [];
  const selected =
    new URLSearchParams(location.search).get("operation") ||
    items.find((item) => item.active)?.id;
  return (
    <>
      <div className="between">
        <h1>Runs</h1>
        <div className="row">
          <button
            onClick={() => {
              records.refetch();
              history.refetch();
            }}
          >
            <RefreshCw />
            Refresh
          </button>
          <button onClick={() => navigate("/workflows")}>
            <Workflow />
            Workflows
          </button>
        </div>
      </div>
      <ErrorNotice error={history.error || records.error} />
      {items.length > 0 && (
        <label className="row">
          Studio session
          <select
            value={selected ?? ""}
            onChange={(event) =>
              navigate(
                event.target.value
                  ? "/runs?operation=" + event.target.value
                  : "/runs",
              )
            }
          >
            <option value="">Recent operations</option>
            {items.map((item) => (
              <option key={item.id} value={item.id}>
                {stamp(item.started_at)} · {item.action} · {item.reference} ·{" "}
                {item.state}
              </option>
            ))}
          </select>
        </label>
      )}
      {selected && <Monitor key={selected} id={selected} navigate={navigate} />}
      <section className="panel stack pad">
        <div>
          <h2>Registry history</h2>
          <p className="muted">
            Indexed runs persist across sessions. A running record alone cannot
            prove process liveness.
          </p>
        </div>
        <div className="row">
          <input
            aria-label="Search runs"
            type="search"
            placeholder="ID, action or recipe"
            value={search}
            maxLength={160}
            onChange={(event) => {
              setSearch(event.target.value);
              setOffset(0);
            }}
          />
          <select
            aria-label="Operation"
            value={operation}
            onChange={(event) => {
              setOperation(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All workflows</option>
            {["pipeline", "acquisition", "normalize", "merge", "convert"].map(
              (value) => (
                <option key={value} value={value}>
                  {title(value)}
                </option>
              ),
            )}
          </select>
          <select
            aria-label="Run status"
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All states</option>
            {[
              "running",
              "completed",
              "partial",
              "stopped",
              "unknown",
              "failed",
              "blocked",
              "interrupted",
              "cancelled",
              "prepared",
            ].map((value) => (
              <option key={value} value={value}>
                {title(value)}
              </option>
            ))}
          </select>
        </div>
        {records.isFetching && <p role="status">Loading runs…</p>}
        {records.data?.runs.length === 0 && (
          <p>
            No indexed runs match this view. Validation and planning may only
            appear in the Studio session above.
          </p>
        )}
        {!!records.data?.runs.length && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Workflow</th>
                  <th>Recipe</th>
                  <th>State</th>
                  <th>Started · UTC</th>
                  <th>Elapsed</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {records.data.runs.map((run) => (
                  <tr key={run.run_id}>
                    <td>
                      <button
                        title={run.run_id}
                        onClick={() => navigate("/runs/" + run.run_id)}
                      >
                        {run.operation} · {run.action} <ChevronRight />
                      </button>
                    </td>
                    <td className="mono">{run.recipe || "—"}</td>
                    <td>
                      <Status state={run.status} />
                    </td>
                    <td>{stamp(run.started_at)}</td>
                    <td>{run.elapsed}</td>
                    <td>{run.outcome || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {(offset > 0 || records.data?.more) && (
          <div className="between">
            <button
              disabled={offset === 0}
              onClick={() => setOffset(offset - 30)}
            >
              Previous
            </button>
            Page {offset / 30 + 1}
            <button
              disabled={!records.data?.more}
              onClick={() => setOffset(offset + 30)}
            >
              Next
            </button>
          </div>
        )}
      </section>
    </>
  );
}

export default function Operations(props: Workspace) {
  const { page, navigate } = props;
  const run = location.pathname.split("/")[2];
  return (
    <div className="op-workspace stack">
      {page === "workflows" ? (
        <Workflows {...props} />
      ) : run ? (
        <RunPage run={run} navigate={navigate} />
      ) : (
        <Runs navigate={navigate} />
      )}
    </div>
  );
}
