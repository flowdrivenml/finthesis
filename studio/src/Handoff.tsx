import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { BookOpen, Check, FlaskConical, X } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { useLab, LabStatus, NewProject } from "./Projects";
import type { Selection, Stream } from "./model";
import { utc } from "./time";

type Parameter = {
  type: string;
  required: boolean;
  default: string | number | boolean | null;
  allowed: string[];
  description: string;
  minimum: number | null;
  maximum: number | null;
};
type Template = {
  reference: string;
  parameters: Record<string, Parameter>;
  dependencies: string[];
};
type Review = Pick<Selection, "start" | "end" | "time_field"> & {
  digest: string;
  project: string;
  notebook: string;
  destination: string;
  template: string;
  parameters: Record<string, unknown>;
  inputs: string[];
  dependencies: string[];
  kernel: string;
  environment: string;
  registry: string;
};
type Props = { workspace: Workspace; selection: Selection; stream: Stream };

function Wizard({ workspace, selection, stream }: Props) {
  const { project, select, projects } = workspace;
  const client = useQueryClient();
  const [reference, setReference] = useState("");
  const [name, setName] = useState("");
  const [params, change] = useState<Record<string, string>>({});
  const templates = useQuery({
    queryKey: ["templates", project],
    enabled: !!project,
    queryFn: ({ signal }) =>
      api<Template[]>("/projects/" + project + "/templates", signal),
  });
  const list = templates.data ?? [];
  const template =
    list.find((t) => t.reference === reference) ??
    list.find((t) => t.reference.includes("exploration")) ??
    list[0];
  const lab = useLab(project);
  const preview = useMutation({
    mutationFn: async () => {
      if (!template) throw new Error("Choose a valid template.");
      const parameters: Record<string, number | string | boolean> = {};
      for (const [key, value] of Object.entries(params)) {
        const kind = template.parameters[key].type;
        if (!value) continue;
        if (kind === "integer" || kind === "float") {
          const parsed = Number(value);
          if (
            !Number.isFinite(parsed) ||
            (kind === "integer" && !Number.isSafeInteger(parsed))
          )
            throw new Error("Check numeric parameter " + key);
          parameters[key] = parsed;
        } else parameters[key] = kind === "boolean" ? value === "true" : value;
      }
      const body = {
        ...selection,
        project,
        name,
        template: template.reference,
        parameters,
      };
      return {
        body,
        review: await post<Review>("/research/selections/preview", body),
      };
    },
  });
  const plan = preview.data;
  const confirm = useMutation({
    mutationFn: async (open: boolean) => {
      if (!plan) throw new Error("Review the selection first.");
      const created = await post<Review>("/research/selections/confirm", {
        ...plan.body,
        digest: plan.review.digest,
      });
      void client.invalidateQueries({ queryKey: ["projects"] });
      if (open) lab.launch.mutate(created.notebook);
      return created;
    },
  });
  const reviewed = plan?.review;
  function choose(id: string) {
    select(id);
    setReference("");
    change({});
  }
  return (
    <>
      <div className="panel pad">
        <div className="eyebrow">
          {stream.exchange} · {stream.kind}
        </div>
        <h2 className="mt-1">
          {stream.symbol ?? stream.stream_id}{" "}
          <span className="muted">
            {[stream.market_category, stream.instrument_type]
              .filter(Boolean)
              .join(" ")}
          </span>
        </h2>
        <div className="mono mt-3">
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
            Run the setup cell in JupyterLab to reopen the reviewed data.
            Opening a notebook does not execute its cells.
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
              Project: projects.find((p) => p.id === project)?.name,
              Environment: reviewed.environment,
              Registry: reviewed.registry,
              Destination: reviewed.destination,
              Kernel: reviewed.kernel,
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
            onClick={() => confirm.mutate(true)}
          >
            Create &amp; open in JupyterLab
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
              onClick={() => confirm.mutate(false)}
            >
              Create notebook
            </button>
          </div>
        </>
      ) : (
        <>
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
            <label>
              Python template
              <select
                disabled={!project}
                value={template?.reference ?? ""}
                onChange={(e) => {
                  setReference(e.target.value);
                  change({});
                }}
              >
                {list.map((t) => (
                  <option key={t.reference}>{t.reference}</option>
                ))}
              </select>
            </label>
            <label>
              Notebook name
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,95}"
                placeholder="liquidity"
              />
            </label>
            {Object.entries(template?.parameters ?? {}).map(([key, p]) => {
              const props = {
                value: params[key] ?? "",
                required: p.required && p.default === null,
                onChange: (
                  e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>,
                ) => change({ ...params, [key]: e.target.value }),
              };
              return (
                <label key={key}>
                  {key} · {p.type}
                  {p.type === "boolean" || p.allowed.length ? (
                    <select {...props}>
                      <option value="">{String(p.default ?? "Select")}</option>
                      {(p.type === "boolean"
                        ? ["true", "false"]
                        : p.allowed
                      ).map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  ) : (
                    <input
                      {...props}
                      type={
                        ["integer", "float"].includes(p.type)
                          ? "number"
                          : "text"
                      }
                      step={p.type === "integer" ? 1 : "any"}
                      min={p.minimum ?? undefined}
                      max={p.maximum ?? undefined}
                      placeholder={String(p.default ?? "")}
                    />
                  )}
                  {p.description && <small>{p.description}</small>}
                </label>
              );
            })}
            {preview.error && <p role="alert">{preview.error.message}</p>}
            <button
              disabled={!template || !name || preview.isPending}
              className="primary"
            >
              Review selection
            </button>
          </form>
        </>
      )}
    </>
  );
}
export function Handoff(props: Props) {
  return (
    <Dialog.Root>
      <Dialog.Trigger className="primary">
        <FlaskConical />
        Use in Research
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
