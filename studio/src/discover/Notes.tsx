import type { Card } from "./model";

/** What the license column says: a checked note is clearer than GitHub's guess. */
export const licenseOf = (item: Card) =>
  item.notes?.find((note) => note.kind === "license")?.label ??
  item.license ??
  "No license listed";

/** Short on a card; with the reason, date and proof on the project's page. */
export function Notes({
  notes = [],
  full,
}: {
  notes: Card["notes"];
  full?: boolean;
}) {
  if (!notes.length) return null;
  if (!full)
    return (
      <div className="dc-chips">
        {notes.map((note) => (
          <span className="dc-chip dc-warn" key={note.kind} title={note.text}>
            {note.label}
          </span>
        ))}
      </div>
    );
  return (
    <ul className="stack">
      {notes.map((note) => (
        <li key={note.kind}>
          <strong className="dc-warn">{note.label}.</strong> {note.text}{" "}
          <a href={note.url} target="_blank" rel="noreferrer">
            See where we read it
          </a>{" "}
          <span className="muted">Checked {note.checked}.</span>
        </li>
      ))}
    </ul>
  );
}
