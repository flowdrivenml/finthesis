import { useState } from "react";
import { useMonitorPreferences } from "./NativeMonitor";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, Check } from "lucide-react";
import { post, type Workspace } from "./api";
export type Nav = Pick<Workspace, "navigate">;
export type Request = {
  family: string;
  reference: string;
  action: string;
  version?: string;
  stop_after_prepare?: boolean;
  verify_local?: boolean;
  refresh?: boolean;
  dry_run?: boolean;
  allow_partial?: boolean;
  limit?: number;
  rate?: number;
};
type Review = {
  action: string;
  effect: string;
  monitorable: boolean;
  review: string;
  environment: string;
  registry: string;
  reference: string;
  version: string;
};
export type Operation = {
  id: string;
  action: string;
  reference: string;
  run_id: string | null;
  state: string;
  active: boolean;
  monitored: boolean;
  monitor_warning?: string;
  started_at: string;
  finished_at: string | null;
  environment: string;
  error?: string;
  result?: unknown;
  progress?: unknown;
  events?: string[][];
  registrations?: Record<
    string,
    {
      registration: string;
      registration_phase: string;
      transaction?: string;
      receipt_persisted?: boolean;
      registration_timings_ms: Record<string, string>;
    }
  >;
};
export type Run = {
  operation: string;
  action: string;
  recipe: string;
  status: string;
  liveness: string;
  elapsed: string;
  outcome: string;
};
type Fields = [string, string][];
export const title = (text: string) =>
  text.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
export const stamp = (value: string) => value.replace("T", " ").slice(0, 19);
export function ErrorNotice({ error }: { error: Error | null }) {
  return (
    error && (
      <p className="op-warning" role="alert">
        {error.message}
      </p>
    )
  );
}
export function Status({ state }: { state: string }) {
  const tone = /fail|error|interrupt|blocked|invalid|cancel|incomplete/i.test(
    state,
  )
    ? "red"
    : /^(successful|success|completed?|valid|verified|planned|registered)$/i.test(
          state,
        )
      ? "green"
      : "orange";
  return (
    <span className="op-state" style={{ color: "var(--" + tone + ")" }}>
      {title(state)}
    </span>
  );
}

export function Submit({ request, navigate }: { request: Request } & Nav) {
  const query = useQueryClient();
  const review = useMutation({
    mutationFn: () => post<Review>("/workflows/review", request),
  });
  const item = review.data;
  const settings = useMonitorPreferences(!!item?.monitorable);
  const [override, setOverride] = useState<boolean>();
  const monitor = override ?? settings.value.monitor;
  const confirm = useMutation({
    mutationFn: (review: string) =>
      post<Operation>("/workflows/confirm", {
        review,
        ...(item?.monitorable && monitor ? { ...settings.value, monitor } : {}),
      }),
    onSuccess: async (op) => {
      query.setQueryData(["operation", op.id], op);
      await query.invalidateQueries({ queryKey: ["operations"] });
      navigate("/runs?operation=" + op.id);
    },
  });
  const flags = [
    request.stop_after_prepare && "Stop after normalization preparation",
    request.verify_local && "Verify local archives",
    request.refresh && "Refresh provider metadata",
    request.dry_run && "Preview without writing",
    request.allow_partial && "Allow partial registration",
    request.limit && "Limit " + request.limit,
    request.rate && request.rate + " requests/s",
    request.action === "execute" && "Execute retained preparation",
  ].filter(Boolean);
  return (
    <div className="stack">
      {!item ? (
        <div className="row">
          <button
            className="primary"
            disabled={review.isPending}
            onClick={() => review.mutate()}
          >
            <ShieldCheck /> Review {request.action}
          </button>
          <span className="muted">Check the target before submitting.</span>
        </div>
      ) : (
        <div className="op-review stack" aria-live="polite">
          <div className="between">
            <h3>
              {title(item.action)} · {item.reference}
            </h3>
            <span className="op-env">{title(item.environment)}</span>
          </div>
          <div>
            {request.dry_run || item.effect === "read"
              ? "Inspects the selected inputs."
              : item.effect === "network" ||
                  item.action === "pipeline run" ||
                  item.action === "pipeline resume"
                ? "May contact providers, download archives and write files and registry records. Check free disk space before starting."
                : "Writes local files or registry records. Existing ownership and verification checks apply."}{" "}
            {item.effect === "engine" &&
              "Engine processing may use significant CPU and disk."}
          </div>
          {flags.length > 0 && <strong>{flags.join(" · ")}</strong>}
          <div className="mono muted">
            Registry · {item.registry}
            <br />
            SHA-256 · {item.version}
          </div>
          {item.monitorable && (
            <>
              <div className="row">
                <label className="row">
                  <input
                    type="checkbox"
                    checked={monitor}
                    disabled={settings.pending || confirm.isPending}
                    onChange={(event) => setOverride(event.target.checked)}
                  />
                  Open native execution monitor
                </label>
                {monitor && (
                  <span className="muted">
                    {settings.terminal}
                    {settings.value.hold && " · Stays open after completion"}
                  </span>
                )}
              </div>
              {settings.error && (
                <p role="status">
                  Monitor preferences unavailable. Using defaults for this run.
                </p>
              )}
            </>
          )}
          <div className="row">
            <button
              disabled={confirm.isPending || settings.pending}
              className="primary"
              onClick={() => confirm.mutate(item.review)}
            >
              <Check />
              Confirm {request.action}
            </button>
            <button
              disabled={confirm.isPending}
              onClick={() => {
                setOverride(undefined);
                review.reset();
                confirm.reset();
              }}
            >
              Back
            </button>
          </div>
        </div>
      )}
      <ErrorNotice error={review.error || confirm.error} />
    </div>
  );
}

export function Facts({ heading, items }: { heading: string; items: Fields }) {
  if (!items.length) return null;
  return (
    <section className="op-facts">
      <h3>{heading}</h3>
      <dl>
        {items.map(([name, value], i) => (
          <div key={i}>
            <dt className="muted">{name}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
