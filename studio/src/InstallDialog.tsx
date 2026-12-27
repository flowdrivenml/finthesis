import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { api, post } from "./api";
import type { Job, Review } from "./apps";
import type { components } from "./schema";

export type Wanted = {
  id: string;
  name: string;
  website: string;
  /** A package that can go into an environment. */
  package?: string;
  /** Whether it can also be installed outside any environment. */
  computer?: boolean;
  /** Opened from "Add to an environment". */
  choose?: boolean;
};

type Environment = components["schemas"]["EnvironmentSummary"];

/** Shows exactly what would run. Nothing starts until the user confirms. */
export function InstallDialog({
  wanted,
  project,
  projectName,
  close,
}: {
  wanted: Wanted;
  project: string;
  projectName: string;
  close: () => void;
}) {
  const client = useQueryClient();
  const [copied, setCopied] = useState(false);
  const environments = useQuery({
    queryKey: ["environments"],
    queryFn: ({ signal }) => api<Environment[]>("/environments", signal),
    enabled: !!wanted.package,
  });
  // Standard research is protected, so it is never a choice.
  const managed = (environments.data ?? []).filter(
    (item) => item.id !== "standard" && item.available,
  );
  const choices = wanted.package
    ? [
        ...(wanted.computer
          ? [{ value: "", name: "This computer, on its own" }]
          : []),
        ...(project
          ? [{ value: "project", name: projectName + "’s environment" }]
          : []),
        ...managed.map((item) => ({
          value: item.id,
          name: "Environment: " + item.name,
        })),
      ]
    : [];
  const [picked, pick] = useState<string>();
  // Asked from the menu, the project's environment is the first thought.
  const first =
    wanted.choose && project
      ? "project"
      : wanted.computer
        ? ""
        : project
          ? "project"
          : managed[0]?.id;
  const environment = wanted.package ? (picked ?? first) : "";
  const target = {
    tool: wanted.id,
    project: project || null,
    environment: environment ?? "",
  };
  const review = useMutation({
    mutationFn: (body: typeof target) => post<Review>("/apps/review", body),
  });
  const start = useMutation({
    mutationFn: () => post<Job>("/apps/install", target),
    onSuccess: (job) => {
      client.setQueryData(["apps-job"], job);
      close();
    },
  });
  const { mutate } = review;
  useEffect(() => {
    if (environment === undefined) return;
    setCopied(false);
    mutate({ tool: wanted.id, project: project || null, environment });
  }, [mutate, wanted.id, project, environment]);
  // An answer for another choice is never shown as this one's.
  const current = review.variables?.environment === environment;
  const nowhere =
    !!wanted.package && environments.isSuccess && environment === undefined;
  const shown = current ? review.data : undefined;
  const adds =
    shown?.method === "project" || shown?.method === "new_environment";
  const verb = adds ? "Add" : "Install";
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
          {choices.length > 1 && (
            <label>
              Add to
              <select
                value={environment}
                onChange={(e) => pick(e.target.value)}
              >
                {choices.map((choice) => (
                  <option key={choice.value} value={choice.value}>
                    {choice.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {nowhere && (
            <p role="status">
              There is no environment to add to yet. Open a project, or create
              one under Environments.
            </p>
          )}
          {current && review.error && (
            <p role="alert">{review.error.message}</p>
          )}
          {shown?.blocked && <p role="alert">{shown.blocked}</p>}
          {shown?.help && (
            <a href={shown.help} target="_blank" rel="noreferrer">
              How to fix this
            </a>
          )}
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
