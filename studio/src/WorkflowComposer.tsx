import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Layers, RefreshCw, GitMerge } from "lucide-react";
import { api, post } from "./api";
import type { Detail } from "./model";
import { ErrorNotice } from "./OperationControls";
import { Picker, InputList } from "./WorkflowPicker";

export type RecipeRequest = {
  index: number;
  exchange: string;
  market_category: string;
  instrument_type: string;
  data_type: string;
  scope_kind: string;
  identifier: string;
};

export type Form = {
  text: string;
  fields: { key: string; value: string }[];
  omittedFields: number;
  requests: RecipeRequest[];
  archives: string[];
  files: string[];
  conversion: boolean;
  sourcePublication: string | null;
  registeredGroups: string[];
  pinned: boolean;
  derivedSource: string | null;
  approved: string[];
  appended?: number | null;
  skipped?: string[] | null;
};
type Draft = { text: string };
type Family = { family: string; recipes: string[] };
type Props = {
  scope: string;
  family: string;
  inventory: Family[];
  form: Form;
  change: (text: string) => void;
  testing: boolean;
  busy: boolean;
  pending: (v: boolean) => void;
  conversionFocus?: number;
};
type Update = (path: string, body: Record<string, unknown>) => void;

function Derived({ source, apply }: { source: Family; apply: Update }) {
  const [name, choose] = useState("");
  const file = useQuery({
    queryKey: ["recipe", source.family, name],
    queryFn: ({ signal }) =>
      api<{ version: string; text: string }>(
        "/workflows/" + source.family + "/" + encodeURIComponent(name),
        signal,
      ),
    enabled: !!name,
  });
  return (
    <section className="stack">
      <div className="row">
        <label>
          {source.family === "normalize" ? "Normalization" : "Acquisition"}{" "}
          recipe
          <select value={name} onChange={(event) => choose(event.target.value)}>
            <option value="">Select a recipe</option>
            {source.recipes.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </label>
        <button
          disabled={!file.data}
          onClick={() =>
            apply("derive", {
              family: source.family,
              name,
              version: file.data?.version,
            })
          }
        >
          Replace draft from recipe
        </button>
      </div>
      <p className="muted">
        {source.family === "normalize"
          ? "Resolve the normalization recipe’s registered streams at preparation. Review the derived selection and interval before saving."
          : "Copy the selected requests and interval. The new draft can be edited independently."}
      </p>
      <ErrorNotice error={file.error} />
      {file.data && (
        <details>
          <summary>Review {name}.toml</summary>
          <pre>{file.data.text}</pre>
        </details>
      )}
    </section>
  );
}

function References({
  scope,
  form,
  pipeline,
  apply,
}: {
  scope: string;
  form: Form;
  pipeline: boolean;
  apply: Update;
}) {
  const [target, setTarget] = useState(
    form.fields.find(({ key }) => key.endsWith("target_quote"))?.value ?? "USD",
  );
  const [mode, choose] = useState("automatic");
  const [streams, select] = useState<string[]>([]);
  const [reference, setReference] = useState({ key: "", publication: "" });
  const detail = useQuery({
    queryKey: ["reference-streams", reference.key],
    queryFn: ({ signal }) =>
      api<Detail>("/datasets/" + encodeURIComponent(reference.key), signal),
    enabled: !!reference.key,
  });
  const candidates =
    detail.data?.streams?.filter((stream) =>
      ["trade", "trades"].includes(stream.kind),
    ) ?? [];
  const source = form.sourcePublication;
  return (
    <section className="stack">
      <p className="muted">
        Set the target currency and reference policy. Applying this selection
        replaces previous reference IDs and ranking settings in the draft.
      </p>
      <div className="row">
        <label>
          Target quote currency
          <input
            value={target}
            onChange={(event) => setTarget(event.target.value.toUpperCase())}
          />
        </label>
        <label>
          Reference policy
          <select value={mode} onChange={(e) => choose(e.target.value)}>
            <option value="automatic">Automatic</option>
            <option value="manual">Manual trade streams</option>
          </select>
        </label>
      </div>
      <details>
        <summary>Choose a merged reference publication</summary>
        <Picker
          single
          view="Merged"
          scope={scope + "/references"}
          onApply={([publication, key]) => {
            setReference({ key, publication });
            select([]);
          }}
        />
      </details>
      <ErrorNotice error={detail.error} />
      {reference.key && (
        <div className="between">
          <h3>Publication {reference.publication}</h3>
          <button
            onClick={() => {
              setReference({ key: "", publication: "" });
              select([]);
            }}
          >
            Clear publication
          </button>
        </div>
      )}
      {mode === "manual" && (
        <>
          {detail.data && (
            <div className="wf-items">
              {!candidates.length && (
                <p>No eligible trade streams found in this publication.</p>
              )}
              {candidates.map((stream) => (
                <label key={stream.key}>
                  <input
                    type="checkbox"
                    checked={streams.includes(stream.stream_id)}
                    onChange={(event) =>
                      select(
                        event.target.checked
                          ? [...streams, stream.stream_id]
                          : streams.filter((item) => item !== stream.stream_id),
                      )
                    }
                  />
                  {stream.exchange} · {stream.symbol} · {stream.stream_id}
                </label>
              ))}
            </div>
          )}
          {!reference.key && (
            <label>
              Source trade stream IDs, comma separated
              <input
                value={streams.join(",")}
                onChange={(event) => select(event.target.value.split(","))}
              />
            </label>
          )}
        </>
      )}
      <div className="row">
        <button
          disabled={
            !target ||
            (mode === "manual" && !streams.some((item) => item.trim()))
          }
          onClick={() =>
            apply("references", {
              target,
              mode,
              streams:
                mode === "manual"
                  ? streams.map((item) => item.trim()).filter(Boolean)
                  : [],
              key: reference.key || null,
              publication:
                reference.publication && source !== reference.publication
                  ? reference.publication
                  : null,
            })
          }
        >
          {form.conversion ? "Apply conversion settings" : "Add conversion"}
        </button>
        {pipeline && form.conversion && (
          <button
            onClick={() =>
              apply("references", {
                target: "USD",
                mode: "automatic",
                streams: [],
                enabled: false,
              })
            }
          >
            Remove conversion
          </button>
        )}
      </div>
    </section>
  );
}

export function Composer({
  scope,
  family,
  inventory,
  form,
  change,
  testing,
  busy,
  pending,
  conversionFocus = 0,
}: Props) {
  const [view, setView] = useState("");
  useEffect(() => {
    if (conversionFocus > 0) {
      setView("references");
      document
        .getElementById("conversion-settings")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [conversionFocus]);
  const [resolve, setResolve] = useState(false);
  const compose = useMutation({
    mutationKey: ["recipe-edit", scope],
    mutationFn: ({
      path,
      body,
    }: {
      path: string;
      body: Record<string, unknown>;
    }) =>
      post<Draft>(
        "/composer/" + path,
        path === "derive" ? body : { text: form.text, family, ...body },
      ),
    onSuccess: ({ text }) => change(text),
    onSettled: () => pending(false),
  });
  const apply: Update = (path, body) => {
    pending(true);
    compose.mutate({ path, body });
  };
  const source = inventory.find(
    (item) =>
      item.family === (family === "normalize" ? "acquisition" : "normalize"),
  );
  const derive = ["normalize", "merge"].includes(family) && source;
  const exact = !form.pinned
    ? []
    : family === "normalize"
      ? form.archives
      : form.files;
  const showExact = family === "merge" || (family === "normalize" && testing);
  function switchView(name: string) {
    compose.reset();
    setResolve(false);
    setView(view === name ? "" : name);
  }
  if (
    !["normalize", "merge", "pipeline", "acquisition", "convert"].includes(
      family,
    )
  )
    return null;
  // Market requests moved to the instrument table; families with no
  // remaining tools (e.g. acquisition) get no toolbar at all.
  if (!showExact && !derive && !["pipeline", "convert"].includes(family))
    return null;
  if (family === "pipeline" && view !== "references") return null;
  return (
    <fieldset
      id="conversion-settings"
      className="wf-tools panel pad stack"
      disabled={busy}
    >
      <div className="row">
        {showExact && (
          <button
            aria-expanded={view === "datasets"}
            onClick={() => switchView("datasets")}
          >
            <Layers />
            {family === "normalize" ? "Raw archives" : "Normalized inputs"}
          </button>
        )}
        {derive && (
          <button
            aria-expanded={view === "source"}
            onClick={() => switchView("source")}
          >
            <GitMerge />
            From recipe
          </button>
        )}
        {family === "convert" && (
          <button
            aria-expanded={view === "references"}
            onClick={() => switchView("references")}
          >
            <RefreshCw />
            Conversion settings
          </button>
        )}
      </div>
      {view === "datasets" && (
        <>
          <InputList
            items={exact}
            remove={(remove) => apply("inputs", { keys: [], remove })}
          >
            {family === "normalize" ? "Archive IDs" : "Primary file IDs"}
          </InputList>
          {form.derivedSource && (
            <section className="stack">
              <h3>From {form.derivedSource}.toml</h3>
              <p className="muted">
                Approve publications to restrict discovery to their matching
                files. Preparation checks each file against the source requests
                and interval.
              </p>
              {form.approved.length > 0 && (
                <div className="row">
                  <strong>Approved · {form.approved.join(", ")}</strong>
                  <button
                    onClick={() => apply("inputs", { derived: true, keys: [] })}
                  >
                    Restore automatic discovery
                  </button>
                </div>
              )}
            </section>
          )}
          <p className="muted">
            Replacement creates a new configuration from the selected inputs.
            Review the exact identifiers, interval and settings in the draft.
          </p>
          {family === "normalize" && (
            <label>
              <input
                type="checkbox"
                checked={resolve}
                onChange={(event) => setResolve(event.target.checked)}
              />
              Resolve missing specifications when adding archives
              <small className="muted">
                This can contact the selected provider and record evidence in
                this registry.
              </small>
            </label>
          )}
          <Picker
            view={family === "normalize" ? "Raw" : "Normalized"}
            scope={scope}
            canAppend={exact.length > 0}
            derived={!!form.derivedSource}
            onApply={(keys, _, mode) => {
              setResolve(false);
              apply("inputs", {
                keys,
                resolve_specifications: family === "normalize" && resolve,
                whole: mode === "whole",
                derived: mode === "derived",
                append: mode === "append",
              });
            }}
          />
        </>
      )}
      {view === "source" && source && <Derived source={source} apply={apply} />}
      {view === "references" && (
        <References
          scope={scope}
          form={form}
          pipeline={family === "pipeline"}
          apply={apply}
        />
      )}
      <ErrorNotice error={compose.error} />
      {compose.isSuccess && (
        <span role="status" className="muted">
          Review the updated draft before saving.
        </span>
      )}
    </fieldset>
  );
}
