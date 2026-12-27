import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "./api";
import { editorTab, label, type Editor } from "./notebooks";
import type { components } from "./schema";

type Lab = components["schemas"]["Status"];

export function useLab(
  project: string,
  editor: Editor = "jupyter",
  notebook?: string,
) {
  const client = useQueryClient();
  const prefix =
    "/projects/" +
    encodeURIComponent(project) +
    (editor === "marimo" ? "/marimo/" : "/lab/");
  const key = ["lab", project, editor, notebook];
  const status = useQuery({
    queryKey: key,
    enabled: !!project,
    queryFn: ({ signal }) =>
      api<Lab>(
        prefix +
          "status" +
          (notebook ? "?notebook=" + encodeURIComponent(notebook) : ""),
        signal,
      ),
    refetchInterval: 5000,
  });
  const sessions = useSessions();
  const session = sessions.data?.find(
    (item) =>
      item.project_id === project &&
      item.editor === editor &&
      (editor === "jupyter" || item.notebook === notebook),
  );
  const launch = useMutation({
    mutationFn: async ({
      notebook,
      tab,
    }: {
      notebook?: string;
      tab: Window | null;
    }) => {
      try {
        const result = await post<Lab>(prefix + "open", { notebook });
        if (tab && !tab.closed && result.url) tab.location.replace(result.url);
        else tab?.close();
        return result;
      } catch (error) {
        tab?.close();
        throw error;
      }
    },
    onSuccess: (value, { notebook: path }) => {
      client.setQueryData(key, value);
      void client.invalidateQueries({ queryKey: ["sessions"] });
      if (path && value.state === "ready") {
        const k = "recent:" + project;
        const recent: string[] = JSON.parse(sessionStorage.getItem(k) ?? "[]");
        sessionStorage.setItem(
          k,
          JSON.stringify(
            [path, ...recent.filter((item) => item !== path)].slice(0, 8),
          ),
        );
      }
    },
  });
  const stop = useMutation({
    mutationFn: () =>
      post<Lab>(prefix + "stop", {
        confirm: true,
        notebook: editor === "marimo" ? notebook : undefined,
      }),
    onSuccess: (value) => {
      launch.reset();
      client.setQueryData(key, value);
      void client.invalidateQueries({ queryKey: ["sessions"] });
    },
  });
  return {
    editor,
    state: launch.isPending
      ? "starting"
      : stop.isPending
        ? "stopping"
        : (status.data?.state ?? "checking"),
    status: status.data,
    session,
    launch: {
      mutate: (notebook?: string, tab = editorTab()) =>
        launch.mutate({ notebook, tab }),
    },
    stop,
    error: launch.error ?? stop.error ?? status.error,
    busy: launch.isPending || stop.isPending,
  };
}
export function LabStatus({ lab }: { lab: ReturnType<typeof useLab> }) {
  const { state, status, error } = lab;
  return (
    <div className="grid gap-2">
      <div className="row">
        <strong>{label[lab.editor]}</strong>
        <span
          className="capitalize"
          style={{
            color:
              state === "ready"
                ? "var(--up-text)"
                : state === "failed"
                  ? "var(--down-text)"
                  : "var(--text-muted)",
          }}
        >
          {state}
        </span>
        {status?.instance && <code>{status.instance}</code>}
      </div>
      {error && <p role="alert">{error.message}</p>}
      {status?.message && <p className="muted">{status.message}</p>}
      {state === "ready" && status?.url && (
        <a
          style={{ color: "var(--time)" }}
          href={status.url}
          target="_blank"
          rel="noreferrer"
        >
          Return to {label[lab.editor]} ↗
        </a>
      )}
    </div>
  );
}

/** Every editor this Studio started, across projects, in one request. */
export function useSessions() {
  return useQuery({
    queryKey: ["sessions", "all"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["SessionInfo"][]>("/editor/sessions", signal),
    refetchInterval: 5000,
  });
}
