import { useEffect, useId, useRef, useState } from "react";
import {
  formatExchange,
  groupCanonicalInstruments,
  type MarketMember,
} from "./marketIdentity";

export function InstrumentPopover({
  label,
  members,
}: {
  label: string;
  members: readonly MarketMember[];
}) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const rootRef = useRef<HTMLSpanElement>(null);
  const popoverId = useId();
  const grouped = groupCanonicalInstruments(members);
  const open = pinned || hovered || focused;

  useEffect(() => {
    if (!pinned) return;
    function onPointerDown(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setPinned(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setPinned(false);
        setHovered(false);
        setFocused(false);
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [pinned]);

  if (!grouped.length) {
    return <span>{label}</span>;
  }

  return (
    <span
      ref={rootRef}
      className="instrument-popover-anchor"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <button
        type="button"
        className="instrument-trigger"
        aria-expanded={open}
        aria-describedby={open ? popoverId : undefined}
        onClick={(e) => {
          e.stopPropagation();
          setPinned((prev) => !prev);
        }}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
      >
        {label}
      </button>
      {open && (
        <div
          id={popoverId}
          role="dialog"
          aria-label="Instruments in dataset"
          className="instrument-popover panel"
          onClick={(e) => e.stopPropagation()}
        >
          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Exchange</th>
                <th>Market</th>
                <th>Data types</th>
              </tr>
            </thead>
            <tbody>
              {grouped.map((inst) => (
                <tr key={inst.key}>
                  <td className="mono">
                    {inst.symbol ?? inst.instrument_id ?? "—"}
                  </td>
                  <td>{formatExchange(inst.exchange)}</td>
                  <td>{inst.market_label}</td>
                  <td>{inst.data_types.join(", ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </span>
  );
}
