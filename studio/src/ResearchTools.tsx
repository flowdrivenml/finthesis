import { useState } from "react";
import { useQueryClient, useMutation } from "@tanstack/react-query";
import { post, request, type Project } from "./api";

export function ImportTemplate({ project }: { project: Project }) {
  const client = useQueryClient();
  const [scope, setScope] = useState("project");
  const [name, setName] = useState("");
  const [files, setFiles] = useState("");
  const notebooks = project.notebooks;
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
                ? "Select a notebook"
                : "No notebooks in this project"}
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


export function ResearchTools({
  project,
  navigate,
}: {
  project?: Project;
  navigate: (path: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="panel pad"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>Tools</summary>
      {open && (
        <div className="grid gap-3 pt-3 lg:grid-cols-2 items-start">
          {project && <ImportTemplate key={project.id} project={project} />}
        </div>
      )}
    </details>
  );
}
