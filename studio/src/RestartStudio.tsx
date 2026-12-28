/** Restart Studio from the page: list what is open, then come back to this tab. */
import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { RotateCw } from "lucide-react";
import { api, post, type Context } from "./api";
import type { components } from "./schema";

type Running = components["schemas"]["RunningWork"];
const WAIT_MS = 60_000;

/** Reload once a different process answers on this address. */
function useReturn(instance: string, waiting: boolean) {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!waiting) return;
    const deadline = Date.now() + WAIT_MS;
    const timer = setInterval(() => {
      if (Date.now() >= deadline) setLate(true);
      api<Context>("/context", AbortSignal.timeout(2000)).then(
        (context) => {
          if (context.instance !== instance) location.reload();
        },
        () => {},
      );
    }, 1000);
    return () => clearInterval(timer);
  }, [instance, waiting]);
  return late;
}

export default function RestartStudio({
  instance,
  primary,
  automatic,
}: {
  instance: string;
  primary?: boolean;
  /** Restart without asking, but only if nothing is open or running. */
  automatic?: boolean;
}) {
  const running = useMutation({
    mutationFn: () => api<Running>("/recovery/running"),
  });
  const restart = useMutation({
    mutationFn: (byItself: boolean) =>
      post("/recovery/restart", { saved: !byItself, automatic: byItself }),
    onError: () => running.mutate(),
  });
  const tried = useRef(false);
  const { mutateAsync: look } = running;
  const { mutate: go } = restart;
  useEffect(() => {
    if (!automatic || tried.current) return;
    tried.current = true;
    void look().then((now) => {
      if (now.available && !now.jobs.length && !now.notebooks.length) go(true);
    });
  }, [automatic, look, go]);
  const late = useReturn(instance, restart.isSuccess);
  const open = running.data;
  if (restart.isSuccess)
    return (
      <div className="stack">
        <p role="status">
          {late
            ? "Studio has not come back after 60 seconds."
            : "Restarting Studio. This page reloads by itself…"}
        </p>
        {late && open && (
          <>
            <p>Run this in a terminal:</p>
            <pre className="mono recovery-command">{open.command}</pre>
          </>
        )}
      </div>
    );
  return (
    <div className="stack">
      {!open && (
        <div className="row">
          <button
            className={primary ? "primary" : undefined}
            disabled={running.isPending}
            onClick={() => running.mutate()}
          >
            <RotateCw />
            Restart Studio
          </button>
        </div>
      )}
      {open && !open.available && (
        <>
          <p>Restart Studio from a terminal:</p>
          <pre className="mono recovery-command">{open.command}</pre>
        </>
      )}
      {open && open.available && (
        <div className="system-review stack pad">
          {!!open.jobs.length && (
            <>
              <p>Wait for these to finish, or cancel them, then check again:</p>
              <ul aria-label="Running jobs">
                {open.jobs.map((job) => (
                  <li key={job}>{job}</li>
                ))}
              </ul>
            </>
          )}
          {!!open.notebooks.length && (
            <>
              <p>
                <strong>Save your work first.</strong> These notebooks will be
                closed:
              </p>
              <ul aria-label="Open notebooks">
                {open.notebooks.map((notebook, index) => (
                  <li key={index}>{notebook}</li>
                ))}
              </ul>
            </>
          )}
          {!open.jobs.length && !open.notebooks.length && (
            <p>No notebooks are open and no jobs are running.</p>
          )}
          <div className="row">
            {open.jobs.length ? (
              <button onClick={() => running.mutate()}>Check again</button>
            ) : (
              <button
                className="primary"
                disabled={restart.isPending}
                onClick={() => restart.mutate(false)}
              >
                {open.notebooks.length
                  ? "I saved my work, restart"
                  : "Restart now"}
              </button>
            )}
            <button onClick={() => running.reset()}>Cancel</button>
          </div>
        </div>
      )}
      {(restart.error || running.error) && (
        <p role="alert">{(restart.error || running.error)?.message}</p>
      )}
    </div>
  );
}
