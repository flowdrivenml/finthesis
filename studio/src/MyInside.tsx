/** What is inside the files that are here: columns, files and a summary. */
import { useEffect, useId, useState } from "react";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api } from "./api";
import { meaning, nothing, readable, size } from "./inside";
import { dates } from "./myData";
import type { components } from "./schema";
import { utc } from "./time";
import "./WhatsInside.css";

type Schema = components["schemas"];
type About = Schema["MyAbout"];
type Work = Schema["MyWork"];
type Column = Schema["MyColumn"];
type Files = Schema["MyFiles"];
export type Format = "original" | "standard";
export const words = { original: "Original", standard: "Standard format" };
const tabs = ["Columns", "Files", "Summary"] as const;
const FEW = 8;

const number = (value: string | number) =>
  BigInt(value).toLocaleString("en-GB");
const many = (value: number, word: string) =>
  `${number(value)} ${word}${value === 1 ? "" : "s"}`;

export function useSetDetail(
  name: string | null | undefined,
  format: Format,
  enabled = true,
) {
  const kind = format === "standard" ? "canonical" : "raw";
  return useQuery({
    queryKey: ["my-data", "dataset", kind, name],
    enabled: enabled && !!name,
    queryFn: ({ signal }) =>
      api<Schema["MyDetail"]>(
        "/my-data/dataset?" + new URLSearchParams({ kind, name: name! }),
        signal,
      ),
  });
}

type Part = {
  about: About;
  format: Format;
  source: string;
  work?: Work;
  act: (body: { path: string; action?: string }) => void;
};

