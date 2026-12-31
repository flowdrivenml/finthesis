/** Get data, Standard format: what is ready, what comes, and one trade in both forms. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Workspace } from "./api";
import type { components } from "./schema";
import { NeedsProgram } from "./StandardFormat";
import { useThen } from "./then";
import "./StandardTable.css";

type Table = components["schemas"]["StandardTable"];
type Row = Table["rows"][number];
type Cell = Row["cells"][number];

const words: Record<Cell["state"], { name: string; then: string }> = {
  ready: {
    name: "Ready",
    then: "You get the original and the Standard format together.",
  },
  unchecked: {
    name: "Not checked yet",
    then: "The Standard format is made here too, but it was not yet checked with a real file from this source.",
  },
  program: {
    name: "Needs a small program",
    then: "You can use the original today. The Standard format needs a small program.",
  },
  next: {
    name: "Next",
    then: "You can use the original today. This one comes next.",
  },
  planned: {
    name: "Planned",
    then: "You can use the original today. The Standard format comes later.",
  },
  none: { name: "Not offered", then: "" },
};
const shows: Record<string, Cell["state"][] | null> = {
  All: null,
  Ready: ["ready"],
  Planned: ["next", "planned"],
};
const LATER = "Checked when we build it";

export function useStandard() {
  return useQuery({
    queryKey: ["standard-format"],
    queryFn: ({ signal }) => api<Table>("/get-data/standard", signal),
  });
}

export default function StandardTable({ navigate }: Workspace) {
  const table = useStandard();
  const [show, setShow] = useState("All");
  const [at, setAt] = useState("");
  if (table.error) return <p role="alert">{table.error.message}</p>;
  if (!table.data) return <p role="status">Opening the Standard format…</p>;
  const { sources, rows, examples, formats } = table.data;
  const boxes = rows.flatMap((row) =>
    row.cells.map((cell) => ({ row, cell, id: `${row.id}/${cell.source}` })),
  );
  const chosen = boxes.find((box) => box.id === at) ?? boxes[0];
  return (
    <div className="st">
      <header className="st-head">
        <div>
          <h2>Write your code once, use it with every source</h2>
          <p className="muted">
            Every source sends its data in its own way. For trading programs,
            FinThesis can turn it into the same columns.
          </p>
        </div>
        <div className="row" role="group" aria-label="Show">
          {Object.keys(shows).map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={show === name}
              onClick={() => setShow(name)}
            >
              {name}
            </button>
          ))}
        </div>
      </header>
      <div className="st-main">
        <section
          className="panel st-scroll"
          aria-label="What is ready"
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <td />
                {sources.map((source) => (
                  <th key={source.id} scope="col">
                    {source.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <th scope="row">{row.name}</th>
                  {row.cells.map((cell, index) => {
                    const id = `${row.id}/${cell.source}`;
                    const hidden =
                      shows[show] && !shows[show].includes(cell.state);
                    const { name } = words[cell.state];
                    return (
                      <td key={cell.source}>
                        <button
                          type="button"
                          data-state={hidden ? "hidden" : cell.state}
                          aria-pressed={id === chosen?.id}
                          aria-label={`${row.name}, ${sources[index].name}: ${name}`}
                          onClick={() => setAt(id)}
                        >
                          {hidden ? "" : cell.state === "none" ? "–" : name}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        {chosen && (
          <Chosen
            key={chosen.id}
            row={chosen.row}
            cell={chosen.cell}
            source={
              sources.find((one) => one.id === chosen.cell.source)?.name ?? ""
            }
            navigate={navigate}
          />
        )}
      </div>
      <OneTrade examples={examples} />
      <details className="panel st-formats">
        <summary>All formats and their columns</summary>
        {formats.map((format) => (
          <section key={format.id} aria-label={format.name}>
            <h3>{format.name}</h3>
            {format.draft && (
              <p className="muted">A draft. It can still change.</p>
            )}
            <div
              className="st-scroll"
              tabIndex={0}
              role="group"
              aria-label={`Columns of ${format.name}`}
            >
              <table>
                <thead>
                  <tr>
                    <th scope="col">Column</th>
                    <th scope="col">What it means</th>
                    <th scope="col">What it holds</th>
                  </tr>
                </thead>
                <tbody>
                  {format.columns.map((column) => (
                    <tr key={column.name}>
                      <th scope="row">
                        <code>{column.name}</code>
                      </th>
                      <td>{column.means}</td>
                      <td>
                        {column.values.length
                          ? column.values.join(", ")
                          : column.type}
                        {column.optional && ". Can be empty"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ))}
      </details>
    </div>
  );
}

function Chosen({
  row,
  cell,
  source,
  navigate,
}: {
  row: Row;
  cell: Cell;
  source: string;
  navigate: Workspace["navigate"];
}) {
  const [, remember] = useThen();
  const { name, then } = words[cell.state];
  const made = cell.state === "ready" || cell.state === "unchecked";
  const said = (value: boolean | null | undefined) =>
    value == null ? LATER : value ? "Yes" : "No, the source doesn’t say";
  return (
    <section className="panel st-chosen" aria-label="Chosen" aria-live="polite">
      <div>
        <h2>
          {row.name} from {source}
        </h2>
        <p data-state={cell.state}>{name}</p>
      </div>
      {cell.state === "none" ? (
        <p>{source} does not offer this, so there is nothing to convert.</p>
      ) : (
        <>
          <p>
            {row.about} {then}
          </p>
          <dl>
            <div>
              <dt>Time it happened</dt>
              <dd>{said(cell.event_time)}</dd>
            </div>
            <div>
              <dt>Time it reached you</dt>
              <dd>{said(cell.receive_time)}</dd>
            </div>
            {cell.checked && (
              <div>
                <dt>Checked with a real file</dt>
                <dd>{cell.checked}</dd>
              </div>
            )}
          </dl>
          {cell.receive_time === false && (
            <p className="muted">
              A test can look better than real trading, because you see the data
              too early.
            </p>
          )}
          {cell.state === "program" && <NeedsProgram />}
          <div className="row">
            <button
              type="button"
              className={made ? "primary" : undefined}
              onClick={() => {
                remember({ format: made ? "standard" : "original" });
                navigate(cell.path);
              }}
            >
              {made ? "Get this data" : "Get the original"}
            </button>
          </div>
        </>
      )}
    </section>
  );
}

function OneTrade({ examples }: { examples: Table["examples"] }) {
  const [form, setForm] = useState<"original" | "standard">("original");
  return (
    <section className="panel st-trade" aria-label="One trade, two sources">
      <div className="between">
        <div>
          <h2>One trade, two sources</h2>
          <p className="muted">An example. This trade is invented.</p>
        </div>
        <div className="row" role="group" aria-label="Form">
          {(["original", "standard"] as const).map((each) => (
            <button
              key={each}
              type="button"
              aria-pressed={form === each}
              onClick={() => setForm(each)}
            >
              {each === "original" ? "Original" : "Standard format"}
            </button>
          ))}
        </div>
      </div>
      <div className="st-pair">
        {examples.map((one) => (
          <div key={one.source}>
            <h3>{one.source_name}</h3>
            <dl>
              {one[form].map(([column, value]) => (
                <div key={column}>
                  <dt>{column}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </div>
      <p aria-live="polite">
        {form === "original"
          ? "Different names, different times, and two ways to say “sell”. Binance’s “true” means that the seller started the trade."
          : "Now both have the same columns. Code for one also works for the other."}
      </p>
    </section>
  );
}
