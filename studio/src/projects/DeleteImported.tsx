import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Project } from "../api";
import { size } from "../time";

export function DeleteImported({
  project,
  folder,
  environment,
  deleted,
}: {
  project: Project;
  folder: string;
  environment: string;
  deleted: () => void;
}) {
  const client = useQueryClient();
  const [confirm, type] = useState("");
  const [also, mark] = useState(true);
  // Not ticked: data is deleted only when asked for.
  const [data, markData] = useState(false);
  const only = useQuery({
    queryKey: ["only-data", project.id],
    queryFn: ({ signal }) =>
      api<{ name: string; bytes: string }[]>(
        "/projects/" + project.id + "/import/only-data",
        signal,
      ),
  });
  const datasets = only.data ?? [];
  const remove = useMutation({
    mutationFn: () =>
      post<string>("/projects/" + project.id + "/import/delete", {
        confirm,
        environment: also && !!environment,
        data: data ? datasets.map((item) => item.name) : [],
      }),
    onSuccess: async (message) => {
      // Only a kept environment needs saying; otherwise the list speaks.
      if (message !== "Project deleted.") alert(message);
      await client.invalidateQueries({ queryKey: ["projects"] });
      deleted();
    },
  });
  return (
    <details>
      <summary>Delete this imported project</summary>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          remove.mutate();
        }}
      >
        <p>
          {folder
            ? `Your folder ${folder} stays as it is. `
            : "The imported files are removed. "}
          {!!project.notebooks.length &&
            `The ${project.notebooks.length} notebooks you added to this project are removed too.`}
        </p>
        {environment && (
          <label className="row">
            <input
              type="checkbox"
              checked={also}
              onChange={(e) => mark(e.target.checked)}
            />
            Also delete its environment, if nothing else uses it
          </label>
        )}
        {!!datasets.length && (
          <div>
            <label className="row">
              <input
                type="checkbox"
                checked={data}
                onChange={(e) => markData(e.target.checked)}
              />
              Also delete the{" "}
              {datasets.length === 1
                ? "dataset"
                : datasets.length + " datasets"}{" "}
              only this project uses? (
              {size(
                String(
                  datasets.reduce((sum, item) => sum + Number(item.bytes), 0),
                ),
              )}
              )
            </label>
            <ul>
              {datasets.map((item) => (
                <li key={item.name}>
                  <code>{item.name}</code> · {size(item.bytes)}
                </li>
              ))}
            </ul>
          </div>
        )}
        <label className="row">
          Type {project.name} to confirm
          <input value={confirm} onChange={(e) => type(e.target.value)} />
        </label>
        <div className="row">
          <button disabled={confirm !== project.name || remove.isPending}>
            Delete project
          </button>
        </div>
        {remove.error && <p role="alert">{remove.error.message}</p>}
      </form>
    </details>
  );
}
