import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { Activity, X } from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { Operation } from "./OperationControls";

export default function ActivityPanel({
  navigate,
}: Pick<Workspace, "navigate">) {
  const [open, show] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);
  const items = useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) =>
      api<{ operations: Operation[] }>("/operations", signal),
    refetchInterval: open ? 1800 : 5000,
  });
  const stop = useMutation({
    mutationFn: (id: string) =>
      post("/operations/" + encodeURIComponent(id) + "/cancel"),
    onSuccess: () => items.refetch(),
  });
  const all = items.data?.operations ?? [];
  const active = all.filter((op) => op.active);
  const failed = all.filter((op) => op.error && !op.active);
  const recent = [...active, ...all.filter((op) => !op.active).slice(0, 4)];
  function elapsed(op: Operation) {
    const start = Date.parse(op.started_at);
    if (!Number.isFinite(start)) return "";
    const end = op.finished_at ? Date.parse(op.finished_at) : Date.now();
    const seconds = Math.max(0, Math.round((end - start) / 1000));
    return seconds < 60
      ? seconds + "s"
      : Math.floor(seconds / 60) + "m " + (seconds % 60) + "s";
  }
  function counts(op: Operation) {
    const progress = op.progress as
      { done?: number; total?: number } | undefined;
    const done = progress?.done;
    const total = progress?.total;
    return Number.isFinite(done) && Number.isFinite(total) && total! > 0
      ? done! + " of " + total!
      : "";
  }
  function go(path: string) {
    show(false);
    navigate(path);
  }
  return (
    <Dialog.Root open={open} onOpenChange={show}>
      <Dialog.Trigger
        className="activity-toggle"
        aria-label="Background activity"
        title="Background activity"
      >
        <Activity />
        {active.length > 0 && (
          <b aria-label={active.length + " running"}>{active.length}</b>
        )}
        {failed.length > 0 && (
          <b
            className="activity-failed"
            role="status"
            aria-label={failed.length + " failed"}
          >
            {failed.length}!
          </b>
        )}
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="palette panel pad stack">
          <div className="between">
            <Dialog.Title>Activity</Dialog.Title>
            <Dialog.Close aria-label="Close activity">
              <X />
            </Dialog.Close>
          </div>
          <Dialog.Description className="muted">
            Current and recently finished operations in this Studio session.
          </Dialog.Description>
          {(items.error || stop.error) && (
            <p role="alert">{items.error?.message ?? stop.error?.message}</p>
          )}
          {recent.map((op) => (
            <div key={op.id} className="stack">
              <div className="between">
                <button
                  onClick={() =>
                    go("/runs?operation=" + encodeURIComponent(op.id))
                  }
                >
                  {op.action} · {op.reference}
                </button>
                <span
                  style={{
                    color: op.error ? "var(--down-text)" : "var(--time)",
                  }}
                >
                  {op.state}
                </span>
              </div>
              <div className="muted">
                {elapsed(op) && <span>{elapsed(op)} · </span>}
                {counts(op) && <span>{counts(op)}</span>}
                {op.error && (
                  <details>
                    <summary>Error details</summary>
                    <p>{op.error}</p>
                  </details>
                )}
              </div>
              {op.active &&
                (confirming === op.id ? (
                  <div className="row">
                    <span>Interrupt and wait for cleanup?</span>
                    <button
                      className="danger"
                      disabled={stop.isPending}
                      onClick={() => {
                        stop.mutate(op.id);
                        setConfirming(null);
                      }}
                    >
                      Confirm cancel
                    </button>
                    <button onClick={() => setConfirming(null)}>
                      Keep running
                    </button>
                  </div>
                ) : (
                  <button
                    className="danger"
                    disabled={stop.isPending}
                    onClick={() => setConfirming(op.id)}
                  >
                    Cancel
                  </button>
                ))}
            </div>
          ))}
          {!recent.length && !items.error && <p>No recent operations.</p>}
          <button onClick={() => go("/runs")}>View run history</button>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