export default function MyInside(props: Omit<Part, "format">) {
  const { about } = props;
  const both = !!about.original && !!about.standard;
  const [picked, pick] = useState<Format>("original");
  const format = both ? picked : about.original ? "original" : "standard";
  const [tab, open] = useState<(typeof tabs)[number]>("Columns");
  const id = useId();
  // What was just counted shows at once, however quick it was.
  const client = useQueryClient();
  const { state, done } = props.work ?? {};
  useEffect(() => {
    if (state) {
      void client.invalidateQueries({ queryKey: ["my-data", "inside"] });
      void client.invalidateQueries({ queryKey: ["my-data", "files"] });
    }
  }, [state, done, client]);
  const Shown = { Columns, Files: FileList, Summary }[tab];
  return (
    <section aria-label="What’s inside" className="mi">
      <div className="between">
        <h3>What’s inside</h3>
        {both && (
          <div className="md-by" role="group" aria-label="Rows of">
            {(["original", "standard"] as const).map((each) => (
              <button
                key={each}
                type="button"
                aria-pressed={format === each}
                onClick={() => pick(each)}
              >
                {words[each]}
              </button>
            ))}
          </div>
        )}
      </div>
      <div
        role="tablist"
        aria-label="What’s inside"
        className="mi-tabs"
        onKeyDown={(e) => {
          const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
          if (!step) return;
          e.preventDefault();
          const at = (tabs.indexOf(tab) + step + tabs.length) % tabs.length;
          open(tabs[at]);
          e.currentTarget
            .querySelectorAll<HTMLElement>("[role=tab]")
            [at].focus();
        }}
      >
        {tabs.map((name) => (
          <button
            key={name}
            id={id + name}
            type="button"
            role="tab"
            aria-selected={tab === name}
            aria-controls={id}
            tabIndex={tab === name ? 0 : -1}
            onClick={() => open(name)}
          >
            {name}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={id}
        aria-labelledby={id + tab}
        className="mi-body"
      >
        <Shown key={format} {...props} format={format} />
      </div>
    </section>
  );
}

const shown = (column: Column, value: string) =>
  column.type.startsWith("timestamp") ? utc(value || null, true) : value;

function Columns({ about, format }: Part) {
  const { data: d, error } = useSetDetail(about[format], format);
  const [all, showAll] = useState(false);
  if (error) return <p role="alert">{error.message}</p>;
  if (!d) return <p role="status">Reading…</p>;
  if (!d.columns.length)
    return <p className="muted">These files cannot be shown here.</p>;
  // Important columns first, so that they are seen without scrolling sideways.
  const order = d.columns
    .map((column, at) => ({ column, at }))
    .sort((a, b) => (a.column.main || 99) - (b.column.main || 99));
  const main = order.filter(({ column }) => column.main).length || FEW;
  const some = all ? order : order.slice(0, main);
  return (
    <>
      <ul className="mi-columns" aria-label="Columns">
        {some.map(({ column, at }) => {
          const value = d.rows.map((row) => row[at]).find(Boolean) ?? "";
          return (
            <li key={at}>
              <code>{column.name}</code>
              <span className={column.means ? undefined : "muted"}>
                {column.means
                  ? meaning(column.means, column.unit)
                  : nothing(column.known)}
              </span>
              <code title={shown(column, value)}>
                {column.unit === "UTC"
                  ? readable(shown(column, value))
                  : shown(column, value)}
              </code>
            </li>
          );
        })}
      </ul>
      {order.length > main && (
        <button type="button" aria-expanded={all} onClick={() => showAll(!all)}>
          {all ? "Show fewer" : `Show all ${order.length}`}
        </button>
      )}
      {!!d.rows.length && (
        <>
          <h4>First rows</h4>
          <div className="md-table" tabIndex={0} aria-label="First rows">
            <table>
              <thead>
                <tr>
                  {some.map(({ column, at }) => (
                    <th key={at} scope="col" title={column.type}>
                      {column.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.rows.slice(0, 8).map((cells, i) => (
                  <tr key={i}>
                    {some.map(({ column, at }) => (
                      <td key={at}>{shown(column, cells[at])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}

/** Counting reads every file once. New downloads do it by themselves. */
function Count({
  work,
  act,
  left,
}: Pick<Part, "work" | "act"> & { left: number }) {
  if (work?.state === "running")
    return (
      <div className="row">
        <span role="status">
          Counting…
          {work.total ? ` ${work.done} of ${many(work.total, "file")}` : ""}
        </span>
        <button
          type="button"
          onClick={() => act({ path: "stop", action: "count" })}
        >
          Stop
        </button>
      </div>
    );
  return (
    <>
      {work?.state === "failed" && <p role="alert">{work.message}</p>}
      {left > 0 && (
        <div className="row">
          <button type="button" onClick={() => act({ path: "work/count" })}>
            Count the rows
          </button>
          <span className="muted">It reads {many(left, "file")} once.</span>
        </div>
      )}
    </>
  );
}

const asked = (about: About, format: Format, more?: object) =>
  new URLSearchParams({
    id: `${format === "standard" ? "canonical" : "raw"}/${about[format]}`,
    format,
    ...more,
  }).toString();

/** While files are counted, what is known grows. */
const often = (work?: Work) => (work?.state === "running" ? 2000 : false);

function useSummary({ about, format, work }: Part) {
  const query = asked(about, format);
  return useQuery({
    queryKey: ["my-data", "inside", query],
    queryFn: ({ signal }) =>
      api<Schema["MyInside"]>("/my-data/inside?" + query, signal),
    refetchInterval: often(work),
  });
}

function FileList(props: Part) {
  const { about, format, work, act } = props;
  const list = useInfiniteQuery({
    queryKey: ["my-data", "files", asked(about, format)],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      api<Files>(
        "/my-data/inside/files?" + asked(about, format, { start: pageParam }),
        signal,
      ),
    getNextPageParam: (page) => page.more ?? undefined,
    refetchInterval: often(work),
  });
  const summary = useSummary(props);
  if (list.error) return <p role="alert">{list.error.message}</p>;
  if (!list.data) return <p role="status">Reading…</p>;
  const files = list.data.pages.flatMap((page) => page.files);
  const total = list.data.pages[0].total;
  const s = summary.data;
  return (
    <>
      <div className="row">
        <button type="button" onClick={() => act({ path: "folder/open" })}>
          Open folder
        </button>
      </div>
      <Count work={work} act={act} left={s ? s.files - s.counted : 0} />
      <ul className="mi-files" aria-label="Files">
        {files.map((file) => (
          <li key={file.path}>
            <code title={file.path}>{file.name}</code>
            {file.problem ? (
              <span className="md-warn">{file.problem}</span>
            ) : (
              <span>
                {[
                  file.first &&
                    dates({ first: file.first, last: file.last ?? file.first }),
                  file.rows != null
                    ? `${number(file.rows)} ${file.rows === "1" ? "row" : "rows"}`
                    : work?.state === "running"
                      ? "counting…"
                      : "rows not counted",
                ]
                  .filter(Boolean)
                  .join(", ")}
              </span>
            )}
            <small className="muted">
              {size(Number(file.bytes))}
              {file.opened != null &&
                `, ${size(Number(file.opened))} when opened`}
              {!!file.names.length &&
                `. Inside: ${file.names.join(", ")}${file.files > file.names.length ? ` and ${number(file.files - file.names.length)} more` : ""}`}
            </small>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <button
          type="button"
          disabled={list.isFetchingNextPage}
          onClick={() => void list.fetchNextPage()}
        >
          Show more, {number(files.length)} of {number(total)}
        </button>
      )}
    </>
  );
}

function Summary(props: Part) {
  const { work, act } = props;
  const { data: s, error } = useSummary(props);
  if (error) return <p role="alert">{error.message}</p>;
  if (!s) return <p role="status">Reading…</p>;
  const part = s.counted < s.files;
  const running = work?.state === "running";
  // A sum over some of the files is called that.
  const sum = (value: string | null | undefined, say: (v: string) => string) =>
    value == null
      ? running
        ? "Counting…"
        : part
          ? "Not counted yet"
          : "Cannot be counted"
      : say(value) +
        (part
          ? ` in ${number(s.counted)} of ${many(s.files, "file")}`
          : s.rowless && say === number
            ? `, without ${many(s.rowless, "file")} that cannot be counted`
            : "");
  const facts: [string, string][] = [
    ["Files", `${number(s.files)}, ${s.package}`],
    ["Size on disk", size(Number(s.bytes))],
    ["When opened", sum(s.opened, (v) => size(Number(v)))],
    ["Rows", sum(s.rows, number)],
  ];
  if (s.missing != null)
    facts.push([
      "Missing inside",
      s.missing ? many(s.missing, "row") : "None. Every row is there",
    ]);
  return (
    <>
      <dl className="wi-facts">
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <Count work={work} act={act} left={s.files - s.counted} />
      {!!s.gaps.length && (
        <div>
          <p>These are not in the files:</p>
          <ul>
            {s.gaps.map((gap) => (
              <li key={gap.first}>
                {utc(gap.first, true)}
                {gap.last !== gap.first && ` to ${utc(gap.last, true)}`} UTC
              </li>
            ))}
          </ul>
        </div>
      )}
      {s.missing_note && <p className="muted">{s.missing_note}</p>}
      <p>
        <strong>Checked: </strong>
        {s.checked_text}
      </p>
      {s.memory && (
        <p className={s.warn ? "wi-says wi-warn" : "wi-says"}>{s.memory}</p>
      )}
      {!!s.traps.length && (
        <details>
          <summary>Good to know</summary>
          <ul className="wi-traps">
            {s.traps.map((trap) => (
              <li key={trap}>{trap}</li>
            ))}
          </ul>
        </details>
      )}
      {s.how && (
        <p className="muted">
          <small>What we know of these files: {s.how}</small>
        </p>
      )}
    </>
  );
}
