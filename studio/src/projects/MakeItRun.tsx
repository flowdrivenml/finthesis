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
  unavailable: "Not available",
} as const;

function Packages({ plan }: { plan: Plan }) {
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
              <td className="mono">{p.name}</td>
              <td>{p.version || p.specifier || "newest"}</td>
              <td>
                {p.source}
                {p.guess && " (a guess)"}
              </td>
              <td>
                {STATUS[p.status]}
                {p.note && <span className="muted"> · {p.note}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function MakeItRun({
  project,
  environment,
  trusted,
}: {
  project: Project;
  environment: string;
  trusted: boolean;
}) {
  const client = useQueryClient();
  const base = "/projects/" + project.id + "/import";
  const [choices, choose] = useState<Choices>({ newest: false, build: false });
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
    mutationFn: (digest: string) =>
      job(base + "/install", { ...choices, digest }, (text, id) =>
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
          <Packages plan={plan} />
          {plan.warnings.map((warning) => (
            <p key={warning} className="tpl-notice" role="note">
              {warning}
            </p>
          ))}
          <p className="muted">
            A separate environment protects packages, not your files.
          </p>
          {plan.problem && <p role="alert">{plan.problem}</p>}
          <div className="row">
            <button
              className="primary"
              disabled={!!plan.problem || install.isPending}
              onClick={() => install.mutate(plan.digest)}
            >
              Make it run
            </button>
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
          <button onClick={() => review.mutate(choices)}>Try again</button>
        </p>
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
