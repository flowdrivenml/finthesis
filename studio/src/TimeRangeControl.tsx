import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { CalendarClock, X } from "lucide-react";
import type { Bounds } from "./model";
import { interval, utc } from "./time";

export function TimeRangeControl({
  applied,
  apply,
}: {
  applied: Bounds;
  apply: (next: Bounds) => void;
}) {
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(applied.start ?? "");
  const [end, setEnd] = useState(applied.end ?? "");
  const [clock, setClock] = useState<Bounds["time_field"]>(applied.time_field);
  const [error, setError] = useState("");

  function openDialog() {
    setStart(applied.start ?? "");
    setEnd(applied.end ?? "");
    setClock(applied.time_field);
    setError("");
    setOpen(true);
  }

  const hasRange = Boolean(applied.start || applied.end);

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button type="button" onClick={openDialog}>
          <CalendarClock size={14} />
          Set time range
          {hasRange ? " •" : ""}
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="inspector stack">
          <div className="between">
            <Dialog.Title asChild>
              <h2>Set time range</h2>
            </Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" className="icon" aria-label="Close">
                <X size={16} />
              </button>
            </Dialog.Close>
          </div>
          <p className="muted text-sm">
            Filter previews and research handoffs using exact UTC or Unix
            nanosecond bounds. Start is inclusive; end is exclusive.
          </p>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              try {
                apply({ ...interval(start, end), time_field: clock });
                setError("");
                setOpen(false);
              } catch (err) {
                setError(String(err));
              }
            }}
          >
            <label>
              Clock
              <select
                value={clock}
                onChange={(e) =>
                  setClock(e.target.value as Bounds["time_field"])
                }
              >
                <option value="event_timestamp_ns">Event timestamp</option>
                <option value="system_timestamp_ns">System timestamp</option>
              </select>
            </label>
            <label>
              Start · inclusive (UTC or ns)
              <input
                value={start}
                onChange={(e) => setStart(e.target.value)}
                placeholder="2026-01-01 00:00:00.000000000Z"
              />
            </label>
            <label>
              End · exclusive (UTC or ns)
              <input
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                placeholder="2026-01-02 00:00:00.000000000Z"
              />
            </label>
            {error && <p role="alert">{error}</p>}
            <div className="between">
              <button
                type="button"
                onClick={() => {
                  setStart("");
                  setEnd("");
                  apply({ start: null, end: null, time_field: clock });
                  setError("");
                  setOpen(false);
                }}
              >
                Clear range
              </button>
              <button className="primary">Apply to selection</button>
            </div>
          </form>
          {hasRange && (
            <p className="muted mono text-xs">
              Current: {applied.start ? utc(applied.start) : "Unbounded"} →{" "}
              {applied.end ? utc(applied.end) : "Unbounded"}
            </p>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
