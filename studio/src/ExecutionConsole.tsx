import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Copy, Square, Trash2 } from "lucide-react";
import { api, post } from "./api";
import { AcquisitionMonitor, acquisitionOf } from "./AcquisitionMonitor";
import { EngineTui } from "./EngineTui";
import { parseFrame, type EngineFrame } from "./engineFrame";
import {
  type Operation,
  type Request,
  title,
  stamp,
} from "./OperationControls";
import "./Operations.css";

type Session = {
  id: string;
  action: string;
  reference: string;
  state: string;
  active: boolean;
  started_at: string;
  finished_at: string | null;
  error?: string;
  result?: unknown;
  progress?: unknown;
  family?: string;
  version?: string;
  monitored: boolean;
  interval?: string[] | null;
  events: LogEvent[];
  /** Sequence of the newest event received, and of the newest one cleared. */
  lastSeq: number;
  clearedThrough: number;
  /** When the reported progress last changed, as observed here. */
  changedAt: number;
};

type LogEvent = { seq: number; when: string; phase: string };

type Stage = {
  name: string;
  state: string;
  phase: string;
  summary: string;
  started_at?: string | null;
  finished_at?: string | null;
};

const ENGINE_STAGES = ["normalize", "merge", "convert"];

/** A pipeline renders Engine frames only while one of its Engine stages runs. */
function engineRunning(progress: unknown): boolean {
  const data = progress as
    { stages?: unknown; active_stage?: string | null } | undefined;
  return data?.stages ? ENGINE_STAGES.includes(data.active_stage ?? "") : true;
}

function seconds(from: string, to: string | null | undefined): string {
  const total = Math.max(
    0,
    Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 1000),
  );
  const minutes = Math.floor(total / 60);
  return minutes ? `${minutes}m ${total % 60}s` : `${total}s`;
}

function stagesOf(progress: unknown): Stage[] {
  if (!progress || typeof progress !== "object") return [];
  const stages = (progress as { stages?: unknown }).stages;
  return Array.isArray(stages)
    ? stages.filter(
        (s): s is Stage =>
          !!s && typeof s === "object" && typeof (s as Stage).name === "string",
      )
    : [];
}

function flatten(
  value: unknown,
  prefix = "",
  out: [string, string][] = [],
): [string, string][] {
  if (value == null || typeof value !== "object") {
    if (
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    )
      out.push([prefix, String(value)]);
    return out;
  }
  if (Array.isArray(value)) {
    value.forEach((item, i) => flatten(item, `${prefix}[${i}]`, out));
    return out;
  }
  for (const [key, item] of Object.entries(value as Record<string, unknown>))
    flatten(item, prefix ? `${prefix}.${key}` : key, out);
  return out;
}

function errorCount(session: Session): number {
  let count = session.error ? 1 : 0;
  count += stagesOf(session.progress).filter((s) =>
    /fail|error|interrupt|blocked/i.test(s.state),
  ).length;
  return count;
}

const HEIGHT_KEY = "finthesis:console-height";

