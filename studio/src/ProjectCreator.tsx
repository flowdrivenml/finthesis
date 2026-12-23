import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderPlus } from "lucide-react";
import { api, post, type Workspace, type Project } from "./api";
import type { components } from "./schema";
import { EnvironmentSelect, useEnvironments } from "./Environments";
import { NotebookFields, useDraft } from "./NotebookFields";
import { editorTab, parameters, label, type Editor } from "./notebooks";
import { interval } from "./time";
import { bundleTitle, projectNamePattern, storedName } from "./names";
import { FromBundle } from "./projects/FromBundle";
import { useBundles, useStarters } from "./projects/Starters";

type Schema = components["schemas"];
type Plan = { review: Schema["Review"]; proposal: Schema["Proposal"] };
export function ProjectSettings({
  project,
  open,
}: {
  project: Project;
  open?: boolean;
}) {
  const client = useQueryClient();
  const envs = useEnvironments();
  const [chosen, set] = useState(project.environment);
  const update = useMutation({
    mutationFn: () =>
      post("/environments/assign", {
        project: project.id,
        environment: chosen,
      }),
    onSuccess: () =>
      Promise.all(
        ["projects", "environments"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
  });
  return (
    <details className="my-2" open={open}>
      <summary>
        Python ·{" "}
        {envs.data?.find((e) => e.id === project.environment)?.name ??
          "Check project settings"}
      </summary>
      <div className="row py-2">
        <EnvironmentSelect value={chosen} onChange={set} />
        <button
          disabled={update.isPending || project.environment === chosen}
          onClick={() => update.mutate()}
        >
          Apply to project
        </button>
      </div>
      <p className="muted">
        Notebook overrides take precedence. Save your work and restart active
        sessions to switch interpreters.
      </p>
      {update.error && <p role="alert">{update.error.message}</p>}
    </details>
  );
}

export function ProjectCreator({ workspace }: { workspace: Workspace }) {
  const { select, navigate } = workspace;
  const params = new URLSearchParams(location.search);
  const client = useQueryClient();
  const [name, setName] = useState("");
  const stored = storedName(name);
  const [description, describe] = useState("");
  const [environment, choose] = useState(
    params.get("environment") || "standard",
  );
  const [isolated, isolate] = useState(false);
  const [runtime, setRuntime] = useState("");
  const [python, setPython] = useState("3.13");
  const [initial, include] = useState(params.get("new") === "notebook");
  const [editor, setEditor] = useState<Editor>(
    params.get("editor") === "jupyter" ? "jupyter" : "marimo",
  );
  const draft = useDraft("new", editor, true, params.get("template") ?? "");
  const starters = useStarters();
  const bundles = useBundles();
  const [source, setSource] = useState(
    params.get("starter") ?? params.get("bundle") ?? "",
  );
  const starter = starters.data?.find((s) => s.key === source);
  const bundle = bundles.data?.find((b) => b.reference === source);
  const [stage, setStage] = useState("");
  const [key, setKey] = useState("");
  const [stream, setStream] = useState("");
  const [start, from] = useState("");
  const [end, to] = useState("");
  const [search, find] = useState("");
  const [created, retain] = useState<Project>();
  const [plan, review] = useState<Plan>();
  const [file, save] = useState("");
  const [status, report] = useState("");
  const datasets = useQuery({
    queryKey: ["initial", stage, search],
    enabled: !!stage && initial,
    queryFn: ({ signal }) =>
      api<Schema["Page"]>(
        "/datasets?stage=" + stage + "&search=" + encodeURIComponent(search),
        signal,
      ),
  });
  const detail = useQuery({
    queryKey: ["initial-dataset", key],
    enabled: !!key && initial,
    queryFn: ({ signal }) =>
      api<Schema["Detail"]>("/datasets/" + encodeURIComponent(key), signal),
  });
  function finish(project: Project, path?: string) {
    select(project.id);
    navigate(
      path
        ? "/notebooks/" + project.id + "?file=" + encodeURIComponent(path)
        : "/projects/" + project.id,
    );
  }
  const create = useMutation({
    mutationFn: async (tab: Window | null) => {
      let id = environment;
      if (isolated && !created) {
        report("Installing Python and notebook tools…");
        const installed = await post<{ id: string }>("/environments/create", {
          name: runtime,
          python,
          packages: [],
        });
        id = installed.id;
        choose(id);
        isolate(false);
        void client.invalidateQueries({ queryKey: ["environments"] });
      }
      report("Creating the project…");
      const project =
        created ??
        (await post<Project>("/projects", {
          name: stored,
          description,
          environment: id,
          starter: starter?.key ?? "",
        }));
      retain(project);
      localStorage.setItem("editor:" + project.id, editor);
      void client.invalidateQueries({ queryKey: ["projects"] });
      if (!initial || starter) {
        finish(project);
        return;
      }
      if (!draft.template) throw new Error("Choose a template.");
      const body = {
        name: draft.name,
        template: draft.template.reference,
        editor,
        parameters: parameters(draft.template, draft.params),
      };
      if (stage && !plan) {
        report("Checking the selected data…");
        const proposal = {
          python_environment: "",
          ...body,
          project: project.id,
          key,
          stream,
          time_field: "event_timestamp_ns" as const,
          ...interval(start, end),
        };
        review({
          proposal,
          review: await post<Schema["Review"]>(
            "/research/selections/preview",
            proposal,
          ),
        });
        return;
      }
      report("Preparing the notebook…");
      const result = plan
        ? await post<Schema["Review"]>("/research/selections/confirm", {
            ...plan.proposal,
            digest: plan.review.digest,
          })
        : await post<{ notebook: string }>(
            "/projects/" + project.id + "/notebooks",
            body,
          );
      save(result.notebook);
      await client.invalidateQueries({ queryKey: ["projects"] });
      report("Starting " + label[editor] + "…");
      const opened = await post<Schema["Status"]>(
        "/projects/" +
          project.id +
          (editor === "marimo" ? "/marimo/" : "/lab/") +
          "open",
        { notebook: result.notebook },
      );
      if (!opened.url)
        throw new Error(
          opened.message || "Open the saved file from Notebooks.",
        );
      if (tab && !tab.closed) tab.location.replace(opened.url);
      finish(project, result.notebook);
    },
    onError: (_, tab) => tab?.close(),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["environments"] });
    },
  });
  const startFrom = (
    <label>
      Start from
      <select
        aria-label="Start from"
        value={source}
        disabled={!!created || create.isPending}
        onChange={(e) => setSource(e.target.value)}
      >
        <option value="">A blank project</option>
        {starters.data?.map((s) => (
          <option key={s.key} value={s.key}>
            {s.title}
          </option>
        ))}
        {bundles.data?.map((b) => (
          <option key={b.reference} value={b.reference}>
            {bundleTitle(b.reference)}
          </option>
        ))}
      </select>
    </label>
  );
  if (bundle)
    return (
      <div className="panel pad stack project-create">
        <div className="between">
          <h2>New project</h2>
          <button type="button" onClick={() => navigate("/projects")}>
            Cancel
          </button>
        </div>
        {startFrom}
        <FromBundle
          key={source}
          item={bundle}
          choose={(id) => {
            select(id);
            navigate("/projects/" + id);
          }}
        />
      </div>
    );
  return (
    <form
      className="panel pad stack project-create"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate(
          initial && !starter && (!stage || plan) ? editorTab() : null,
        );
      }}
    >
      <div className="between">
        <h2>{created ? "Project created · " + stored : "New project"}</h2>
        <button
          type="button"
          disabled={create.isPending}
          onClick={() =>
            created ? finish(created, file) : navigate("/projects")
          }
        >
          {created ? "View project" : "Cancel"}
        </button>
      </div>
      {file ? (
        <p role="status">Saved {file}. Open it from your project.</p>
      ) : plan ? (
        <div className="stack">
          <h3>Review initial dataset</h3>
          <dl className="facts">
            {Object.entries({
              Destination: plan.review.destination,
              Template: plan.review.template,
              Python: plan.review.python_environment,
              Registry: plan.review.environment + " · " + plan.review.registry,
              Streams: plan.review.inputs.join(", "),
              Time:
                "event_timestamp_ns [" +
                (plan.review.start ?? "unbounded") +
                ", " +
                (plan.review.end ?? "unbounded") +
                ")",
            }).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <button
            type="button"
            disabled={create.isPending}
            onClick={() => {
              review(undefined);
              create.reset();
            }}
          >
            Edit selection
          </button>
        </div>
      ) : (
        <>
          {startFrom}
          {starter && (
            <p className="muted">
              {starter.description} Creates {starter.notebooks.join(", ")}.
            </p>
          )}
          <fieldset className="stack" disabled={!!created || create.isPending}>
            <div className="project-fields">
              <label>
                Project name
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                  pattern={projectNamePattern}
                  title="Letters, digits, spaces, underscores and hyphens"
                  placeholder="liquidity"
                  aria-describedby={
                    stored !== name ? "project-stored-name" : undefined
                  }
                />
                {stored && stored !== name && (
                  <small id="project-stored-name" className="muted">
                    Will be created as <code>{stored}</code>
                  </small>
                )}
              </label>
              <label>
                Description
                <input
                  value={description}
                  onChange={(e) => describe(e.target.value)}
                  maxLength={500}
                  placeholder="Research question or scope"
                />
              </label>
            </div>
            <div className="row">
              {isolated ? (
                <>
                  <label>
                    Environment name
                    <input
                      value={runtime}
                      onChange={(e) => setRuntime(e.target.value)}
                      required
                      pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,63}"
                    />
                  </label>
                  <label>
                    Python version
                    <select
                      value={python}
                      onChange={(e) => setPython(e.target.value)}
                    >
                      {["3.12", "3.13", "3.14"].map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  </label>
                </>
              ) : (
                <EnvironmentSelect value={environment} onChange={choose} />
              )}
              <label className="row">
                <input
                  type="checkbox"
                  checked={isolated}
                  onChange={(e) => isolate(e.target.checked)}
                />
                Create isolated environment
              </label>
            </div>
            {isolated && (
              <p className="muted">
                Installs the research tools with uv. The environment remains
                available if a later step fails.
              </p>
            )}
            {!starter && (
              <>
                <label>
                  Preferred editor
                  <select
                    value={editor}
                    onChange={(e) => {
                      draft.reset();
                      setEditor(e.target.value as Editor);
                    }}
                  >
                    <option value="marimo">marimo</option>
                    <option value="jupyter">JupyterLab</option>
                  </select>
                </label>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={initial}
                    onChange={(e) => include(e.target.checked)}
                  />
                  Include an initial notebook
                </label>
              </>
            )}
          </fieldset>
          {initial && !starter && (
            <fieldset disabled={create.isPending} className="stack">
              <div className="project-fields">
                <NotebookFields
                  draft={draft}
                  editor={editor}
                  choose={setEditor}
                  showEditor={false}
                />
              </div>
              <label>
                Initial dataset
                <select
                  value={stage}
                  onChange={(e) => {
                    setStage(e.target.value);
                    setKey("");
                    setStream("");
                  }}
                >
                  <option value="">No data binding</option>
                  {["Normalized", "Merged", "Converted"].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              {stage && (
                <>
                  <div className="project-fields">
                    <label>
                      Search datasets
                      <input
                        type="search"
                        value={search}
                        onChange={(e) => {
                          find(e.target.value);
                          setKey("");
                          setStream("");
                        }}
                      />
                    </label>
                    <label>
                      Dataset
                      <select
                        required
                        value={key}
                        onChange={(e) => {
                          setKey(e.target.value);
                          setStream("");
                        }}
                      >
                        <option value="">Select a dataset</option>
                        {datasets.data?.rows.map((r) => (
                          <option key={r.key} value={r.key}>
                            {r.output_ref ?? "Publication " + r.publication} ·{" "}
                            {r.start ?? r.key}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  {datasets.data && !datasets.data.rows.length && (
                    <p>
                      No matching data. Create a notebook without a binding or
                      prepare a dataset in Workflows.
                    </p>
                  )}
                  {!!key && (
                    <label>
                      Stream
                      <select
                        value={stream}
                        onChange={(e) => setStream(e.target.value)}
                        required
                      >
                        <option value="">Select a stream</option>
                        {detail.data?.streams?.map((s) => (
                          <option key={s.key} value={s.key}>
                            {s.exchange} · {s.symbol ?? s.stream_id} · {s.kind}{" "}
                            · {s.stream_id}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {detail.data?.reason && (
                    <p role="alert">{detail.data.reason}</p>
                  )}
                  <div className="project-fields">
                    <label>
                      Start · inclusive
                      <input
                        value={start}
                        onChange={(e) => from(e.target.value)}
                        placeholder="UTC or Unix nanoseconds"
                      />
                    </label>
                    <label>
                      End · exclusive
                      <input
                        value={end}
                        onChange={(e) => to(e.target.value)}
                        placeholder="UTC or Unix nanoseconds"
                      />
                    </label>
                  </div>
                  <small>
                    Leave both bounds empty for the full selected stream. Review
                    the binding before creating your notebook.
                  </small>
                </>
              )}
            </fieldset>
          )}
        </>
      )}
      {[create.error, datasets.error, detail.error, draft.templates.error].map(
        (err) =>
          err && (
            <p key={err.message} role="alert">
              {err.message}
            </p>
          ),
      )}
      {create.isPending && <p role="status">{status}</p>}
      {!file && (
        <div className="row">
          <button
            className="primary"
            disabled={
              create.isPending ||
              (!starter && initial && (!draft.template || (!!stage && !stream)))
            }
          >
            <FolderPlus />
            {!initial || starter
              ? "Create project"
              : stage && !plan
                ? created
                  ? "Review data"
                  : "Create project & review data"
                : "Create & open in " + label[editor]}
          </button>
        </div>
      )}
    </form>
  );
}
