import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post, type Project } from "../api";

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
  const remove = useMutation({
    mutationFn: () =>
      post<string>("/projects/" + project.id + "/import/delete", {
        confirm,
        environment: also && !!environment,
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
