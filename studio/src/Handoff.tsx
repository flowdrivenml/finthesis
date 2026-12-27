import { EnvironmentSelect } from "./Environments";
import type { components, paths } from "./schema";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { BookOpen, Check, FlaskConical, X } from "lucide-react";
import { post, type Workspace } from "./api";
import { useLab, LabStatus } from "./lab";
import { NewProject } from "./Projects";
import { editorTab } from "./notebooks";
import type { Row, Selection, Stream } from "./model";
import { utc } from "./time";
import {
  formatDataType,
  formatExchange,
  formatMarketLabel,
} from "./marketIdentity";

import { type Editor, label, parameters } from "./notebooks";
import { NotebookFields, useDraft } from "./NotebookFields";
type Review =
  paths["/api/v1/research/selections/preview"]["post"]["responses"][200]["content"]["application/json"];
type Props = {
  workspace: Workspace;
  selection: Selection;
  row: Row;
  stream: Stream;
  streams: Stream[];
};

function Wizard({ workspace, selection, stream, streams, row }: Props) {
  const { project, select, projects } = workspace;
  const client = useQueryClient();
  const [environment, setEnvironment] = useState("");
  const [additional, include] = useState<string[]>([]);
  const [editor, setEditor] = useState<Editor>("marimo");
  const draft = useDraft(project, editor);
  const { name, params, template, templates } = draft;
  const preview = useMutation({
    mutationFn: async () => {
      if (!template) throw new Error("Choose a valid template.");
      const body: components["schemas"]["Proposal"] = {
        ...selection,
        python_environment: environment,
        ...(additional.length ? { additional_streams: additional } : {}),
        project,
        name,
        template: template.reference,
        editor,
        parameters: parameters(template, params),
      };
      return {
        body,
        review: await post<Review>("/research/selections/preview", body),
      };
    },
  });
  const plan = preview.data;
  const reviewed = plan?.review;
  // Follow the immutable destination even if a pending project creation completes.
  const destinationEditor = reviewed?.editor ?? editor;
  const lab = useLab(
    reviewed?.project ?? "",
    destinationEditor,
    reviewed?.notebook,
  );
  const confirm = useMutation({
    mutationFn: async (tab: Window | null | undefined) => {
      if (!plan) throw new Error("Review the selection first.");
      const created = await post<Review>("/research/selections/confirm", {
        ...plan.body,
        digest: plan.review.digest,
      });
      void client.invalidateQueries({ queryKey: ["projects"] });
      if (tab !== undefined) lab.launch.mutate(created.notebook, tab);
      return created;
    },
    onError: (_, tab) => tab?.close(),
  });
  function choose(id: string) {
    select(id);
    draft.reset();
  }
  return (
    <>
      <div className="panel pad">
        <div className="eyebrow">
          {row.stage} · {formatExchange(stream.exchange)} ·{" "}
          {formatDataType(stream.kind)}
        </div>
        <h2 className="mt-1">
          {stream.symbol ?? stream.stream_id}{" "}
          <span className="muted">
            {formatMarketLabel(stream.market_category, stream.instrument_type)}
          </span>
        </h2>
        <div className="mono mt-3">
          {row.output_ref
            ? "Output " + row.output_ref + " · " + row.target_quote
            : row.publication
              ? "Publication " + row.publication
              : row.key}
          <br />
          {selection.time_field}
          <br />
          {selection.start ? "≥ " + utc(selection.start) : "No lower bound"}
          <br />
          {selection.end ? "< " + utc(selection.end) : "No upper bound"}
        </div>
        {stream.files.length > 0 && (
          <p>Ordered files · {stream.files.join(", ")}</p>
        )}
      </div>
      {confirm.data ? (
        <>
          <h2 className="row">
            <Check />
            Notebook created
          </h2>
          <code>{confirm.data.destination}</code>
          <LabStatus lab={lab} />
          <p>
            Run the setup in {label[destinationEditor]} to reopen the reviewed
            data. Opening a notebook does not execute its cells.
          </p>
          <button
            disabled={lab.busy}
            className="primary"
            onClick={() => lab.launch.mutate(confirm.data.notebook)}
          >
            <BookOpen />
            Open existing notebook
          </button>
        </>
      ) : reviewed ? (
        <>
          <h2>Review notebook</h2>
          <dl className="facts">
            {Object.entries({
              Project:
                projects.find((p) => p.id === reviewed.project)?.name ??
                reviewed.project,
              Registry: reviewed.environment + " · " + reviewed.registry,
              "Python environment": reviewed.python_environment,

              Destination: reviewed.destination,
              Editor: label[destinationEditor],
              Runtime: reviewed.kernel,
              Template: reviewed.template,
              Dependencies: reviewed.dependencies.join(", ") || "None declared",
              Parameters: JSON.stringify(reviewed.parameters),
              Inputs: reviewed.inputs.join("\n"),
            }).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd className="mono">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="muted">
            This creates one notebook in your local project. No cells will run.
          </p>
          {confirm.error && <p role="alert">{confirm.error.message}</p>}
          <button
            disabled={confirm.isPending || !!confirm.error}
            className="primary"
            onClick={() => confirm.mutate(editorTab())}
          >
            Create &amp; open in {label[destinationEditor]}
          </button>
          <div className="between">
            <button
              disabled={confirm.isPending}
              onClick={() => {
                preview.reset();
                confirm.reset();
              }}
            >
              Edit selection
            </button>
            <button
              disabled={confirm.isPending || !!confirm.error}
              onClick={() => confirm.mutate(undefined)}
            >
              Create notebook
            </button>
          </div>
        </>
      ) : (
        <fieldset className="stack" disabled={preview.isPending}>
          {streams.length > 1 && (
            <details>
              <summary>
                Include additional streams · {additional.length} selected
              </summary>
              <p className="muted">
                Up to seven more streams can share these bounds and clock.
              </p>
              {streams
                .filter((s) => s.key !== stream.key)
                .map((s) => (
                  <label key={s.key} className="row">
                    <input
                      type="checkbox"
                      disabled={
                        additional.length >= 7 && !additional.includes(s.key)
                      }
                      checked={additional.includes(s.key)}
                      onChange={(e) =>
                        include(
                          e.target.checked
                            ? [...additional, s.key]
                            : additional.filter((k) => k !== s.key),
                        )
                      }
                    />
                    {[
                      s.symbol ?? s.instrument_id ?? s.stream_id,
                      formatExchange(s.exchange),
                      formatMarketLabel(s.market_category, s.instrument_type),
                      formatDataType(s.kind),
                      s.stream_id.slice(0, 8),
                    ].join(" · ")}
                  </label>
                ))}
            </details>
          )}
          <label>
            Research project
            <select value={project} onChange={(e) => choose(e.target.value)}>
              <option value="">Select a project</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <details open={!projects.length}>
            <summary>Create a new project</summary>
            <NewProject created={choose} />
          </details>
          {templates.error && <p role="alert">{templates.error.message}</p>}
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              preview.mutate();
            }}
          >
            <EnvironmentSelect
              inherit
              value={environment}
              onChange={setEnvironment}
            />
            <NotebookFields editor={editor} choose={setEditor} draft={draft} />
            {preview.error && <p role="alert">{preview.error.message}</p>}
            <button
              disabled={!template || !name || preview.isPending}
              className="primary"
            >
              Review selection
            </button>
          </form>
        </fieldset>
      )}
    </>
  );
}
export function Handoff({
  label = "Use in Research",
  ...props
}: Props & { label?: string }) {
  return (
    <Dialog.Root
      defaultOpen={new URLSearchParams(location.search).has("notebook")}
    >
      <Dialog.Trigger className="primary">
        <FlaskConical />
        {label}
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="inspector stack">
          <div className="between">
            <Dialog.Title>Use in Research</Dialog.Title>
            <Dialog.Close aria-label="Close review">
              <X />
            </Dialog.Close>
          </div>
          <Dialog.Description className="muted">
            Create a Python notebook for this exact stream.
          </Dialog.Description>
          <Wizard {...props} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
