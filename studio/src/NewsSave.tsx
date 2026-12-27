/** Keep the filtered news as a dataset, then open a notebook on it. */
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { post, type Project } from "./api";
import type { components } from "./schema";

type Saved = components["schemas"]["NewsSaved"];

export default function NewsSave({
  filters,
  project,
  projects,
  navigate,
}: {
  filters: Record<string, string>;
  project: string;
  projects: Project[];
  navigate: (path: string) => void;
}) {
  const [name, setName] = useState("");
  const [into, setInto] = useState(project);
  const [editor, setEditor] = useState("marimo");
  const [notebook, setNotebook] = useState("after_listings");
  const save = useMutation({
    mutationFn: () => post<Saved>("/news/datasets", { name, ...filters }),
  });
  const study = useMutation({
    mutationFn: () =>
      post<{ notebook: string }>("/news/datasets/notebook", {
        dataset: save.data?.name,
        project: into,
        editor,
        name: notebook,
      }),
  });
  const saved = save.data;
  return (
    <details className="news-save">
      <summary>Save as dataset</summary>
      <p>Saves every item that matches the filters above.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          study.reset();
          save.mutate();
        }}
      >
        <input
          aria-label="Dataset name"
          placeholder="listings"
          pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]*"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <button disabled={save.isPending}>Save</button>
      </form>
      {save.error && <p role="alert">{save.error.message}</p>}
      {saved && (
        <div role="status">
          <p>
            Saved {saved.rows} items from {saved.start.slice(0, 10)} to{" "}
            {saved.end.slice(0, 10)}. {saved.backfilled_rows} were published
            while Studio was not checking. {saved.gaps} recorded gaps.
          </p>
          <pre>{saved.load}</pre>
          {projects.length ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                study.mutate();
              }}
            >
              <p>
                Start the notebook “What happens after a listing?” in a project.
              </p>
              <select
                aria-label="Notebook project"
                value={into}
                onChange={(e) => setInto(e.target.value)}
                required
              >
                <option value="">Choose a project</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Notebook environment"
                value={editor}
                onChange={(e) => setEditor(e.target.value)}
              >
                <option value="marimo">marimo</option>
                <option value="jupyterlab">JupyterLab</option>
              </select>
              <input
                aria-label="Notebook name"
                value={notebook}
                onChange={(e) => setNotebook(e.target.value)}
                required
              />
              <button disabled={study.isPending}>Create notebook</button>
            </form>
          ) : (
            <button onClick={() => navigate("/projects?new=1")}>
              Create a project for a notebook
            </button>
          )}
          {study.error && <p role="alert">{study.error.message}</p>}
          {study.data && (
            <p>
              Created {study.data.notebook}. Open it from{" "}
              <button onClick={() => navigate("/notebooks")}>Notebooks</button>.
            </p>
          )}
        </div>
      )}
    </details>
  );
}
