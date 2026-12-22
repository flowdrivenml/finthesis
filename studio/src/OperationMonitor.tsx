import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Square } from "lucide-react";
import { api, post } from "./api";
import { OpenMonitor } from "./NativeMonitor";
import {
  type Nav,
  type Operation,
  title,
  stamp,
  ErrorNotice,
  Status,
} from "./OperationControls";
import "./Operations.css";

type Stage = { name: string; state: string; summary: string; phase: string };

function stagesOf(progress: unknown): Stage[] {
  if (!progress || typeof progress !== "object") return [];
  const stages = (progress as { stages?: unknown }).stages;
  return Array.isArray(stages)
    ? stages.filter(
        (stage): stage is Stage =>
          !!stage &&
          typeof stage === "object" &&
          typeof (stage as Stage).name === "string" &&
          typeof (stage as Stage).state === "string",
      )
    : [];
}

function countsOf(progress: unknown): { done: number; total: number } | null {
  if (!progress || typeof progress !== "object") return null;
  const data = progress as {
    acquisition?: { requests?: { finished: string }; total_requests?: string };
    requests?: { finished: string };
    total_requests?: string;
  };
  const source = data.acquisition ?? data;
  const done = Number(source.requests?.finished);
  const total = Number(source.total_requests);
  return Number.isFinite(done) && Number.isFinite(total) && total > 0
    ? { done, total }
    : null;
}

function elapsed(startedAt: string, finishedAt: string | null): string {
  const start = Date.parse(startedAt);
  if (Number.isNaN(start)) return "";
  const end = finishedAt ? Date.parse(finishedAt) : Date.now();
  const seconds = Math.max(0, Math.round((end - start) / 1000));
  const mm = String(Math.floor(seconds / 60)).padStart(2, "0");
  const ss = String(seconds % 60).padStart(2, "0");
  return seconds >= 3600
    ? `${Math.floor(seconds / 3600)}:${mm}:${ss}`
    : `${mm}:${ss}`;
}

export function InlineOperationMonitor({
  id,
  navigate,
  onDismiss,
  onFinished,
}: {
  id: string;
  onDismiss: () => void;
  onFinished?: (item: Operation) => void;
} & Nav) {
  const query = useQueryClient();
  const reported = useRef<string | null>(null);
  const path = "/operations/" + encodeURIComponent(id);
  const status = useQuery({
    queryKey: ["operation", id],
    queryFn: ({ signal }) => api<Operation>(path, signal),
    retry: false,
    refetchInterval: (q) => (q.state.data?.active ? 1200 : false),
  });
  const stop = useMutation({
    mutationFn: () => post<Operation>(path + "/cancel"),
    onSuccess: (data) => query.setQueryData(["operation", id], data),
  });
  const item = status.data;
  const [now, setNow] = useState(() => Date.now());
  const [confirming, setConfirming] = useState(false);
  useEffect(() => {
    if (!item?.active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [item?.active]);
  useEffect(() => {
    if (item && !item.active) {
      void query.invalidateQueries({ queryKey: ["runs"] });
      void query.invalidateQueries({ queryKey: ["operations"] });
      if (reported.current !== item.id) {
        reported.current = item.id;
        onFinished?.(item);
      }
    }
  }, [item, onFinished, query]);
  void now;
  if (!item) {
    return (
      <section className="panel stack pad op-inline" aria-live="polite">
        <p role="status">Preparing…</p>
      </section>
    );
  }
  const stages = stagesOf(item.progress);
  const current =
    [...stages].reverse().find((s) => s.state !== "completed") ?? stages.at(-1);
  const counts = countsOf(item.progress);
  const percent =
    counts != null
      ? Math.min(100, Math.round((counts.done / counts.total) * 100))
      : null;
  const failed = /fail|error|interrupt|blocked|invalid|incomplete/i.test(
    item.state,
  );
  const cancelled = /cancel/i.test(item.state);
  return (
    <section className="panel stack pad op-inline" aria-live="polite">
      <div className="between">
        <h3>
          {title(item.action)} · {item.reference}
        </h3>
        <Status state={item.state} />
      </div>
      {current && (
        <p className="muted">
          {title(current.name)}
          {current.phase ? " · " + current.phase.replaceAll("_", " ") : ""}
          {current.summary ? " · " + current.summary : ""}
        </p>
      )}
      {percent != null ? (
        <>
          <div
            className="op-progress"
            role="progressbar"
            aria-valuenow={percent}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div style={{ width: percent + "%" }} />
          </div>
          <div className="between">
            <span className="muted">
              {counts!.done} / {counts!.total} items
            </span>
            <span className="muted">
              {percent}% · Elapsed {elapsed(item.started_at, item.finished_at)}
            </span>
          </div>
        </>
      ) : (
        item.active && (
          <div className="op-progress indeterminate" aria-hidden="true">
            <div />
          </div>
        )
      )}
      {item.monitor_warning && (
        <p className="op-warning" role="status">
          {item.monitor_warning}
        </p>
      )}
      {item.error && (
        <p className="op-warning" role="alert">
          {item.error}
        </p>
      )}
      {item.events?.length ? (
        <details>
          <summary>Show output</summary>
          <pre className="op-output">
            {item.events
              .map(([when, phase]) => `${stamp(when).slice(11)}  ${phase}`)
              .join("\n")}
          </pre>
        </details>
      ) : null}
      {item.progress != null && (
        <details>
          <summary>Progress details</summary>
          <pre className="op-output">
            {JSON.stringify(item.progress, null, 2)}
          </pre>
        </details>
      )}
      <div className="row">
        {item.active && item.monitored && (
          <OpenMonitor key={item.id} id={item.id} />
        )}
        {item.run_id && (
          <button onClick={() => navigate("/runs/" + item.run_id)}>
            Run evidence <ChevronRight />
          </button>
        )}
        {item.active &&
          (confirming ? (
            <span className="row">
              <span>Interrupt and wait for cleanup?</span>
              <button
                className="danger"
                disabled={stop.isPending}
                onClick={() => {
                  stop.mutate();
                  setConfirming(false);
                }}
              >
                Confirm cancel
              </button>
              <button onClick={() => setConfirming(false)}>Keep running</button>
            </span>
          ) : (
            <button
              className="danger"
              disabled={stop.isPending}
              onClick={() => setConfirming(true)}
            >
              <Square />
              {stop.isPending ? "Waiting for cleanup…" : "Cancel"}
            </button>
          ))}
        {!item.active && (
          <button onClick={onDismiss}>
            {failed || cancelled ? "Dismiss" : "Dismiss"}
          </button>
        )}
      </div>
      <ErrorNotice error={status.error || stop.error} />
    </section>
  );
}
