import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { Schema } from "./types";

export type Place = {
  file: string;
  line?: number | null;
  column?: number | null;
};

/** The editors and coding agents on this computer, the last used one first. */
export function useOpenIn(project: string, program: string) {
  const client = useQueryClient();
  const address = "/projects/" + project + "/programs";
  const apps = useQuery({
    queryKey: ["programs", project, "apps", program],
    queryFn: ({ signal }) =>
      api<Schema["CodeApp"][]>(
        address + "/apps?program=" + encodeURIComponent(program),
        signal,
      ),
  });
  const open = useMutation({
    mutationFn: ({ app, ...place }: { app: string } & Partial<Place>) =>
      post(address + "/open", {
        program,
        app,
        file: place.file ?? "",
        line: place.line ?? null,
        column: place.column ?? 1,
      }),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: ["programs", project, "apps"] }),
  });
  const found = [...(apps.data ?? [])].sort(
    (a, b) => Number(b.favorite) - Number(a.favorite),
  );
  return {
    apps: found,
    loaded: !!apps.data,
    editor: found.find((app) => !app.agent),
    open,
  };
}

export function OpenIn({
  tools,
  disabled,
}: {
  tools: ReturnType<typeof useOpenIn>;
  disabled: boolean;
}) {
  const { apps, loaded, open } = tools;
  if (!loaded) return null;
  if (!apps.length)
    return (
      <p className="muted">
        No editor that Studio knows was found. Open the folder above in yours.
      </p>
    );
  return (
    <div className="stack">
      <div className="row" role="group" aria-label="Open in">
        <span className="muted">Open in</span>
        {apps.map((app) => (
          <button
            key={app.id}
            disabled={disabled || open.isPending}
            onClick={() => open.mutate({ app: app.id })}
          >
            {app.name}
          </button>
        ))}
      </div>
      {apps.some((app) => app.agent) && (
        <p className="muted">
          A coding agent sends what it reads to its company. Some data has rules
          about sharing.
        </p>
      )}
      {open.error && <p role="alert">{open.error.message}</p>}
    </div>
  );
}
