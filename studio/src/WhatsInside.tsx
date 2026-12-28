/** What a source's files are, before anything is downloaded. No source is asked. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import {
  LATER,
  meaning,
  nothing,
  opened,
  rows,
  tiles,
  type Told,
} from "./inside";
import "./WhatsInside.css";

type Props = {
  told: Told;
  title?: string;
  step?: string;
  /** One chart of everything reads every day, not one. */
  compare?: boolean;
};

export default function WhatsInside({
  title = "What’s inside",
  ...props
}: Props) {
  const [open, show] = useState(false);
  return (
    <details className="wi" onToggle={(e) => show(e.currentTarget.open)}>
      <summary>{title}</summary>
      {open && <Body {...props} />}
    </details>
  );
}

function Body({ told, step, compare }: Omit<Props, "title">) {
  const [all, showAll] = useState(false);
  const { about, amounts } = told;
  const main = about.columns.filter((column) => column.main);
  const columns = all || !main.length ? about.columns : main;
  const facts = [
    ["When opened", opened(told)],
    ["Rows", rows(told)],
    ["Columns", about.columns.length || LATER],
    ["Time", /^not /.test(about.unit) ? about.unit : `UTC, ${about.unit}`],
  ];
  return (
    <div className="wi-body">
      <ul className="wi-tiles">
        {tiles(told, step).map(([head, text]) => (
          <li key={head}>
            <strong>{head}</strong>
            <small className="muted">{text}</small>
          </li>
        ))}
      </ul>
      <dl className="wi-facts">
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {!compare && amounts.memory && (
        <p className={amounts.warn ? "wi-says wi-warn" : "wi-says"}>
          {amounts.memory}
        </p>
      )}
      {!!columns.length && (
        <ul className="wi-columns" aria-label="Columns">
          {columns.map((column) => (
            <li key={column.name}>
              <code>{column.name}</code>
              <span className={column.means ? undefined : "muted"}>
                {column.means
                  ? meaning(column.means, column.unit)
                  : nothing(true)}
              </span>
              {column.example && (
                <small className="muted">
                  For example <code>{column.example}</code>
                </small>
              )}
            </li>
          ))}
        </ul>
      )}
      {columns.length < about.columns.length && (
        <button type="button" onClick={() => showAll(true)}>
          Show all {about.columns.length}
        </button>
      )}
      {!!about.traps.length && (
        <>
          <h4>Good to know</h4>
          <ul className="wi-traps">
            {about.traps.map((trap) => (
              <li key={trap}>{trap}</li>
            ))}
          </ul>
        </>
      )}
      <p className="muted">
        <small>
          How we know: {about.how} Looked at on {about.looked}.
        </small>
      </p>
    </div>
  );
}

/** The same for one source on a page; read from Studio only when it is opened. */
export function InsideOf(asked: {
  source: string;
  kind: string;
  type?: string;
  category?: string;
  step?: string;
  base?: string;
  quote?: string;
  files?: number;
  size?: number;
  sets?: number;
}) {
  const [open, show] = useState(false);
  const words = Object.entries(asked).flatMap(([name, value]) =>
    value ? [[name, String(value)]] : [],
  );
  const query = new URLSearchParams(words).toString();
  const told = useQuery({
    queryKey: ["inside", query],
    queryFn: ({ signal }) =>
      api<Told | null>("/get-data/inside?" + query, signal),
    enabled: open,
    staleTime: Infinity,
  });
  return (
    <details className="wi" onToggle={(e) => show(e.currentTarget.open)}>
      <summary>What’s inside</summary>
      {told.error && <p role="alert">{told.error.message}</p>}
      {told.data && <Body told={told.data} step={asked.step} />}
      {told.data === null && (
        <p className="muted">We have not described these files yet.</p>
      )}
    </details>
  );
}
