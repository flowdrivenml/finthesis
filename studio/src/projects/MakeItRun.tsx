/** Review the packages, install them for this project alone, then ask about trust. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post, type Project } from "../api";
import type { components } from "../schema";
import { job } from "./job.ts";

type Schema = components["schemas"];
type Plan = Schema["ImportReview"];
type Choices = Schema["ImportChoices"];

const STATUS = {
  install: "Install",
  managed: "Included",
  conflict: "Conflict",
  failed: "Cannot install",
  unavailable: "Not available",
} as const;

function Packages({
  plan,
  disabled,
  tick,
}: {
  plan: Plan;
  disabled: boolean;
  tick: (name: string, on: boolean) => void;
}) {
  if (!plan.packages.length)
    return (
      <p className="muted">
        No packages were found. The environment gets FinThesis&apos;s notebook
        tools only.
      </p>
    );
  return (
    <div className="tpl-table import-packages" tabIndex={0}>
      <table>
        <thead>
          <tr>
            <th scope="col">Package</th>
            <th scope="col">Version</th>
            <th scope="col">Where it came from</th>
            <th scope="col">What happens</th>
          </tr>
        </thead>
        <tbody>
          {plan.packages.map((p) => (
            <tr key={p.name}>
              <td>
                <label className="import-tick">
                  <input
                    type="checkbox"
                    checked={p.selected}
                    disabled={disabled || !p.tickable}
                    onChange={(e) => tick(p.name, e.target.checked)}
                  />
                  <span className="mono">{p.name}</span>
                </label>
              </td>
              <td>{p.version || p.specifier || "newest"}</td>
              <td>
                {p.source}
                {p.guess && p.status !== "managed" && " (a guess)"}
              </td>
              <td>
                {p.selected ? STATUS[p.status] : "Left out"}
                {p.note && <span className="muted"> · {p.note}</span>}
                {!p.listed && (
                  <span className="import-unchecked">
                    {" "}
                    · Not checked: it may be a different project.{" "}
                    <a href={p.link} target="_blank" rel="noreferrer">
                      Package page
                    </a>
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MayNotWork({
  title,
  entries,
}: {
  title: string;
  entries: [string, string[]][];
}) {
  return (
    <div className="tpl-notice" role="note">
      <p>{title}</p>
      <ul>
        {entries.map(([name, files]) => (
          <li key={name}>
            <span className="mono">{name}</span>
            {files.length
              ? ": used in " + files.join(", ")
              : ": no file here imports it"}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function MakeItRun({
  project,
  environment,
  trusted,
  notebooks,
  leftOut,
}: {
  project: Project;
  environment: string;
  trusted: boolean;
  notebooks: string[];
  leftOut: Record<string, string[]>;
}) {
  const client = useQueryClient();
  const base = "/projects/" + project.id + "/import";
  const [choices, choose] = useState<Choices>({
    newest: false,
    build: false,
    notebook: "",
    ticked: {},
  });
  const [step, progress] = useState({ text: "", id: "" });
  const [open, show] = useState(false);
  const review = useMutation({
    mutationFn: (next: Choices) => {
      choose(next);
      show(true);
      return post<Plan>(base + "/review", next);
    },
  });
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["import", project.id] }),
      client.invalidateQueries({ queryKey: ["projects"] }),
      client.invalidateQueries({ queryKey: ["environments"] }),
    ]);
  const install = useMutation({
    mutationFn: ({ digest, ...rest }: Choices & { digest: string }) =>
      job(base + "/install", { ...choices, ...rest, digest }, (text, id) =>
        progress({ text, id }),
      ),
    onSuccess: async () => {
      show(false);
      await refresh();
    },
  });
  const trust = useMutation({
    mutationFn: () => post(base + "/trust"),
    onSuccess: refresh,
  });
  const plan = review.data;
  const off = (names: string[]) => ({
    ...choices.ticked,
    ...Object.fromEntries(names.map((name) => [name, false])),
  });
  // What "Install the rest" would leave out, and where it is used.
  const stopped = (plan?.packages ?? []).filter(
    (p) => p.selected && (p.status === "failed" || p.status === "conflict"),
  );
  // A download or build can still fail while installing.
  const broke = /Failed to [a-z ]*(?:build|download|prepare)[^`]*`([\w.-]+)/i
    .exec(install.error?.message ?? "")?.[1]
    ?.toLowerCase();
  const culprit = plan?.packages.find((p) => p.name.toLowerCase() === broke);
  return (
    <section className="panel pad stack" aria-label="Run this project">
      {!environment && !open && (
        <div className="between">
          <p>
            You can read everything now. To run it, the project needs its own
            environment.
          </p>
          <button className="primary" onClick={() => review.mutate(choices)}>
            Review packages
          </button>
        </div>
      )}
      {environment && !open && (
        <div className="between">
          <p>This project has its own environment.</p>
          <button onClick={() => review.mutate(choices)}>
            Review packages again
          </button>
        </div>
      )}
      {open && review.isPending && <p role="status">Working out versions…</p>}
      {open && review.error && <p role="alert">{review.error.message}</p>}
      {open && plan && !review.isPending && (
        <>
          <h2>Before installing</h2>
          <p>
            Python {plan.python}. {plan.total ?? 0} packages besides
            FinThesis&apos;s notebook tools. Download size is not known until
            installing.
          </p>
          {notebooks.length > 1 && (
            <label>
              Install for{" "}
              <select
                value={choices.notebook}
                disabled={install.isPending}
                onChange={(e) =>
                  review.mutate({
                    ...choices,
                    notebook: e.target.value,
                    ticked: {},
                  })
                }
              >
                <option value="">The whole project</option>
                {notebooks.map((path) => (
                  <option key={path} value={path}>
                    Only what {path} needs
                  </option>
                ))}
              </select>
            </label>
          )}
          <Packages
            plan={plan}
            disabled={install.isPending}
            tick={(name, on) =>
              review.mutate({
                ...choices,
                ticked: { ...choices.ticked, [name]: on },
              })
            }
          />
          {plan.warnings.map((warning) => (
            <p key={warning} className="tpl-notice" role="note">
              {warning}
            </p>
          ))}
          <p className="muted">
            A separate environment protects packages, not your files.
          </p>
          {plan.problem && <p role="alert">{plan.problem}</p>}
          {!!stopped.length && (
            <MayNotWork
              title="If you install the rest, this may not work:"
              entries={stopped.map((p) => [p.name, p.used ?? []])}
            />
          )}
          <div className="row">
            <button
              className="primary"
              disabled={!!plan.problem || install.isPending}
              onClick={() =>
                install.mutate({ ...choices, digest: plan.digest })
              }
            >
              Make it run
            </button>
            {!!stopped.length && (
              <button
                disabled={install.isPending}
                onClick={() => {
                  const ticked = off(stopped.map((p) => p.name));
                  choose({ ...choices, ticked });
                  install.mutate({ ...choices, ticked, digest: plan.digest });
                }}
              >
                Install the rest
              </button>
            )}
            {plan.problem && plan.newer_would_work && !choices.newest && (
              <button
                onClick={() => review.mutate({ ...choices, newest: true })}
              >
                Show newer versions
              </button>
            )}
            {!!plan.build?.length && !choices.build && (
              <button
                onClick={() => review.mutate({ ...choices, build: true })}
              >
                Allow building, which runs package code
              </button>
            )}
            <button disabled={install.isPending} onClick={() => show(false)}>
              Close
            </button>
          </div>
        </>
      )}
      {install.isPending && (
        <div className="row">
          <span role="status">{step.text || "Starting"}…</span>
          <button onClick={() => void post(`/imports/${step.id}/cancel`)}>
            Cancel
          </button>
        </div>
      )}
      {install.error && (
        <p role="alert">
          {install.error.message}{" "}
          <button onClick={() => review.mutate(choices)}>Try again</button>{" "}
          {culprit && (
            <button
              onClick={() =>
                review.mutate({ ...choices, ticked: off([culprit.name]) })
              }
            >
              Leave out {culprit.name}
            </button>
          )}
        </p>
      )}
      {environment && !open && !!Object.keys(leftOut).length && (
        <MayNotWork
          title="Not installed, so this may not work:"
          entries={Object.entries(leftOut)}
        />
      )}
      {environment && !trusted && !install.isPending && (
        <div className="stack" role="group" aria-label="Trust this project">
          <p>
            <strong>Do you trust this project?</strong> Its code can read files
            on your computer. It is not checked by FinThesis.
          </p>
          <div className="row">
            <button onClick={() => trust.mutate()} disabled={trust.isPending}>
              I trust it
            </button>
          </div>
          {trust.error && <p role="alert">{trust.error.message}</p>}
        </div>
      )}
    </section>
  );
}
