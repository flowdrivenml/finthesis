import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { Schema } from "./types";

const actions: Record<string, string> = {
  create: "New file",
  add: "Added at the end of your file",
  update: "Replaces the part added before",
};

/** A short guide for coding agents: shown first, added only after a yes. */
export function Guide({ project }: { project: string }) {
  const [shown, setShown] = useState(false);
  const client = useQueryClient();
  const address = "/projects/" + project + "/guide";
  const guide = useQuery({
    queryKey: ["programs", project, "guide"],
    queryFn: ({ signal }) => api<Schema["Guide"]>(address, signal),
    enabled: shown,
  });
  const change = useMutation({
    mutationFn: (adding: boolean) =>
      adding
        ? post(address, { digest: guide.data!.digest })
        : post(address + "/remove", {}),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["programs", project, "guide"] }),
  });
  if (!shown)
    return (
      <div className="row">
        <button onClick={() => setShown(true)}>Guide for coding agents</button>
      </div>
    );
  const data = guide.data;
  return (
    <section className="panel pad stack" aria-label="Guide for coding agents">
      <div className="between">
        <h2>Guide for coding agents</h2>
        <button onClick={() => setShown(false)}>Close</button>
      </div>
      <p>
        A short note in this project for Claude Code, Codex and others: its data
        and columns, how to run and compare, and that data is never changed. It
        holds no keys, no paths of this computer and no data rows.
      </p>
      <p className="muted">
        A coding agent sends what it reads to its company.
        {!!data?.shared_rules.length &&
          ` The source of ${data.shared_rules.join(", ")} has rules about sharing its data.`}
      </p>
      {(guide.error || change.error) && (
        <p role="alert">{(guide.error ?? change.error)!.message}</p>
      )}
      {data?.changes.map((item) => (
        <div key={item.file}>
          <p>
            <span className="mono">{item.file}</span>
            <span className="muted"> · {actions[item.action]}</span>
          </p>
          <pre
            className="code-log"
            tabIndex={0}
            aria-label={"Text for " + item.file}
          >
            {item.text}
          </pre>
        </div>
      ))}
      {data && (
        <div className="row">
          {data.changes.length > 0 && (
            <button
              className="primary"
              disabled={change.isPending}
              onClick={() => change.mutate(true)}
            >
              {data.present.length ? "Update the guide" : "Add the guide"}
            </button>
          )}
          {data.present.length > 0 && (
            <>
              <span role="status">
                {data.changes.length ? "" : "The guide is in the project."}
              </span>
              <button
                disabled={change.isPending}
                onClick={() => change.mutate(false)}
              >
                Remove the guide
              </button>
            </>
          )}
        </div>
      )}
    </section>
  );
}
