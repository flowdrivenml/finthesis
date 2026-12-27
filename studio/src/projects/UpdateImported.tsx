import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post } from "../api";
import type { components } from "../schema";
import { importNext } from "./importing.ts";
import { job } from "./job.ts";

type Updates = components["schemas"]["ImportUpdates"];

/** Look for a newer version. Your own changes are never overwritten. */
export function UpdateImported({
  project,
  source,
  navigate,
}: {
  project: string;
  source: string;
  navigate: (path: string) => void;
}) {
  const client = useQueryClient();
  const base = "/projects/" + project + "/import";
  const [step, progress] = useState("");
  const check = useMutation({
    mutationFn: () => post<Updates>(base + "/updates"),
  });
  const update = useMutation({
    mutationFn: (commit: string) => job(base + "/update", { commit }, progress),
    onSuccess: () => {
      check.reset();
      return client.invalidateQueries({ queryKey: ["import", project] });
    },
  });
  const found = check.data;
  return (
    <div className="stack">
      <div className="row">
        <button disabled={check.isPending} onClick={() => check.mutate()}>
          Check for updates
        </button>
        {check.isPending && <span role="status">Looking…</span>}
        {found && !found.available && <span role="status">Up to date.</span>}
      </div>
      {check.error && <p role="alert">{check.error.message}</p>}
      {found?.available && (
        <section className="panel pad stack" aria-label="Newer version">
          <h2>A newer version: {found.commit.slice(0, 7)}</h2>
          <ul className="pj-lines">
            {found.files.map((file) => (
              <li key={file.path}>
                <span className="mono import-wrap">{file.path}</span>
                <span className="muted">{file.status}</span>
              </li>
            ))}
          </ul>
          {found.local.length ? (
            <>
              <p role="note">
                You changed {found.local.slice(0, 5).join(", ")}
                {found.local.length > 5 && " and more"}. Your copy stays as it
                is.
              </p>
              <div className="row">
                <button
                  onClick={() => {
                    importNext(source);
                    navigate("/projects");
                  }}
                >
                  Import the new version as a copy
                </button>
              </div>
            </>
          ) : (
            <div className="row">
              <button
                className="primary"
                disabled={update.isPending}
                onClick={() => update.mutate(found.commit)}
              >
                Update
              </button>
              <span className="muted">
                You will be asked about trust again.
              </span>
            </div>
          )}
        </section>
      )}
      {update.isPending && <p role="status">{step || "Starting"}…</p>}
      {update.error && <p role="alert">{update.error.message}</p>}
      {update.isSuccess && <p role="status">Updated.</p>}
    </div>
  );
}
