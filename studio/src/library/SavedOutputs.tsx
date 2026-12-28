/** A notebook that saved what it showed of private data: say so before it travels. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import "../GetData.css";
import type { components } from "../schema";

type Schema = components["schemas"];

export function SavedOutputs({
  project,
  file,
}: {
  project: string;
  file: string;
}) {
  const client = useQueryClient();
  const saved = useQuery({
    queryKey: ["saved-outputs", project, file],
    queryFn: ({ signal }) =>
      api<Schema["SavedOutputs"]>(
        "/get-data/outputs?" + new URLSearchParams({ project, file }),
        signal,
      ),
  });
  const copy = useMutation({
    mutationFn: () =>
      post<Schema["OpenbbStarted"]>("/get-data/outputs/remove", {
        project,
        file,
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
  if (!saved.data?.inside && !saved.data?.beside) return null;
  return (
    <div role="note" className="gd-note">
      <p>
        This notebook has saved outputs with {saved.data.source} data. Do not
        share or publish them.
      </p>
      {saved.data.inside ? (
        <>
          <button disabled={copy.isPending} onClick={() => copy.mutate()}>
            Make a copy without outputs
          </button>
          {copy.data && <p>Share {copy.data.notebook}, not this file.</p>}
          {copy.error && <p role="alert">{copy.error.message}</p>}
        </>
      ) : (
        <p>
          To share it without them, send only the .py file, not the
          notebooks/__marimo__ folder.
        </p>
      )}
    </div>
  );
}
