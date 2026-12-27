/** Choose a detail: the common ones, then each exchange's own. */
import { useState } from "react";
import type { Field } from "./instruments";

type Props = {
  label: string;
  fields: Field[];
  exchanges: Record<string, string>;
  /** Ticked details when several can be chosen. */
  ticked?: string[];
  pick: (key: string) => void;
  close: () => void;
};

const MOST = 40;

export default function InstrumentPicker(props: Props) {
  const [find, setFind] = useState("");
  const words = find.toLowerCase();
  const matching = props.fields.filter((field) =>
    field.label.toLowerCase().includes(words),
  );
  const groups = ["", ...Object.keys(props.exchanges)]
    .map((exchange) => ({
      name: exchange
        ? "Only " + props.exchanges[exchange]
        : "Same on every exchange",
      fields: matching.filter((field) => field.exchange === exchange),
    }))
    .filter((group) => group.fields.length);
  return (
    <div
      className="panel pad in-picker"
      role="dialog"
      aria-label={props.label}
      onKeyDown={(e) => e.key === "Escape" && props.close()}
    >
      <div className="between">
        <input
          autoFocus
          type="search"
          aria-label="Find a detail"
          placeholder="Find a detail"
          value={find}
          onChange={(e) => setFind(e.target.value)}
        />
        <button onClick={props.close}>Done</button>
      </div>
      {groups.map((group) => (
        <section key={group.name}>
          <h3>{group.name}</h3>
          <div className="row">
            {group.fields
              .slice(0, group.name.startsWith("Only") ? MOST : 99)
              .map((field) =>
                props.ticked ? (
                  <label key={field.key} className="row in-tick">
                    <input
                      type="checkbox"
                      checked={props.ticked.includes(field.key)}
                      onChange={() => props.pick(field.key)}
                    />
                    {field.label}
                  </label>
                ) : (
                  <button key={field.key} onClick={() => props.pick(field.key)}>
                    {field.label}
                  </button>
                ),
              )}
          </div>
          {group.name.startsWith("Only") && group.fields.length > MOST && (
            <p className="muted">
              {group.fields.length - MOST} more. Type to find them.
            </p>
          )}
        </section>
      ))}
      {!groups.length && <p className="muted">No detail has that name.</p>}
    </div>
  );
}
