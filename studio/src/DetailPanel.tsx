/** Choose details by what they mean: for the table's columns, or for a new filter. */
import { useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Copy, X } from "lucide-react";
import { api } from "./api";
import {
  called,
  searcher,
  type Catalogue,
  type Row,
  type Word,
} from "./instruments";

const OWN_NAMES = "instrument-own-names";
const ALL = "All";
const TECHNICAL = "Technical";

type Props = {
  label: "Choose columns" | "Add a filter";
  catalogue: Catalogue | undefined;
  failed?: string;
  exchanges: Record<string, string>;
  /** The instrument on show, for examples. */
  show: URLSearchParams;
  /** The table's columns, when those are being chosen. */
  columns?: string[];
  change?: (columns: string[]) => void;
  /** Take one detail, when a filter is being added. */
  pick?: (word: Word) => void;
  close: () => void;
  /** Rows to preview, when the page already has them. */
  preview?: Row[];
};

export default function DetailPanel(props: Props) {
  const { catalogue, columns, change } = props;
  const [find, setFind] = useState("");
  const [topic, setTopic] = useState(ALL);
  const [own, setOwn] = useState(() => localStorage.getItem(OWN_NAMES) === "1");
  const [before, setBefore] = useState<{ set: string; columns: string[] }>();
  const [dragged, setDragged] = useState<string | null>(null);
  const [copied, setCopied] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);

  const words = useMemo(() => catalogue?.fields ?? [], [catalogue]);
  const search = useMemo(() => searcher(words), [words]);
  const found = search(find);
  const searching = !!find.trim();
  const count = (name: string) =>
    found.filter((word) =>
      name === ALL ? word.topic !== TECHNICAL : word.topic === name,
    ).length;
  const topics = [ALL, ...(catalogue?.topics ?? [])].filter(
    (name) =>
      name === ALL ||
      words.some((word) => word.topic === name) ||
      name === topic,
  );
  // A search looks everywhere, whichever topic is open.
  const listed = found.filter(
    (word) =>
      (searching && topic === ALL) ||
      (topic === ALL ? word.topic !== TECHNICAL : word.topic === topic),
  );
  const explained = listed.filter((word) => word.topic !== TECHNICAL);
  const technical = Object.keys(props.exchanges).flatMap((exchange) => {
    const fields = listed.filter(
      (word) => word.topic === TECHNICAL && word.exchange === exchange,
    );
    return fields.length ? [{ exchange, fields }] : [];
  });

  const label = (key: string) => called(key, words, props.exchanges);
  const toggle = (key: string) => {
    setBefore(undefined);
    change!(
      columns!.includes(key)
        ? columns!.filter((x) => x !== key)
        : [...columns!, key],
    );
  };
  const move = (key: string, to: number) => {
    const next = columns!.filter((x) => x !== key);
    next.splice(Math.max(0, Math.min(to, next.length)), 0, key);
    change!(next);
  };

  const originals = (word: Word) =>
    own && (
      <div className="in-originals">
        {word.originals.map((original) =>
          original.names.map((name) => (
            <span key={original.exchange + name} className="row">
              <span className="muted">{original.label}</span>
              <code>{name}</code>
              <button
                className="icon"
                aria-label={`Copy ${original.label} name ${name}`}
                onClick={() =>
                  navigator.clipboard
                    .writeText(name)
                    .then(() => setCopied(original.exchange + name))
                }
              >
                <Copy />
              </button>
              {copied === original.exchange + name && (
                <span role="status">Copied</span>
              )}
            </span>
          )),
        )}
      </div>
    );

  const item = (word: Word) => {
    const id = "in-word-" + word.key;
    const text = (
      <span className="in-word-text">
        <strong>{word.label}</strong>
        <span className="muted" id={id}>
          {word.about}
        </span>
      </span>
    );
    const value = (
      <span className="in-word-value">
        <span className="mono">{word.example}</span>
        <span className="muted">{word.coverage}</span>
      </span>
    );
    return (
      <li key={word.key}>
        {columns ? (
          <label className="in-word">
            <input
              type="checkbox"
              aria-label={word.label}
              aria-describedby={id}
              checked={columns.includes(word.key)}
              onChange={() => toggle(word.key)}
            />
            {text}
            {value}
          </label>
        ) : (
          <button
            className="in-word"
            aria-label={word.label}
            aria-describedby={id}
            onClick={() => props.pick!(word)}
          >
            {text}
            {value}
          </button>
        )}
        {originals(word)}
      </li>
    );
  };

  return (
    <dialog
      ref={dialog}
      className="in-panel"
      aria-label={props.label}
      onClose={props.close}
    >
      <div className="in-panel-head">
        <h2>{props.label}</h2>
        <input
          autoFocus
          type="search"
          aria-label="Find a detail"
          placeholder="Try “leverage”, “fees” or “stop order”"
          value={find}
          onChange={(e) => {
            setFind(e.target.value);
            setTopic(ALL);
          }}
        />
        <button className="primary" onClick={() => dialog.current?.close()}>
          {columns ? "Done" : "Cancel"}
        </button>
      </div>
      {columns && catalogue && (
        <div className="row in-sets" role="group" aria-label="Ready-made">
          <span className="muted">Ready-made</span>
          {catalogue.sets.map((set) => {
            const keys = set.keys.filter((key) =>
              words.some((word) => word.key === key),
            );
            return (
              <button
                key={set.name}
                aria-pressed={keys.join() === columns.join()}
                onClick={() => {
                  setBefore({ set: set.name, columns });
                  change!(keys);
                }}
              >
                {set.name}
              </button>
            );
          })}
          {before && (
            <button
              onClick={() => {
                change!(before.columns);
                setBefore(undefined);
              }}
            >
              Undo {before.set}
            </button>
          )}
        </div>
      )}
      {props.failed && <p role="alert">{props.failed}</p>}
      {!catalogue ? (
        !props.failed && <p className="muted">Looking through your lists…</p>
      ) : (
        <div className={"in-panel-body" + (columns ? "" : " in-adding")}>
          <nav aria-label="Topics" className="in-topics">
            {topics.map((name) => (
              <button
                key={name}
                aria-pressed={topic === name}
                onClick={() => setTopic(name)}
              >
                <span>{name}</span>
                <span className="muted">{count(name)}</span>
              </button>
            ))}
          </nav>
          <div className="in-words">
            <ul>{explained.map(item)}</ul>
            {technical.map((group) => (
              <details
                key={group.exchange + String(searching)}
                open={searching}
              >
                <summary>
                  {props.exchanges[group.exchange]}: {group.fields.length}{" "}
                  without an explanation
                </summary>
                {/* Built only when open: an exchange can have hundreds. */}
                <Lazy
                  open={searching}
                  render={() => <ul>{group.fields.map(item)}</ul>}
                />
              </details>
            ))}
            {!listed.length && <p className="pad muted">No detail matches.</p>}
          </div>
          {columns && (
            <section className="in-yours" aria-label="Your columns">
              <h3>Your columns</h3>
              <ol>
                {columns.map((key, index) => (
                  <li
                    key={key}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.setData("text/plain", key);
                      setDragged(key);
                    }}
                    onDragEnd={() => setDragged(null)}
                    onDragOver={(e) => dragged && e.preventDefault()}
                    onDrop={(e) => {
                      e.preventDefault();
                      if (dragged) move(dragged, index);
                    }}
                  >
                    <span>{label(key)}</span>
                    <button
                      className="icon"
                      aria-label={`Move ${label(key)} up`}
                      disabled={!index}
                      onClick={() => move(key, index - 1)}
                    >
                      <ArrowUp />
                    </button>
                    <button
                      className="icon"
                      aria-label={`Move ${label(key)} down`}
                      disabled={index === columns.length - 1}
                      onClick={() => move(key, index + 1)}
                    >
                      <ArrowDown />
                    </button>
                    <button
                      className="icon"
                      aria-label={`Remove column ${label(key)}`}
                      onClick={() => toggle(key)}
                    >
                      <X />
                    </button>
                  </li>
                ))}
              </ol>
              {!columns.length && (
                <p className="muted">Only the instrument’s name.</p>
              )}
            </section>
          )}
        </div>
      )}
      <label
        className="row in-own"
        hidden={!words.some((word) => word.originals.length)}
      >
        <input
          type="checkbox"
          checked={own}
          onChange={(e) => {
            setOwn(e.target.checked);
            localStorage.setItem(OWN_NAMES, e.target.checked ? "1" : "0");
          }}
        />
        Show the exchange’s own names
      </label>
      {columns && (
        <Preview
          columns={columns}
          show={props.show}
          label={label}
          given={props.preview}
        />
      )}
    </dialog>
  );
}

