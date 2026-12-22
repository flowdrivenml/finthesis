import { useRef, useState } from "react";
import { useMonitorPreferences } from "./NativeMonitor";
import { useQueryClient } from "@tanstack/react-query";
import { post, type Workspace } from "./api";
import { InlineOperationMonitor } from "./OperationMonitor";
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
  /** Total events recorded; `events` is the newest window of them. */
  event_total?: number;
  /** Recipe identity of a workflow operation, as recorded by the backend. */
  family?: string;
  version?: string;
  monitorable?: boolean;
  interval?: string[] | null;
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
  if (!error) return null;
  const detail = (error as Error & { detail?: string }).detail;
  return (
    <div className="op-warning" role="alert">
      <p>{error.message}</p>
      {detail && detail !== error.message && (
        <details>
          <summary>Technical details</summary>
          <pre>{detail}</pre>
        </details>
      )}
    </div>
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

export function Submit({
  request,
  navigate,
  inline = false,
  label,
}: { request: Request; inline?: boolean; label?: string } & Nav) {
  const query = useQueryClient();
  const settings = useMonitorPreferences();
  const [operationId, setOperationId] = useState<string | null>(() =>
    sessionStorage.getItem(
      "finthesis:operation:" +
        request.family +
        ":" +
        request.reference +
        ":" +
        request.action,
    ),
  );
  const [phase, setPhase] = useState<"idle" | "reviewing" | "confirming">(
    "idle",
  );
  const [error, setError] = useState<Error | null>(null);
  const running = useRef(false);
  async function run() {
    if (running.current) return;
    running.current = true;
    setError(null);
    try {
      setPhase("reviewing");
      const review = await post<Review>("/workflows/review", request);
      setPhase("confirming");
      const op = await post<Operation>("/workflows/confirm", {
        review: review.review,
        ...(review.monitorable && settings.value.monitor
          ? { ...settings.value, monitor: true }
          : review.monitorable
            ? { browser: true }
            : {}),
      });
      query.setQueryData(["operation", op.id], op);
      await query.invalidateQueries({ queryKey: ["operations"] });
      sessionStorage.setItem(
        "finthesis:operation:" +
          request.family +
          ":" +
          request.reference +
          ":" +
          request.action,
        op.id,
      );
      setOperationId(op.id);
    } catch (err) {
      setError(err instanceof Error ? err : new Error(String(err)));
    } finally {
      running.current = false;
      setPhase("idle");
    }
  }
  return (
    <div className={inline ? "submit-inline" : "stack"}>
      <div className="row">
        <button
          className="primary"
          disabled={phase !== "idle" || !!operationId}
          onClick={() => void run()}
        >
          {phase === "reviewing"
            ? "Validating…"
            : phase === "confirming"
              ? "Starting…"
              : (label ?? title(request.action))}
        </button>
      </div>
      {error && (
        <p className="op-warning" role="alert">
          {phase === "reviewing" ? "Validation failed: " : ""}
          {error.message}
        </p>
      )}
      {operationId && (
        <InlineOperationMonitor
          id={operationId}
          navigate={navigate}
          onDismiss={() => {
            sessionStorage.removeItem(
              "finthesis:operation:" +
                request.family +
                ":" +
                request.reference +
                ":" +
                request.action,
            );
            setOperationId(null);
          }}
        />
      )}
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
