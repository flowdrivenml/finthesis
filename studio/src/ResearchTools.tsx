import { useState } from "react";
import { useQueryClient, useQuery, useMutation } from "@tanstack/react-query";
import { api, post, request, type Project } from "./api";
import type { components } from "./schema";
import { TemplateParameters } from "./NotebookFields";
import { parameters, type Template } from "./notebooks";

function ImportTemplate({ project }: { project: Project }) {
  const client = useQueryClient();
  const [scope, setScope] = useState("project");
  const [name, setName] = useState("");
  const [files, setFiles] = useState("");
  const notebooks = project.notebooks.filter((n) => n.endsWith(".ipynb"));
  const bundle = scope === "bundle";
  const save = useMutation({
    mutationFn: () =>
      post<{ name: string }>("/projects/" + project.id + "/templates", {
        scope,
        name,
        files: files.trim().split(/\s+/),
      }),
    onSuccess: async () => {
      setName("");
      await client.invalidateQueries({ queryKey: ["templates"] });
    },
  });
  return (
    <form
      className="panel pad stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h3>Save a template from {project.name}</h3>
      <label>
        Template scope
        <select
          value={scope}
          onChange={(e) => {
            setScope(e.target.value);
            setFiles("");
            save.reset();
          }}
        >
          <option value="project">Notebook · this project</option>
          <option value="workspace">Notebook · all projects</option>
          <option value="bundle">Project · selected files</option>
        </select>
      </label>
      {bundle ? (
        <label>
          Project files, one per line
          <textarea
            required
            value={files}
            onChange={(e) => setFiles(e.target.value)}
            placeholder={"README.md\nnotebooks/exploration.ipynb"}
          />
          <small>
            Include notebooks, templates, Python helpers, example configuration
            or README.md. Check for private values before sharing.
          </small>
        </label>
      ) : (
        <label>
          Source notebook
          <select
            required
            value={files}
            onChange={(e) => setFiles(e.target.value)}
          >
            <option value="">
              {notebooks.length
                ? "Select an IPYNB file"
                : "No Jupyter notebooks in this project"}
            </option>
            {notebooks.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
      )}
      <label>
        Template name
        <input
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <button disabled={save.isPending}>Save template</button>
      {save.error && <p role="alert">{save.error.message}</p>}
      {save.data && <p role="status">Saved {save.data.name}</p>}
    </form>
  );
}

function Generate({
  item,
  choose,
}: {
  item: Template;
  choose: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [params, change] = useState<Record<string, string>>({});
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (confirm?: string) =>
      post<components["schemas"]["ProjectPreview"]>("/research/bundles", {
        name,
        parameters: parameters(item, params),
        reference: item.reference,
        confirm,
      }),
    onSuccess: async (data) => {
      if (data.project_id) {
        await client.invalidateQueries({ queryKey: ["projects"] });
        choose(data.project_id);
      }
    },
  });
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(save.data?.digest);
      }}
    >
      <fieldset disabled={save.isPending} className="stack">
        <label>
          New project name
          <input
            required
            value={name}
            onChange={(e) => {
              save.reset();
              setName(e.target.value);
            }}
          />
        </label>
        <TemplateParameters
          template={item}
          params={params}
          change={(v) => {
            save.reset();
            change(v);
          }}
        />
        {save.data && (
          <div className="stack">
            <code>{save.data.fingerprint}</code>
            <ul>
              {save.data.files.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          </div>
        )}
        {save.error && <p role="alert">{save.error.message}</p>}
        <button>
          {save.data ? "Create reviewed project" : "Preview project"}
        </button>
      </fieldset>
    </form>
  );
}

function Bundles({ choose }: { choose: (id: string) => void }) {
  const [reference, select] = useState("");
  const items = useQuery({
    queryKey: ["templates", "bundles"],
    queryFn: ({ signal }) => api<Template[]>("/research/bundles", signal),
  });
  const selected = items.data?.find((i) => i.reference === reference);
  return (
    <section className="panel pad stack">
      <h3>Start from a project template</h3>
      {items.error && <p role="alert">{items.error.message}</p>}
      <label>
        Project template
        <select value={reference} onChange={(e) => select(e.target.value)}>
          <option value="">
            {items.data?.length
              ? "Choose a template"
              : "No saved project templates"}
          </option>
          {items.data?.map((i) => (
            <option key={i.reference}>{i.reference}</option>
          ))}
        </select>
      </label>
      {selected && <Generate key={reference} item={selected} choose={choose} />}
    </section>
  );
}

function Replay({ navigate }: { navigate: (path: string) => void }) {
  const [target, setTarget] = useState("spectra");
  const [file, setFile] = useState<File>();
  const run = useMutation({
    mutationFn: () =>
      request<{ id: string }>("/research/replay?target=" + target, {
        method: "POST",
        headers: {
          "X-FinThesis": "studio",
          "Content-Type": "application/octet-stream",
        },
        body: file,
      }),
    onSuccess: ({ id }) => navigate("/runs?operation=" + id),
  });
  return (
    <form
      className="panel pad stack"
      onSubmit={(e) => {
        e.preventDefault();
        run.mutate();
      }}
    >
      <h3>Offline replay</h3>
      <label>
        Managed Engine
        <select value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="spectra">Spectra</option>
          <option value="paper">Paper</option>
        </select>
      </label>
      <label>
        Version 1 workload
        <input
          required
          type="file"
          accept=".json"
          onChange={(e) => setFile(e.target.files?.[0])}
        />
      </label>
      <p className="muted">
        Run a local JSON workload with integer units. Inspect the receipt in
        Runs.
      </p>
      {run.error && <p role="alert">{run.error.message}</p>}
      <button disabled={!file || run.isPending}>Run local replay</button>
    </form>
  );
}

export function ResearchTools({
  project,
  choose,
  navigate,
}: {
  project?: Project;
  choose: (id: string) => void;
  navigate: (path: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="panel pad"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>Templates and local replay</summary>
      {open && (
        <div className="grid gap-3 pt-3 lg:grid-cols-3 items-start">
          {project && <ImportTemplate key={project.id} project={project} />}
          <Bundles choose={choose} />
          <Replay navigate={navigate} />
        </div>
      )}
    </details>
  );
}
