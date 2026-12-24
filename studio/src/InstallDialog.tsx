import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { post } from "./api";
import type { Job, Review } from "./apps";

export type Wanted = { id: string; name: string; website: string };

/** Shows exactly what would run. Nothing starts until the user confirms. */
export function InstallDialog({
  wanted,
  project,
  close,
}: {
  wanted: Wanted;
  project: string;
  close: () => void;
}) {
  const client = useQueryClient();
  const [copied, setCopied] = useState(false);
  const target = { tool: wanted.id, project: project || null };
  const review = useMutation({
    mutationFn: () => post<Review>("/apps/review", target),
  });
  const start = useMutation({
    mutationFn: () => post<Job>("/apps/install", target),
    onSuccess: (job) => {
      client.setQueryData(["apps-job"], job);
      close();
    },
  });
  const { mutate } = review;
  useEffect(() => mutate(), [mutate]);
  const shown = review.data;
  const adds =
    shown?.method === "project" || shown?.method === "new_environment";
  const verb = adds ? "Add to project" : "Install";
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content className="app-dialog panel pad stack">
          <Dialog.Title asChild>
            <h2>{verb + " " + wanted.name}</h2>
          </Dialog.Title>
          <Dialog.Description className="muted">
            {shown?.where ||
              (review.isPending
                ? "Working out what would change…"
                : "Nothing has been changed.")}
          </Dialog.Description>
          {review.error && <p role="alert">{review.error.message}</p>}
          {shown?.blocked && <p role="alert">{shown.blocked}</p>}
          {shown?.command && (
            <>
              <pre className="app-command">{shown.command}</pre>
              <div className="row">
                <button
                  onClick={() =>
                    void navigator.clipboard
                      .writeText(shown.command)
                      .then(() => setCopied(true))
                  }
                >
                  {copied ? "Copied" : "Copy"}
                </button>
              </div>
            </>
          )}
          {!!shown?.changes.length && (
            <details>
              <summary>{shown.changes.length} package changes</summary>
              <ul className="app-changes">
                {shown.changes.map((change) => (
                  <li key={change}>{change}</li>
                ))}
              </ul>
            </details>
          )}
          {shown?.notes.map((note) => (
            <p className="muted" key={note}>
              {note}
            </p>
          ))}
          {start.error && <p role="alert">{start.error.message}</p>}
          <div className="row">
            {shown?.runs && (
              <button
                className="primary"
                disabled={start.isPending}
                onClick={() => start.mutate()}
              >
                {verb}
              </button>
            )}
            {wanted.website && (
              <a href={wanted.website} target="_blank" rel="noreferrer">
                Official website
              </a>
            )}
            <Dialog.Close asChild>
              <button>{shown?.runs ? "Cancel" : "Close"}</button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
