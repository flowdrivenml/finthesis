import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SquareTerminal } from "lucide-react";
import { api, post } from "./api";
import type { components } from "./schema";

type Preferences = Required<components["schemas"]["MonitorPreferences"]>;
const fallback: Preferences = {
  monitor: false,
  terminal: "default",
  hold: false,
};
const labels: Record<Preferences["terminal"], string> = {
  default: "System default",
  ghostty: "Ghostty",
  konsole: "Konsole",
};
const path = "/monitor-preferences";

export function useMonitorPreferences(enabled = true) {
  const settings = useQuery({
    queryKey: [path],
    queryFn: ({ signal }) => api<Preferences>(path, signal),
    retry: false,
    refetchOnWindowFocus: false,
    enabled,
  });
  const value = settings.isError ? fallback : (settings.data ?? fallback);
  return {
    value,
    terminal: labels[value.terminal],
    pending: enabled && settings.isFetching,
    error: settings.error,
  };
}

export function MonitorSettings() {
  const client = useQueryClient();
  const settings = useMonitorPreferences();
  const [pending, setPending] = useState<Preferences>();
  const save = useMutation({
    mutationFn: (next: Preferences) => post<Preferences>(path, next),
    onSuccess: (data) => client.setQueryData([path], data),
    onSettled: () => setPending(undefined),
  });
  const busy = settings.pending || !!pending;
  const value = pending ?? settings.value;
  function update(next: Preferences) {
    setPending(next);
    save.mutate(next);
  }
  const error = save.error || settings.error;
  return (
    <section
      className="panel pad monitor-settings"
      aria-label="Native execution monitor"
    >
      <div className="between">
        <h2 className="row">
          <SquareTerminal />
          Native execution monitor
        </h2>
        <span className="muted" role="status">
          {settings.pending
            ? "Loading…"
            : pending
              ? "Saving…"
              : save.isSuccess
                ? "Saved"
                : "Studio preference"}
        </span>
      </div>
      <p className="muted">
        Follow Engine progress in a separate terminal. You can change this
        choice for each run during review.
      </p>
      <div className="row">
        <label className="row">
          <input
            type="checkbox"
            disabled={busy}
            checked={value.monitor}
            onChange={(event) =>
              update({ ...value, monitor: event.target.checked })
            }
          />
          Open by default
        </label>
        <label className="row">
          Preferred terminal
          <select
            disabled={busy}
            value={value.terminal}
            onChange={(event) =>
              update({
                ...value,
                terminal: event.target.value as Preferences["terminal"],
              })
            }
          >
            {Object.entries(labels).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label className="row">
          <input
            type="checkbox"
            disabled={busy}
            checked={value.hold}
            onChange={(event) =>
              update({ ...value, hold: event.target.checked })
            }
          />
          Keep terminal open after completion
        </label>
      </div>
      {error && <p role="alert">{error.message}</p>}
      {settings.error && (
        <button disabled={busy} onClick={() => update(fallback)}>
          Restore monitor defaults
        </button>
      )}
    </section>
  );
}

export function OpenMonitor({ id }: { id: string }) {
  const launch = useMutation({
    mutationFn: () =>
      post<{ opened: boolean }>(
        "/operations/" + encodeURIComponent(id) + "/monitor",
      ),
  });
  return (
    <>
      <button disabled={launch.isPending} onClick={() => launch.mutate()}>
        <SquareTerminal />
        {launch.isPending ? "Opening…" : "Open monitor"}
      </button>
      {launch.error && <span role="alert">{launch.error.message}</span>}
      {launch.isSuccess && (
        <span role="status" className="muted">
          {launch.data.opened
            ? "Monitor requested."
            : "Follow progress in Studio."}
        </span>
      )}
    </>
  );
}