export function ExecuteConsole({
  actions,
  requestFor,
  disabled,
}: {
  actions: string[];
  requestFor: (action: string) => Request;
  disabled: boolean;
}) {
  const query = useQueryClient();
  const [sessions, setSessions] = useState<Session[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<
    "engine" | "output" | "logs" | "errors" | "summary"
  >("output");
  const [frame, setFrame] = useState<EngineFrame | null>(null);
  const [frameStage, setFrameStage] = useState("");
  const [frameLive, setFrameLive] = useState(false);
  const [engineEligible, setEngineEligible] = useState(false);
  const [frameStatus, setFrameStatus] = useState<
    "idle" | "waiting" | "ready" | "error" | "done"
  >("idle");
  const [frameOp, setFrameOp] = useState<string | null>(null);
  const [disconnected, setDisconnected] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);
  const [, setTick] = useState(0);
  const userPickedTab = useRef(false);
  const activeRef = useRef(false);
  const [phase, setPhase] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [height, setHeight] = useState(
    () => Number(sessionStorage.getItem(HEIGHT_KEY)) || 340,
  );
  // A height chosen earlier in this browser session stays in effect.
  const manualHeight = useRef<number | null>(
    Number(sessionStorage.getItem(HEIGHT_KEY)) || null,
  );
  const dimsRef = useRef<{ width: number; height: number } | null>(null);
  const navInFlight = useRef(false);
  const lastNavAt = useRef(0);
  const fastPollUntil = useRef(0);
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const running = useRef(false);
  const activeId = sessions.find((s) => s.active)?.id ?? null;
  useEffect(() => {
    if (tab !== "engine" || manualHeight.current !== null) return;
    const apply = () =>
      setHeight(
        Math.round(Math.min(800, Math.max(420, window.innerHeight * 0.7))),
      );
    apply();
    window.addEventListener("resize", apply);
    return () => window.removeEventListener("resize", apply);
  }, [tab]);
  activeRef.current = activeId !== null && activeId === frameOp;

  const merge = (op: Operation) => {
    setSessions((current) => {
      const existing = current.find((s) => s.id === op.id);
      // A delayed response must not revive an operation already seen finished.
      if (existing && !existing.active && op.active) return current;
      const incoming = (op.events ?? []) as [string, string][];
      const total = op.event_total ?? incoming.length;
      const first = total - incoming.length;
      const lastSeq = existing?.lastSeq ?? 0;
      const fresh = incoming
        .map(([when, phase], i) => ({ seq: first + i + 1, when, phase }))
        .filter((event) => event.seq > lastSeq);
      const unchanged =
        !!existing &&
        !fresh.length &&
        JSON.stringify(existing.progress) === JSON.stringify(op.progress);
      const next: Session = {
        id: op.id,
        action: op.action,
        reference: op.reference,
        state: op.state,
        active: op.active,
        started_at: op.started_at,
        finished_at: op.finished_at,
        error: op.error,
        result: op.result,
        progress: op.progress,
        family: op.family,
        version: op.version,
        monitored: op.monitored,
        interval: op.interval,
        events: [...(existing?.events ?? []), ...fresh].slice(-200),
        lastSeq: Math.max(lastSeq, total),
        clearedThrough: existing?.clearedThrough ?? 0,
        changedAt: unchanged ? existing.changedAt : Date.now(),
      };
      if (!existing) return [...current, next].slice(-10);
      return current.map((s) => (s.id === op.id ? next : s));
    });
  };

  // Live updates via SSE, falling back to non-overlapping polling.
  useEffect(() => {
    if (!activeId) return;
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const poll = () => {
      void api<Operation>("/operations/" + encodeURIComponent(activeId))
        .then((op) => {
          if (stopped) return;
          setDisconnected(false);
          merge(op);
        })
        .catch((err: { status?: number }) => {
          if (stopped) return;
          if (err.status !== 404) return setDisconnected(true);
          // Studio no longer tracks it (for example after a restart).
          setSessions((current) =>
            current.map((s) =>
              s.id === activeId
                ? { ...s, active: false, state: "no longer tracked" }
                : s,
            ),
          );
        })
        .finally(() => {
          if (!stopped) timer = setTimeout(poll, 1200);
        });
    };
    try {
      source = new EventSource(
        "/api/v1/operations/" + encodeURIComponent(activeId) + "/events",
      );
      source.onmessage = (message) => {
        try {
          setDisconnected(false);
          merge(JSON.parse(message.data) as Operation);
        } catch {
          /* ignore malformed frames */
        }
      };
      source.onerror = () => {
        source?.close();
        source = null;
        if (!timer) timer = setTimeout(poll, 1200);
      };
    } catch {
      timer = setTimeout(poll, 1200);
    }
    const clock = setInterval(() => setTick((n) => n + 1), 1000);
    return () => {
      stopped = true;
      source?.close();
      clearTimeout(timer);
      clearInterval(clock);
      setDisconnected(false);
    };
  }, [activeId]);

  // Start frame polling only once an operation can actually draw Engine frames.
  const activeSession = sessions.find((s) => s.id === activeId);
  const drawing =
    !!activeSession?.monitored && engineRunning(activeSession.progress);
  useEffect(() => {
    if (activeId && drawing) setFrameOp(activeId);
  }, [activeId, drawing]);

  // Poll the latest native Engine frame. Eligible operations show a waiting
  // state until the first frame; polling stops after completion, after one
  // final fetch, and never overlaps itself.
  useEffect(() => {
    if (!frameOp) return;
    setFrame(null);
    setFrameStage("");
    setFrameLive(false);
    setFrameStatus("waiting");
    let cancelled = false;
    let inFlight = false;
    let lastKey = "";
    let failures = 0;
    const fetchFrame = async () => {
      if (inFlight || cancelled) return;
      inFlight = true;
      try {
        const dims = dimsRef.current;
        const query = dims ? `?width=${dims.width}&height=${dims.height}` : "";
        const data = await api<{
          frame: unknown;
          stage: string;
          state: string;
        }>("/operations/" + encodeURIComponent(frameOp) + "/frame" + query);
        const parsed = parseFrame(data.frame);
        if (cancelled) return;
        if (!parsed) {
          failures += 1;
          if (failures > 6) setFrameStatus("error");
          return;
        }
        failures = 0;
        const key = JSON.stringify(parsed);
        if (key !== lastKey) {
          lastKey = key;
          setFrame(parsed);
        }
        // Stage and liveness update even when the frame itself is unchanged.
        setFrameStage(data.stage);
        setFrameLive(data.state === "running");
        setFrameStatus("ready");
        if (!userPickedTab.current) setTab("engine");
      } catch (err) {
        if (cancelled) return;
        // 404 only means the Engine has not drawn its first frame yet.
        if ((err as { status?: number }).status === 404) return;
        failures += 1;
        if (failures > 6) setFrameStatus("error");
      } finally {
        inFlight = false;
      }
    };
    void fetchFrame();
    let lastFetch = 0;
    const timer = setInterval(() => {
      if (Date.now() < fastPollUntil.current) {
        void fetchFrame();
        lastFetch = Date.now();
        return;
      }
      if (Date.now() - lastFetch < 500) return;
      lastFetch = Date.now();
      if (!activeRef.current) {
        // Operation finished: one final fetch, then stop polling.
        clearInterval(timer);
        void fetchFrame().then(() => {
          if (!cancelled) setFrameStatus((c) => (c === "ready" ? "done" : c));
        });
        return;
      }
      void fetchFrame();
    }, 200);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [frameOp]);

  // Measure the terminal content area and report bounded native dimensions.
  useEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const measure = () => {
      const probe = el.querySelector<HTMLElement>(".engine-tui-probe");
      if (!probe) return;
      const charWidth = probe.offsetWidth / 10;
      const lineHeight = parseFloat(getComputedStyle(probe).lineHeight) || 17;
      const style = getComputedStyle(el);
      const padX =
        parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
      const padY =
        parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
      const width = Math.min(
        240,
        Math.max(80, Math.floor((el.clientWidth - padX) / charWidth)),
      );
      const height = Math.min(
        80,
        Math.max(22, Math.floor((el.clientHeight - padY) / lineHeight)),
      );
      if (
        dimsRef.current?.width !== width ||
        dimsRef.current?.height !== height
      ) {
        dimsRef.current = { width, height };
      }
    };
    const observer = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(measure, 150);
    });
    observer.observe(el);
    return () => {
      observer.disconnect();
      clearTimeout(timer);
    };
  }, [tab, collapsed]);

  const sendNavigation = (action: string) => {
    if (!activeId || navInFlight.current) return;
    const now = Date.now();
    if (now - lastNavAt.current < 40) return;
    lastNavAt.current = now;
    navInFlight.current = true;
    fastPollUntil.current = now + 1500;
    void post("/operations/" + encodeURIComponent(activeId) + "/navigation", {
      action,
    })
      .catch(() => undefined)
      .finally(() => {
        navInFlight.current = false;
      });
  };

  // Restore this recipe's operation from the backend, never from browser storage.
  const { family, reference, version } = requestFor(actions[0]);
  const tracked = useQuery({
    queryKey: ["operations", "console"],
    queryFn: () => api<{ operations: Operation[] }>("/operations"),
    refetchInterval: 3000,
  });
  const listed = tracked.data?.operations ?? [];
  const mine = listed.find(
    (op) => op.family === family && op.reference === reference,
  );
  const elsewhere = listed.find(
    (op) => op.active && !(op.family === family && op.reference === reference),
  );
  useEffect(() => {
    if (!mine || sessions.some((s) => s.id === mine.id)) return;
    void api<Operation>("/operations/" + encodeURIComponent(mine.id))
      .then((op) => {
        merge(op);
        setSelectedId(op.id);
        setEngineEligible(!!op.monitorable);
      })
      .catch(() => undefined);
  }, [mine?.id]);

  const [pendingAction, setPendingAction] = useState<string | null>(null);
  async function run(action: string) {
    if (running.current) return;
    running.current = true;
    setPendingAction(action);
    setError(null);
    setPhase("reviewing");
    try {
      const review = await post<{ review: string; monitorable: boolean }>(
        "/workflows/review",
        requestFor(action),
      );
      setPhase("confirming");
      // Never request an external monitor from the workflow console.
      const op = await post<Operation>("/workflows/confirm", {
        review: review.review,
        ...(review.monitorable ? { browser: true } : {}),
      });
      setEngineEligible(review.monitorable);
      query.setQueryData(["operation", op.id], op);
      void query.invalidateQueries({ queryKey: ["operations"] });
      // A new operation starts with a fresh view and automatic tab selection.
      userPickedTab.current = false;
      setFrame(null);
      setFrameOp(null);
      setFrameStatus("idle");
      merge(op);
      setSelectedId(op.id);
      setTab("output");
      setCollapsed(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      running.current = false;
      setPhase(null);
      setPendingAction(null);
    }
  }

  const selected = sessions.find((s) => s.id === selectedId) ?? sessions.at(-1);
  const stages = selected ? stagesOf(selected.progress) : [];
  const acquisition = selected ? acquisitionOf(selected.progress) : null;
  const errors = selected ? errorCount(selected) : 0;
  const visibleEvents = selected
    ? selected.events.filter((event) => event.seq > selected.clearedThrough)
    : [];

  useEffect(() => {
    if (autoScroll && bodyRef.current)
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
  }, [selected?.lastSeq, selected?.changedAt, tab, autoScroll, selected?.id]);

  const report = (session: Session) =>
    [
      `Operation ${session.id}`,
      `${session.action} · ${session.reference} · ${session.state}`,
      `Started ${session.started_at} · elapsed ${seconds(session.started_at, session.finished_at)}`,
      ...stagesOf(session.progress).map(
        (stage) => `Stage ${stage.name}: ${stage.state} ${stage.summary}`,
      ),
      ...(acquisition
        ? [
            `Files ${acquisition.files.resolved}/${acquisition.files.total} · downloaded ${acquisition.files.downloaded} · reused ${acquisition.files.reused} · failed ${acquisition.files.failed}`,
            ...acquisition.failures,
          ]
        : []),
      ...visibleEvents.map((event) => `${event.when}  ${event.phase}`),
      ...(session.error ? [`Error: ${session.error}`] : []),
    ].join("\n");

  const cancel = async () => {
    if (!activeId) return;
    const op = await post<Operation>(
      "/operations/" + encodeURIComponent(activeId) + "/cancel",
    );
    merge(op);
    setConfirmingCancel(false);
  };

  return (
    <div className="stack">
      <div className="row execute-actions">
        {actions.map((item) => (
          <button
            key={item}
            className={
              item === "run" || item === "download" ? "primary" : undefined
            }
            disabled={disabled || phase !== null || !!activeId}
            onClick={() => void run(item)}
          >
            {pendingAction === item && phase === "reviewing"
              ? "Validating…"
              : pendingAction === item && phase === "confirming"
                ? "Starting…"
                : item === "run" || item === "download"
                  ? "Run"
                  : title(item)}
          </button>
        ))}
      </div>
      {error && (
        <p className="op-warning" role="alert">
          {error}
        </p>
      )}
      {elsewhere && (
        <p className="muted">
          Another operation is running — {title(elsewhere.action)} ·{" "}
          {elsewhere.reference}.{" "}
          {elsewhere.family && (
            <a
              href={`/workflows?family=${elsewhere.family}&recipe=${encodeURIComponent(elsewhere.reference)}`}
            >
              Open it
            </a>
          )}
        </p>
      )}
      {selected?.active && selected.version && selected.version !== version && (
        <p className="op-warning">
          This operation is running a previously saved revision of the recipe.
        </p>
      )}
      {disconnected && (
        <p className="op-warning" role="status">
          Connection to Studio interrupted. Retrying; the operation state is
          unknown until it returns.
        </p>
      )}
      {selected && (
        <section className="op-console" aria-label="Execution console">
          <div className="op-console-head">
            <div className="row" role="tablist" aria-label="Console views">
              {(
                [
                  ...(engineEligible || frame
                    ? [["engine", "Engine"] as const]
                    : []),
                  ["output", "Output"],
                  ["logs", "Detailed logs"],
                  ["errors", `Errors${errors ? ` (${errors})` : ""}`],
                  ["summary", "Summary"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  role="tab"
                  aria-selected={tab === key}
                  className={tab === key ? "primary" : undefined}
                  onClick={() => {
                    userPickedTab.current = true;
                    setTab(key);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            {tab === "engine" && frame && (
              <span className="op-engine-help" title="Native navigation keys">
                {frameStage === "merge"
                  ? "↑↓ Scroll · PgUp/PgDn Page · d/Enter/Tab Detail · Esc Close"
                  : frameStage === "convert"
                    ? "↑↓ Navigate · PgUp/PgDn Page · d/Enter/Tab Detail · ? Help · Esc Overview"
                    : "↑↓ Navigate · PgUp/PgDn Scroll · d/Enter/Tab Detail · a Next active · ? Help · Esc Close"}
              </span>
            )}
            <div className="row">
              {selected.active &&
                (confirmingCancel ? (
                  <>
                    <span>Interrupt and wait for cleanup?</span>
                    <button className="danger" onClick={() => void cancel()}>
                      Confirm cancel
                    </button>
                    <button onClick={() => setConfirmingCancel(false)}>
                      Keep running
                    </button>
                  </>
                ) : (
                  <button
                    className="danger"
                    onClick={() => setConfirmingCancel(true)}
                  >
                    <Square /> Cancel
                  </button>
                ))}
              {!autoScroll && (
                <button
                  onClick={() => {
                    setAutoScroll(true);
                    if (bodyRef.current)
                      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
                  }}
                >
                  Jump to latest
                </button>
              )}
              <button
                onClick={() => {
                  void (
                    navigator.clipboard?.writeText(report(selected)) ??
                    Promise.reject(new Error("unavailable"))
                  )
                    .then(() => setCopied("Copied"))
                    .catch(() => setCopied("Copy failed"))
                    .finally(() => setTimeout(() => setCopied(null), 2000));
                }}
              >
                <Copy /> {copied ?? "Copy"}
              </button>
              <button
                onClick={() =>
                  setSessions((current) =>
                    current.map((s) =>
                      s.id === selected.id
                        ? { ...s, clearedThrough: s.lastSeq }
                        : s,
                    ),
                  )
                }
              >
                <Trash2 /> Clear
              </button>
              <button onClick={() => setExpanded((v) => !v)}>
                {expanded ? "Restore" : "Expand"}
              </button>
              <button
                aria-label={collapsed ? "Expand console" : "Collapse console"}
                onClick={() => setCollapsed((v) => !v)}
              >
                {collapsed ? <ChevronDown /> : <ChevronUp />}
              </button>
            </div>
          </div>
          {!collapsed && (
            <>
              <div
                ref={bodyRef}
                className="op-terminal"
                style={{ height: expanded ? "calc(100vh - 180px)" : height }}
                onScroll={(event) => {
                  const el = event.currentTarget;
                  setAutoScroll(
                    el.scrollHeight - el.scrollTop - el.clientHeight < 24,
                  );
                }}
                tabIndex={0}
              >
                {tab === "engine" && !frame && (
                  <p className="op-term-line">
                    <span className="op-term-time">—</span>
                    <span>
                      {frameStatus === "error"
                        ? "Native Engine monitoring failed. General output remains available."
                        : frameOp
                          ? "Waiting for the first native Engine frame…"
                          : "Waiting for an Engine stage to start…"}
                    </span>
                  </p>
                )}
                {tab === "engine" && (
                  <span className="engine-tui-probe" aria-hidden="true">
                    0000000000
                  </span>
                )}
                {tab === "engine" && frame && (
                  <>
                    <p className="op-term-line">
                      <span className="op-term-time">—</span>
                      <span>
                        Native Engine · {frameStage || "stage"} ·{" "}
                        {frameStatus === "done" || !frameLive
                          ? "Final frame retained"
                          : "Live"}
                      </span>
                    </p>
                    <EngineTui
                      frame={frame}
                      live={frameLive && frameStatus !== "done"}
                      onNavigate={sendNavigation}
                    />
                  </>
                )}
                {tab === "output" && (
                  <>
                    <p className="op-term-line">
                      <span className="op-term-time">
                        {stamp(selected.started_at).slice(11)}
                      </span>
                      <span>
                        {title(selected.action)} · {selected.reference} ·{" "}
                        {title(selected.state)}
                      </span>
                    </p>
                    {stages.map((stage) => (
                      <p key={stage.name} className="op-term-line">
                        <span className="op-term-time">
                          {stage.started_at
                            ? seconds(stage.started_at, stage.finished_at)
                            : "—"}
                        </span>
                        <span>
                          {title(stage.name)}: {stage.state}
                          {stage.phase
                            ? ` · ${stage.phase.replaceAll("_", " ")}`
                            : ""}
                          {stage.summary ? ` · ${stage.summary}` : ""}
                        </span>
                      </p>
                    ))}
                    {acquisition && (
                      <AcquisitionMonitor
                        data={acquisition}
                        download={!selected.action.endsWith(" map")}
                        interval={selected.interval}
                      />
                    )}
                    {visibleEvents.map((event) => (
                      <p key={event.seq} className="op-term-line">
                        <span className="op-term-time">
                          {stamp(event.when).slice(11)}
                        </span>
                        <span>{event.phase}</span>
                      </p>
                    ))}
                    {selected.error && (
                      <p className="op-term-line op-term-error" role="alert">
                        <span className="op-term-time">—</span>
                        <span>{selected.error}</span>
                      </p>
                    )}
                    {selected.active && (
                      <p className="op-term-line muted">
                        Running · elapsed {seconds(selected.started_at, null)} ·
                        last progress update{" "}
                        {Math.round((Date.now() - selected.changedAt) / 1000)}s
                        ago
                      </p>
                    )}
                  </>
                )}
                {tab === "logs" && (
                  <pre className="op-term-pre">
                    {JSON.stringify(
                      {
                        events: visibleEvents,
                        progress: selected.progress,
                        result: selected.result,
                      },
                      null,
                      2,
                    )}
                  </pre>
                )}
                {tab === "errors" && (
                  <>
                    {selected.error && (
                      <p className="op-term-line op-term-error" role="alert">
                        <span className="op-term-time">—</span>
                        <span>{selected.error}</span>
                      </p>
                    )}
                    {stages
                      .filter((s) =>
                        /fail|error|interrupt|blocked/i.test(s.state),
                      )
                      .map((s) => (
                        <p key={s.name} className="op-term-line op-term-error">
                          <span className="op-term-time">—</span>
                          <span>
                            {title(s.name)} failed: {s.state}
                            {s.summary ? ` · ${s.summary}` : ""}
                          </span>
                        </p>
                      ))}
                    {!selected.error &&
                      !stages.some((s) =>
                        /fail|error|interrupt|blocked/i.test(s.state),
                      ) && <p className="op-term-line">No errors recorded.</p>}
                  </>
                )}
                {tab === "summary" && (
                  <>
                    <p className="op-term-line">
                      <span className="op-term-time">—</span>
                      <span>
                        {title(selected.action)} · {selected.reference} ·{" "}
                        {title(selected.state)}
                      </span>
                    </p>
                    <p className="op-term-line">
                      <span className="op-term-time">—</span>
                      <span>
                        Started {stamp(selected.started_at)}
                        {selected.finished_at
                          ? ` · Finished ${stamp(selected.finished_at)}`
                          : ""}
                      </span>
                    </p>
                    {stages.map((stage) => (
                      <p key={stage.name} className="op-term-line">
                        <span className="op-term-time">—</span>
                        <span>
                          {title(stage.name)}: {stage.state}
                          {stage.summary ? ` · ${stage.summary}` : ""}
                        </span>
                      </p>
                    ))}
                    {flatten(selected.result).map(([key, value]) => (
                      <p key={key} className="op-term-line">
                        <span className="op-term-time">—</span>
                        <span>
                          {key}: {value}
                        </span>
                      </p>
                    ))}
                  </>
                )}
              </div>
              <div
                className="op-console-resize"
                onPointerDown={(event) => {
                  const startY = event.clientY;
                  const startHeight = height;
                  const move = (e: PointerEvent) => {
                    const next = Math.min(
                      900,
                      Math.max(160, startHeight + e.clientY - startY),
                    );
                    manualHeight.current = next;
                    setHeight(next);
                  };
                  const up = () => {
                    if (manualHeight.current)
                      sessionStorage.setItem(
                        HEIGHT_KEY,
                        String(manualHeight.current),
                      );
                    window.removeEventListener("pointermove", move);
                    window.removeEventListener("pointerup", up);
                  };
                  window.addEventListener("pointermove", move);
                  window.addEventListener("pointerup", up);
                }}
              />
            </>
          )}
        </section>
      )}
    </div>
  );
}
