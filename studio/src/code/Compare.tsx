import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, post } from "../api";
import { took, type Schema } from "./types";

const CELL = `from forge.datastore import save_result
save_result(result, "my-result")`;

const id = (answer: Schema["ResultRef"]) =>
  JSON.stringify([answer.program, answer.number, answer.file]);

function Verdict({ found }: { found: Schema["Compared"] }) {
  const { result, speed } = found;
  return (
    <div className="stack">
      <div className={"code-verdict is-" + result.answer} role="status">
        {found.same_data !== true && <p>{found.data}</p>}
        <h3>{result.headline}</h3>
        {result.reason && <p>{result.reason}</p>}
        {result.clue && <p>{result.clue}</p>}
      </div>
      <p className="muted">
        {found.same_data === true && found.data + " "}
        Tolerance {result.tolerance}.{" "}
        {result.by_position
          ? "Rows were matched by position."
          : result.keys?.length
            ? `Rows were matched by ${result.keys.join(", ")}.`
            : ""}
      </p>
      {result.notes?.map((note) => (
        <p key={note} className="muted">
          {note}
        </p>
      ))}
      {!!result.examples?.length && (
        <div
          className="code-table"
          tabIndex={0}
          role="group"
          aria-label="First differences"
        >
          <table>
            <thead>
              <tr>
                <th>Row</th>
                <th>Column</th>
                <th>First</th>
                <th>Second</th>
              </tr>
            </thead>
            <tbody>
              {result.examples.map((item, i) => (
                <tr key={i}>
                  <td className="mono">{item.row}</td>
                  <td className="mono">{item.column}</td>
                  <td className="mono">{item.first ?? ""}</td>
                  <td className="mono">{item.second ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {speed && (
        <div>
          {speed.timings?.map((t) => (
            <p key={t.title}>
              {t.title}: median {took(t.median)}, from {took(t.low)} to{" "}
              {took(t.high)} ({t.runs} {t.runs === 1 ? "run" : "runs"}).
            </p>
          ))}
          <p>{speed.said}</p>
          <p className="muted">
            Times are of the whole program, starting it included.
          </p>
        </div>
      )}
    </div>
  );
}

/** Two results, matched row by row. Nothing is run to compare them. */
function Panel({ project, close }: { project: string; close: () => void }) {
  const address = "/projects/" + project;
  const answers = useQuery({
    queryKey: ["programs", project, "answers"],
    queryFn: ({ signal }) =>
      api<Schema["Listed"][]>(address + "/answers", signal),
    staleTime: 0,
  });
  const [picked, setPicked] = useState<[string, string]>(["", ""]);
  const listed = answers.data ?? [];
  const two = picked.map((value) =>
    listed.find((item) => id(item.answer) === value),
  );
  const body =
    two[0] && two[1] && two[0] !== two[1]
      ? { first: two[0].answer, second: two[1].answer }
      : undefined;
  const start = useQuery({
    queryKey: ["programs", project, "columns", picked],
    queryFn: () =>
      post<Schema["CompareStart"]>(address + "/compare/columns", body),
    enabled: !!body,
  });
  const [keys, setKeys] = useState<string[]>();
  const [position, setPosition] = useState(false);
  const [tolerance, setTolerance] = useState<string>();
  const compare = useMutation({
    mutationFn: () =>
      post<Schema["Compared"]>(address + "/compare", {
        ...body,
        keys: position ? [] : (keys ?? start.data!.keys),
        by_position: position,
        tolerance: tolerance ?? start.data!.tolerance,
      }),
  });
  const chosenKeys = keys ?? start.data?.keys ?? [];
  const error = answers.error ?? start.error ?? compare.error;
  return (
    <section className="panel pad stack code-panel" aria-label="Same answer?">
      <div className="between">
        <h2>Same answer?</h2>
        <button onClick={close}>Close</button>
      </div>
      <details>
        <summary>Compare with a notebook</summary>
        <p>
          Save its table to a file first, with one cell. Studio never runs your
          notebook for you.
        </p>
        <pre className="code-log" tabIndex={0} aria-label="Cell for a notebook">
          {CELL}
        </pre>
      </details>
      {answers.data && listed.length < 2 && (
        <p>
          Two results are needed: run two programs, or one program and save a
          notebook’s result.
        </p>
      )}
      {(["First", "Second"] as const).map((label, side) => (
        <label key={label} className="code-field">
          {label}
          <select
            aria-label={label}
            value={picked[side]}
            onChange={(event) => {
              const next: [string, string] = [...picked];
              next[side] = event.target.value;
              setPicked(next);
              setKeys(undefined);
              setTolerance(undefined);
              compare.reset();
            }}
          >
            <option value="">Choose a result</option>
            {listed.map((item) => (
              <option key={id(item.answer)} value={id(item.answer)}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
      ))}
      {start.data && body && (
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            compare.mutate();
          }}
        >
          <fieldset className="code-data" disabled={position}>
            <legend>Which columns say which row is which?</legend>
            <div className="row">
              {start.data.both.map((column) => (
                <label key={column}>
                  <input
                    type="checkbox"
                    checked={chosenKeys.includes(column)}
                    onChange={(event) => {
                      compare.reset();
                      setKeys(
                        event.target.checked
                          ? [...chosenKeys, column]
                          : chosenKeys.filter((k) => k !== column),
                      );
                    }}
                  />{" "}
                  {column}
                </label>
              ))}
            </div>
          </fieldset>
          <label>
            <input
              type="checkbox"
              checked={position}
              onChange={(event) => {
                compare.reset();
                setPosition(event.target.checked);
              }}
            />{" "}
            Match rows by position instead: the first with the first
          </label>
          <label className="code-field">
            Numbers may differ by
            <input
              inputMode="decimal"
              value={tolerance ?? start.data.tolerance}
              onChange={(event) => {
                compare.reset();
                setTolerance(event.target.value);
              }}
            />
          </label>
          <div className="row">
            <button className="primary" disabled={compare.isPending}>
              Compare
            </button>
            {compare.isPending && (
              <span role="status">Comparing every row…</span>
            )}
          </div>
        </form>
      )}
      {error && <p role="alert">{error.message}</p>}
      {compare.data && <Verdict found={compare.data} />}
    </section>
  );
}

export function Compare({ project }: { project: string }) {
  const [shown, setShown] = useState(false);
  return shown ? (
    <Panel project={project} close={() => setShown(false)} />
  ) : (
    <div className="row">
      <button onClick={() => setShown(true)}>Same answer? Compare</button>
    </div>
  );
}
