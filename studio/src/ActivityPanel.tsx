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
  const recent = [...active, ...all.filter((op) => !op.active).slice(0, 4)];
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
        {active.length > 0 ? (
          <b>{active.length}</b>
        ) : recent[0]?.error ? (
          <b role="status">!</b>
        ) : null}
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
            <div key={op.id} className="between">
              <button
                onClick={() =>
                  go("/runs?operation=" + encodeURIComponent(op.id))
                }
              >
                {op.action} · {op.reference}
              </button>
              <span style={{ color: op.error ? "var(--red)" : "var(--cyan)" }}>
                {op.state}
              </span>
              {op.active && (
                <button
                  className="danger"
                  disabled={stop.isPending}
                  onClick={() => {
                    if (
                      confirm("Interrupt this operation and wait for cleanup?")
                    )
                      stop.mutate(op.id);
                  }}
                >
                  Cancel
                </button>
              )}
            </div>
          ))}
          {!recent.length && !items.error && <p>No recent operations.</p>}
          <button onClick={() => go("/runs")}>View run history</button>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