/** Children of a closed section, made the first time it opens. */
function Lazy({
  open,
  render,
}: {
  open: boolean;
  render: () => React.ReactNode;
}) {
  const [seen, setSeen] = useState(open);
  const here = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const section = here.current?.closest("details");
    const watch = () => section?.open && setSeen(true);
    section?.addEventListener("toggle", watch);
    return () => section?.removeEventListener("toggle", watch);
  }, []);
  return <div ref={here}>{seen && render()}</div>;
}

function Preview({
  columns,
  show,
  label,
  given,
}: {
  columns: string[];
  show: URLSearchParams;
  label: (key: string) => string;
  given?: Row[];
}) {
  const params = new URLSearchParams(show);
  for (const key of columns) params.append("column", key);
  const rows = useQuery({
    queryKey: ["instrument-preview", params.toString()],
    queryFn: ({ signal }) =>
      api<Row[]>("/instruments/preview?" + params, signal),
    placeholderData: keepPreviousData,
    enabled: !given,
  });
  return (
    <div className="panel table-wrap in-preview">
      <table aria-label="Preview">
        <thead>
          <tr>
            <th>Preview, with example values</th>
            {columns.map((key) => (
              <th key={key}>{label(key)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {(given ?? rows.data)?.map((row) => (
            <tr key={row.exchange + row.section + row.symbol + row.name}>
              <td>{row.name}</td>
              {columns.map((key) => (
                <td key={key}>{row.shown?.[key] ?? "—"}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
