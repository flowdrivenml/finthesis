import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Copy, Square, Trash2 } from "lucide-react";
import { api, post } from "./api";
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
  events: [string, string][];
  seen: Set<string>;
  cleared: boolean;
};

type Stage = { name: string; state: string; phase: string; summary: string };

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

function acquisitionCounts(
  progress: unknown,
): { done: number; total: number } | null {
  if (!progress || typeof progress !== "object") return null;
  const data = progress as {
    acquisition?: { requests?: { finished: string }; total_requests?: string };
  };
  const source = data.acquisition;
  const done = Number(source?.requests?.finished);
  const total = Number(source?.total_requests);
  return Number.isFinite(done) && Number.isFinite(total) && total > 0
    ? { done, total }
    : null;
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
    "idle" | "waiting" | "ready" | "unsupported" | "error" | "done"
  >("idle");
  const userPickedTab = useRef(false);
  const activeRef = useRef(false);
  const [phase, setPhase] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [height, setHeight] = useState(340);
  const manualHeight = useRef<number | null>(null);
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
  activeRef.current = activeId !== null;

  const merge = (op: Operation) => {
    setSessions((current) => {
      const existing = current.find((s) => s.id === op.id);
      const events = [...(existing?.events ?? [])];
      const seen = new Set(existing?.seen ?? []);
      for (const event of (op.events ?? []) as [string, string][]) {
        const key = event.join("|");
        if (!seen.has(key)) {
          seen.add(key);
          events.push(event);
        }
      }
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
        events: events.slice(-200),
        seen,
        cleared: existing?.cleared ?? false,
      };
      const rest = current.filter((s) => s.id !== op.id);
      return [...rest, next].slice(-10);
    });
  };

  // Live updates via SSE, falling back to polling.
  useEffect(() => {
    if (!activeId) return;
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setInterval> | null = null;
    let stopped = false;
    const poll = () => {
      void api<Operation>("/operations/" + encodeURIComponent(activeId))
        .then((op) => {
          if (!stopped) merge(op);
        })
        .catch(() => undefined);
    };
    try {
      source = new EventSource(
        "/api/v1/operations/" + encodeURIComponent(activeId) + "/events",
      );
      source.onmessage = (message) => {
        try {
          merge(JSON.parse(message.data) as Operation);
        } catch {
          /* ignore malformed frames */
        }
      };
      source.onerror = () => {
        if (source) source.close();
        source = null;
        if (!timer) timer = setInterval(poll, 1200);
      };
    } catch {
      timer = setInterval(poll, 1200);
    }
    return () => {
      stopped = true;
      source?.close();
      if (timer) clearInterval(timer);
    };
  }, [activeId]);

  // Poll the latest native Engine frame. Eligible operations show a waiting
  // state until the first frame; polling stops after completion, after one
  // final fetch, and never overlaps itself.
  useEffect(() => {
    if (!activeId) return;
    setFrame(null);
    setFrameStage("");
    setFrameLive(false);
    setFrameStatus(engineEligible ? "waiting" : "idle");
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
        }>("/operations/" + encodeURIComponent(activeId) + "/frame" + query);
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
        const status = (err as { status?: number }).status;
        if (status === 404) {
          failures += 1;
          // No session yet, or the operation is not native-supported.
          setFrameStatus((current) =>
            current === "ready"
              ? current
              : failures > 6
                ? "unsupported"
                : "waiting",
          );
        } else {
          failures += 1;
          if (failures > 6) setFrameStatus("error");
        }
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
  }, [activeId]);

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

  // Restore an active operation after navigation / refresh without resubmitting.
  useEffect(() => {
    const stored = sessionStorage
      .getItem("finthesis:console")
      ?.split("|")
      .find((entry) => entry.startsWith(requestFor(actions[0])?.family + ":"));
    if (!stored) return;
    const id = stored.split(":").at(-1);
    if (!id) return;
    void api<Operation>("/operations/" + encodeURIComponent(id))
      .then((op) => {
        merge(op);
        setSelectedId(op.id);
      })
      .catch(() => undefined);
  }, []);

  async function run(action: string) {
    if (running.current) return;
    running.current = true;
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
      sessionStorage.setItem(
        "finthesis:console",
        requestFor(action).family +
          ":" +
          requestFor(action).reference +
          ":" +
          action +
          ":" +
          op.id,
      );
      merge(op);
      setSelectedId(op.id);
      setTab("output");
      setCollapsed(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      running.current = false;
      setPhase(null);
    }
  }

  const selected = sessions.find((s) => s.id === selectedId) ?? sessions.at(-1);
  const stages = selected ? stagesOf(selected.progress) : [];
  const counts = selected ? acquisitionCounts(selected.progress) : null;
  const errors = selected ? errorCount(selected) : 0;
  const visibleEvents = selected && !selected.cleared ? selected.events : [];

  useEffect(() => {
    if (autoScroll && bodyRef.current)
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
  }, [visibleEvents.length, tab, autoScroll, selected?.id]);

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
            className="primary"
            disabled={disabled || phase !== null || !!activeId}
            onClick={() => void run(item)}
          >
            {phase === "reviewing" && item === actions[0]
              ? "Validating…"
              : phase === "confirming"
                ? "Starting…"
                : item === "run"
                  ? "Run pipeline"
                  : title(item)}
          </button>
        ))}
      </div>
      {error && (
        <p className="op-warning" role="alert">
          {error}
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
              <label className="row">
                <input
                  type="checkbox"
                  checked={autoScroll}
                  onChange={(e) => setAutoScroll(e.target.checked)}
                />
                Auto-scroll
              </label>
              <button
                onClick={() => {
                  if (bodyRef.current)
                    bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
                }}
              >
                Jump to latest
              </button>
              <button
                onClick={() => {
                  void navigator.clipboard?.writeText(
                    visibleEvents
                      .map(
                        ([when, phase]) => `${stamp(when).slice(11)}  ${phase}`,
                      )
                      .join("\n"),
                  );
                }}
              >
                <Copy /> Copy
              </button>
              <button
                onClick={() =>
                  setSessions((current) =>
                    current.map((s) =>
                      s.id === selected.id ? { ...s, cleared: true } : s,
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
          {sessions.length > 1 && (
            <div className="row op-console-sessions">
              {sessions.map((s) => (
                <button
                  key={s.id}
                  className={s.id === selected.id ? "primary" : undefined}
                  onClick={() => setSelectedId(s.id)}
                >
                  {title(s.action)} · {title(s.state)}
                </button>
              ))}
            </div>
          )}
          {!collapsed && (
            <>
              <div
                ref={bodyRef}
                className="op-terminal"
                style={{ height: expanded ? "calc(100vh - 180px)" : height }}
                tabIndex={0}
              >
                {tab === "engine" && !frame && (
                  <p className="op-term-line">
                    <span className="op-term-time">—</span>
                    <span>
                      {frameStatus === "unsupported"
                        ? "This operation does not produce a native Engine display."
                        : frameStatus === "error"
                          ? "Native Engine monitoring failed. General output remains available."
                          : "Waiting for the first native Engine frame…"}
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
                        <span className="op-term-time">—</span>
                        <span>
                          {title(stage.name)}: {stage.state}
                          {stage.phase
                            ? ` · ${stage.phase.replaceAll("_", " ")}`
                            : ""}
                          {stage.summary ? ` · ${stage.summary}` : ""}
                        </span>
                      </p>
                    ))}
                    {counts && (
                      <p className="op-term-line">
                        <span className="op-term-time">—</span>
                        <span>
                          Acquisition: {counts.done} / {counts.total} requests
                          completed
                        </span>
                      </p>
                    )}
                    {visibleEvents.map(([when, phase], i) => (
                      <p key={i} className="op-term-line">
                        <span className="op-term-time">
                          {stamp(when).slice(11)}
                        </span>
                        <span>{phase}</span>
                      </p>
                    ))}
                    {selected.error && (
                      <p className="op-term-line op-term-error" role="alert">
                        <span className="op-term-time">—</span>
                        <span>{selected.error}</span>
                      </p>
                    )}
                    {selected.active && (
                      <p className="op-term-line muted">Running…</p>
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
