/** One dataset of My data, in the panel beside the list. */
import { connectPath } from "./connect";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { Line, useDownloads, type Job } from "./downloads";
import FolderPicker from "./FolderPicker";
import {
  amount,
  dates,
  days,
  formats,
  manyDates,
  total,
  type Days,
  type Row,
} from "./myData";
import MyDelete, { type Deleted } from "./MyDelete";
import { displayName, notebookTitle, projectTitle } from "./names";
import { askedWith } from "./order";
import type { Order } from "./OrderPanel";
import { NeedsProgram } from "./StandardFormat";
import type { components } from "./schema";
import MyInside, { useSetDetail, words, type Format } from "./MyInside";

type Schema = components["schemas"];
type About = Schema["MyAbout"];
type Work = Schema["MyWork"];

const about = (bytes: number | null | undefined) =>
  bytes == null
    ? "of unknown size"
    : bytes < 2e6
      ? "under 2 MB"
      : "about " + amount(bytes);

/** What the panel asks about a dataset, and everything that can be started. */
function useSet(row: Row) {
  const client = useQueryClient();
  const key = ["my-data", "about", row.id];
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) =>
      api<About>(
        "/my-data/about?" + new URLSearchParams({ id: row.id }).toString(),
        signal,
      ),
    refetchInterval: (q) =>
      q.state.data?.works.some((work) => work.state === "running")
        ? 1000
        : false,
  });
  // Work that has just ended may have changed the row and its files.
  const works = query.data?.works ?? [];
  const running = works.filter((work) => work.state === "running").length;
  const before = useRef(0);
  useEffect(() => {
    if (running < before.current)
      void client.invalidateQueries({ queryKey: ["my-data"] });
    before.current = running;
  }, [running, client]);
  const act = useMutation({
    mutationFn: ({
      path,
      ...body
    }: {
      path: string;
      [more: string]: unknown;
    }) => post("/my-data/" + path, { id: row.id, ...body }),
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  });
  return {
    query,
    act,
    work: (action: Work["action"]) => works.find((w) => w.action === action),
  };
}
type Set = ReturnType<typeof useSet>;

function Problem({ set, path }: { set: Set; path: string }) {
  return set.act.error && set.act.variables.path === path ? (
    <p role="alert">{set.act.error.message}</p>
  ) : null;
}

/** Notebooks that read this data, when a new run would read other files. */
function Readers({ row }: { row: Row }) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["my-data", "readers", row.id],
    queryFn: ({ signal }) =>
      api<Schema["MyRead"][]>(
        "/my-data/readers?" + new URLSearchParams({ id: row.id }).toString(),
        signal,
      ),
  });
  const choose = useMutation({
    mutationFn: (body: Schema["MyChoice"]) => post("/my-data/readers", body),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["my-data", "readers"] }),
  });
  const add = useMutation({
    mutationFn: (body: Schema["MyAppend"]) =>
      post<Schema["MyAppended"]>("/my-data/notebook", body),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["my-data", "readers"] }),
  });
  if (query.error) return <p role="alert">{query.error.message}</p>;
  const shown = query.data?.filter(
    (read) => !read.needs_cell && (read.different || read.use === "same"),
  );
  const old = query.data?.filter((read) => read.needs_cell) ?? [];
  const added = add.data && (
    <p role="status">
      Added a cell to {notebookTitle(add.data.notebook)}. It gives{" "}
      <code>{add.data.variable}</code>: use that from now on.
    </p>
  );
  const cells = old.length > 0 && (
    <section aria-label="Notebooks that need a new cell">
      <h3>These notebooks need a new cell</h3>
      <p className="muted">
        They do not note which files they read, so they cannot tell you when the
        files change. A new cell at the end does. Your cells stay as they are.
      </p>
      {old.map((read) => (
        <div
          key={read.project + read.notebook + read.dataset}
          className="md-reader"
        >
          <p>
            <strong>{notebookTitle(read.notebook)}</strong>
            <span className="muted"> in {displayName(read.project_name)}</span>
          </p>
          <div className="row">
            <button
              type="button"
              disabled={add.isPending}
              onClick={() =>
                add.mutate({
                  kind: "raw",
                  name: read.dataset ?? "",
                  project: read.project,
                  notebook: read.notebook,
                  editor: "marimo",
                })
              }
            >
              Add the new cell
            </button>
          </div>
          {add.error &&
            add.variables.notebook === read.notebook &&
            add.variables.name === read.dataset && (
              <p role="alert">{add.error.message}</p>
            )}
        </div>
      ))}
    </section>
  );
  if (!shown?.length)
    return (
      <>
        {added}
        {cells}
      </>
    );
  return (
    <>
      {added}
      {cells}
      <section aria-label="Notebooks that read other files now">
        <h3>Same files or new ones</h3>
        {shown.map((read) => {
          const key = read.project + read.notebook + read.id;
          const say = (use: "same" | "new") => () =>
            choose.mutate({
              id: read.id,
              project: read.project,
              notebook: read.notebook,
              use,
            });
          return (
            <div key={key} className="md-reader">
              <p>
                <strong>{notebookTitle(read.notebook)}</strong>
                <span className="muted">
                  {" "}
                  in {displayName(read.project_name)}
                </span>
              </p>
              <p>
                {read.use === "same"
                  ? `Reads the same files as ${read.result ? "the saved result" : "before"}.`
                  : read.different}
              </p>
              {read.lost && <p className="muted">{read.lost}</p>}
              <div className="row">
                {read.use === "new" && (
                  <button
                    type="button"
                    disabled={!!read.lost || choose.isPending}
                    onClick={say("same")}
                  >
                    Same files as before
                  </button>
                )}
                <button
                  type="button"
                  disabled={choose.isPending}
                  onClick={say("new")}
                >
                  Use the new files
                </button>
              </div>
              {choose.error &&
                choose.variables.id === read.id &&
                choose.variables.notebook === read.notebook && (
                  <p role="alert">{choose.error.message}</p>
                )}
            </div>
          );
        })}
        <p className="muted">Run the notebook again after you choose.</p>
      </section>
    </>
  );
}

/** The same data in a Rust program or an SQL query, in a project. */
function UseInCode({
  about,
  workspace,
}: {
  about: About;
  workspace: Workspace;
}) {
  const { projects, navigate } = workspace;
  const asked = new URLSearchParams(location.search).get("use");
  const [language, setLanguage] = useState(asked ?? "");
  const [project, setProject] = useState(
    workspace.project || (projects[0]?.id ?? ""),
  );
  const data = about.standard ?? about.original;
  return (
    <>
      {(["rust", "sql"] as const).map((id) => (
        <button
          key={id}
          type="button"
          aria-expanded={language === id}
          onClick={() => setLanguage(language === id ? "" : id)}
        >
          Use in {id === "rust" ? "Rust" : "SQL"}
        </button>
      ))}
      {(language === "rust" || language === "sql") && (
        <form
          className="row"
          aria-label="Use in a program"
          onSubmit={(e) => {
            e.preventDefault();
            navigate(
              `/projects/${project}?` +
                new URLSearchParams({
                  tab: "code",
                  code: language,
                  data: data ?? "",
                }),
            );
          }}
        >
          {projects.length ? (
            <>
              <label>
                Project{" "}
                <select
                  value={project}
                  onChange={(e) => setProject(e.target.value)}
                >
                  {projects.map((item) => (
                    <option key={item.id} value={item.id}>
                      {projectTitle(item, projects)}
                    </option>
                  ))}
                </select>
              </label>
              <button type="submit" className="primary">
                Continue
              </button>
              <span className="muted">
                It reads the {about.standard ? "Standard format" : "Original"}.
              </span>
            </>
          ) : (
            <span className="muted">
              A program belongs to a project. Create one first.
            </span>
          )}
        </form>
      )}
    </>
  );
}

export function UseInNotebook({
  about,
  workspace,
}: {
  about: About;
  workspace: Workspace;
}) {
  const { projects, navigate } = workspace;
  const client = useQueryClient();
  const [format, setFormat] = useState<Format>(
    about.standard ? "standard" : "original",
  );
  const [project, setProject] = useState(
    workspace.project || (projects[0]?.id ?? ""),
  );
  const [file, setFile] = useState("");
  const [editor, setEditor] = useState<"marimo" | "jupyter">("marimo");
  const notebooks = useQuery({
    queryKey: ["my-data", "notebooks"],
    queryFn: ({ signal }) =>
      api<Schema["MyNotebook"][]>("/my-data/notebooks", signal),
  });
  const add = useMutation({
    mutationFn: () =>
      post<Schema["MyAppended"]>("/my-data/notebook", {
        kind: format === "standard" ? "canonical" : "raw",
        name: about[format],
        project,
        notebook: file,
        editor,
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["projects"] });
      void client.invalidateQueries({ queryKey: ["my-data"] });
    },
  });
  if (!projects.length)
    return (
      <div className="md-form">
        <p>A notebook belongs to a project, and you have none yet.</p>
        <button
          type="button"
          onClick={() => navigate("/projects?new=notebook")}
        >
          Create a project
        </button>
      </div>
    );
  const own = (notebooks.data ?? []).filter((n) => n.project === project);
  const open = own.find((n) => n.file === file)?.open;
  const done = add.data;
  return (
    <form
      className="md-form"
      aria-label="Use in a notebook"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      {about.original && about.standard && (
        <label>
          Format
          <select
            aria-label="Format"
            value={format}
            onChange={(e) => setFormat(e.target.value as Format)}
          >
            <option value="standard">Standard format</option>
            <option value="original">Original</option>
          </select>
        </label>
      )}
      <label>
        Project
        <select
          aria-label="Project"
          value={project}
          onChange={(e) => {
            setProject(e.target.value);
            setFile("");
          }}
        >
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {projectTitle(p, projects)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Notebook
        <select
          aria-label="Notebook"
          value={file}
          onChange={(e) => setFile(e.target.value)}
        >
          <option value="">New notebook</option>
          {own.map((n) => (
            <option key={n.file} value={n.file}>
              {notebookTitle(n.file)}
              {n.open ? " (open)" : ""}
            </option>
          ))}
        </select>
      </label>
      {!file && (
        <label>
          Notebook type
          <select
            aria-label="Notebook type"
            value={editor}
            onChange={(e) => setEditor(e.target.value as typeof editor)}
          >
            <option value="marimo">Marimo</option>
            <option value="jupyter">Jupyter</option>
          </select>
        </label>
      )}
      <p className="muted">
        It reads the {format === "standard" ? "Standard format" : "Original"}.
      </p>
      <button type="submit" disabled={!!open || add.isPending}>
        {file ? "Add to this notebook" : "Create the notebook"}
      </button>
      {open && <p className="muted">Close that notebook first.</p>}
      {add.error && <p role="alert">{add.error.message}</p>}
      {done && (
        <p role="status">
          {done.added
            ? `Added${done.variable ? ` as ${done.variable}` : ""}. `
            : "This notebook already loads it. "}
          <button
            type="button"
            onClick={() =>
              navigate(
                `/notebooks/${add.data ? project : ""}?show=${encodeURIComponent("notebooks/" + done.notebook.replace(/^notebooks\//, ""))}`,
              )
            }
          >
            Open notebook
          </button>
        </p>
      )}
    </form>
  );
}

function Part({
  title,
  warn,
  text,
  children,
}: {
  title: string;
  warn?: boolean;
  text: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <li aria-label={title}>
      <div>
        <strong className={warn ? "md-warn" : undefined}>{title}</strong>
        <span className="muted">{text}</span>
      </div>
      {children}
    </li>
  );
}

/** The download that ended while this was open, for a few seconds. */
function useJustDone(jobs: Job[]) {
  const going = useRef(new Set<string>());
  const [done, say] = useState<Job>();
  useEffect(() => {
    for (const job of jobs) {
      const id = job.id ?? "";
      if (job.state !== "done") going.current.add(id);
      else if (going.current.delete(id)) say(job);
    }
  }, [jobs]);
  useEffect(() => {
    if (!done) return;
    const later = setTimeout(() => say(undefined), 8000);
    return () => clearTimeout(later);
  }, [done]);
  return done;
}

/** The days that are here, those that are not, and what the source has more. */
function WhatYouHave({
  row,
  set,
  about: a,
  free,
  workspace: { navigate },
  order,
}: {
  row: Row;
  set: Set;
  about: About;
  free: number;
  workspace: Workspace;
  order: (order: Order) => void;
}) {
  const client = useQueryClient();
  const { jobs, act: queue } = useDownloads();
  const catalogue = useQuery({
    queryKey: ["get-data"],
    queryFn: ({ signal }) => api<Schema["GetCatalogue"]>("/get-data", signal),
    staleTime: Infinity,
  });
  const every = jobs.filter((job) =>
    job.parts.some((part) => part.dataset === a.original),
  );
  // What is finished is in the dates above already, so it only says so for a moment.
  const mine = every.filter((job) => job.state !== "done");
  const done = useJustDone(every);
  const busy = mine.some((job) =>
    ["queued", "running", "confirm"].includes(job.state ?? ""),
  );
  const look = set.work("look");
  const looking = look?.state === "running";
  const space = `${amount(free)} free.`;
  const get = (runs: Days[], label: string) => (
    <button
      type="button"
      aria-label={label}
      disabled={busy || set.act.isPending}
      onClick={() =>
        set.act.mutate(
          { path: "get", days: runs },
          {
            onSuccess: () =>
              client.invalidateQueries({ queryKey: ["get-data-queue"] }),
          },
        )
      }
    >
      Get
    </button>
  );
  // Days whose size was not seen yet go through the panel, which asks for it.
  // It has no name for prices adjusted for splits, so those keep their own way.
  const panel = !!a.get_data && !!a.original && !a.original.includes("-split-");
  const choose = (more: Partial<Order>) => {
    const { kind, interval } = askedWith(a.get_data);
    order({
      items: [{ dataset: a.original! }],
      kinds: [kind],
      interval,
      ...more,
    });
  };
  const some = (runs: Days[], name: string, label: string) =>
    panel ? (
      <button
        type="button"
        aria-label={label}
        disabled={busy}
        onClick={() => choose({ days: { name, runs } })}
      >
        Get
      </button>
    ) : (
      get(runs, label)
    );
  const last = row.original?.at(-1)?.last;
  const keys = useQuery({
    queryKey: ["connect"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["ConnectPage"]>("/connect", signal),
    enabled: row.source === "alpaca" || row.source === "massive",
  });
  const keyless = keys.data?.sources.some(
    (s) => s.id === row.source && !s.connected,
  );
  return (
    <section aria-label="What you have">
      <h3>What you have</h3>
      <p>
        {row.first && row.last
          ? dates({ first: row.first, last: row.last })
          : "The dates of these files are unknown."}
      </p>
      <ul className="md-parts">
        {row.missing.length > 0 && (
          <Part
            title={`${days(total(row.missing))} missing`}
            warn
            text={`${manyDates(row.missing)}, ${about(a.missing_bytes)}. ${space}`}
          >
            {a.can_get &&
              some(row.missing, "Missing days", "Get the missing days")}
          </Part>
        )}
        {row.nothing.length > 0 && (
          <Part
            title={`${days(total(row.nothing))} without data`}
            text={row.nothing
              .slice(0, 3)
              .map(
                (n) =>
                  `The source had nothing for ${dates(n)} when we asked on ${dates({ first: n.asked, last: n.asked })}.`,
              )
              .join(" ")}
          />
        )}
        {row.deleted.length > 0 && (
          <Part
            title={`${days(total(row.deleted))} deleted by you`}
            text={`${manyDates(row.deleted)}.`}
          >
            {a.can_get &&
              some(row.deleted, "Deleted days", "Get the deleted days again")}
          </Part>
        )}
        {a.can_get && last && (
          <Part
            title="Newer days"
            text={
              looking ? (
                <span role="status">
                  Asking {row.source_name}. You can go on working.
                </span>
              ) : look?.state === "done" ? (
                <span role="status">
                  {look.count
                    ? `${days(look.count)}: ${manyDates(look.days ?? [])}, ${about(look.bytes)}. ${space}`
                    : `Nothing newer. Your last day is ${dates({ first: last, last })}.`}
                </span>
              ) : look?.state === "failed" ? (
                <span role="status">{look.message}</span>
              ) : (
                `Your last day is ${dates({ first: last, last })}.`
              )
            }
          >
            {looking ? (
              <button
                type="button"
                onClick={() => set.act.mutate({ path: "stop", action: "look" })}
              >
                Stop
              </button>
            ) : look?.state === "done" && look.count ? (
              get(look.days ?? [], "Get the newer days")
            ) : (
              <button
                type="button"
                aria-label="Look for newer days"
                onClick={() => set.act.mutate({ path: "work/look" })}
              >
                {look ? "Look again" : "Look"}
              </button>
            )}
          </Part>
        )}
        {a.get_data && (
          <Part
            title="Older days"
            text={
              a.can_get && row.first
                ? `Your first day is ${dates({ first: row.first, last: row.first })}.`
                : a.why
            }
          >
            <button
              type="button"
              onClick={() => {
                const from = new URLSearchParams(a.get_data.split("?")[1]);
                if (panel && a.can_get)
                  choose({
                    first: from.get("from") ?? undefined,
                    last: from.get("to") ?? undefined,
                  });
                else navigate(a.get_data);
              }}
            >
              Choose days
            </button>
          </Part>
        )}
        {keyless && (
          <Part
            title="No key"
            text={`${row.source_name} needs your key before it can be asked.`}
          >
            <button
              type="button"
              onClick={() => navigate(connectPath(row.source))}
            >
              Connect
            </button>
          </Part>
        )}
        {!a.can_get && !a.get_data && (
          <Part title="More days" text={a.why}>
            {a.source_page && (
              <button
                type="button"
                onClick={() => navigate("/data-sources/" + a.source_page)}
              >
                Open {row.source_name}
              </button>
            )}
          </Part>
        )}
      </ul>
      <Problem set={set} path="get" />
      <Problem set={set} path="work/look" />
      <div role="status">
        {done && (
          <p className="md-done">
            Done.{" "}
            {done.notebook && (
              <button
                type="button"
                onClick={() =>
                  navigate(
                    `/notebooks/${done.project}?show=${encodeURIComponent("notebooks/" + done.notebook)}`,
                  )
                }
              >
                Open notebook
              </button>
            )}
          </p>
        )}
      </div>
      {mine.length > 0 && (
        <ul className="gd-jobs">
          {[...mine].reverse().map((job) => (
            <Line
              key={job.id}
              job={job}
              kinds={catalogue.data?.kinds ?? []}
              act={(path) => queue.mutate(job.id + "/" + path)}
              navigate={navigate}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function FormatPart({
  row,
  set,
  about: a,
}: {
  row: Row;
  set: Set;
  about: About;
}) {
  const work = set.work("convert");
  const running = work?.state === "running";
  const [days, setDays] = useState<Days>();
  const named = a.own
    ? "your own files"
    : `${row.source_name} ${row.kind.toLowerCase()}`;
  const title =
    row.format === "none"
      ? "Original only"
      : row.format !== "converted"
        ? formats[row.format]
        : a.original
          ? "Original and Standard format"
          : "Standard format only";
  const left = a.unconverted;
  const whole = left.length
    ? { first: left[0].first, last: left[left.length - 1].last }
    : undefined;
  return (
    <section aria-label="Format">
      <h3>Format</h3>
      <p>{title}</p>
      {row.format === "none" && (
        <p className="muted">This kind of data needs no conversion.</p>
      )}
      {row.format === "partly" && (
        <p className="muted">
          In the Standard format: {manyDates(row.standard ?? [])}. Not yet:{" "}
          {manyDates(left)}.
        </p>
      )}
      {a.made && <Made made={a.made} />}
      {a.made && row.kind === "Trades" && a.original && (
        <p className="muted">
          {row.instrument === "spot"
            ? "“Best match” and the amount paid are only in the Original."
            : "The amount paid is only in the Original."}
        </p>
      )}
      {a.original &&
        row.format !== "none" &&
        row.format !== "converted" &&
        (a.converter === "absent" ? (
          <>
            <p className="muted">
              The converter for {named} isn’t ready yet. You can use the
              original files now.
            </p>
            {a.program && <NeedsProgram />}
          </>
        ) : running ? (
          <div className="row">
            <span role="status">
              Making the Standard format
              {work.total ? `, ${work.done} of ${work.total} files` : ""}…
            </span>
            <button
              type="button"
              onClick={() =>
                set.act.mutate({ path: "stop", action: "convert" })
              }
            >
              Stop
            </button>
          </div>
        ) : (
          <form
            className="md-form"
            aria-label="Make the Standard format"
            onSubmit={(e) => {
              e.preventDefault();
              set.act.mutate({
                path: "work/convert",
                ...(days && { days: [days] }),
              });
            }}
          >
            {!!a.standard_bytes && (
              <p className="muted">
                It needs {about(a.standard_bytes)} more
                {days ? " for all days" : ""}, by our estimate. You have{" "}
                {amount(a.free ?? 0)} free. The Original stays as it is.
              </p>
            )}
            {!!a.standard_bytes && whole && whole.first !== whole.last && (
              <label className="md-check">
                <input
                  type="checkbox"
                  checked={!!days}
                  onChange={(e) =>
                    setDays(e.target.checked ? whole : undefined)
                  }
                />
                Only some days
              </label>
            )}
            {days && whole && (
              <div className="row">
                {(["first", "last"] as const).map((end) => (
                  <input
                    key={end}
                    type="date"
                    required
                    aria-label={end === "first" ? "First day" : "Last day"}
                    min={end === "last" ? days.first : whole.first}
                    max={end === "first" ? days.last : whole.last}
                    value={days[end]}
                    onChange={(e) =>
                      setDays({ ...days, [end]: e.target.value })
                    }
                  />
                ))}
              </div>
            )}
            <button type="submit">Make Standard format</button>
          </form>
        ))}
      {work?.state === "stopped" && row.format !== "converted" && (
        <p role="status">
          Stopped. What is finished is kept, and you can go on later.
        </p>
      )}
      {work?.state === "failed" && <p role="alert">{work.message}</p>}
      <Problem set={set} path="work/convert" />
    </section>
  );
}

/** What was compared, and what was odd in the source's files. */
function Made({ made }: { made: Schema["MyMade"] }) {
  return (
    <>
      <p className="muted">
        {made.rows.toLocaleString("en-GB")} rows from {made.files}{" "}
        {made.files === 1 ? "file" : "files"}. The number of rows and the sums
        are the same as in the Original.
      </p>
      {made.noted > 0 && (
        <details>
          <summary>
            {made.noted === 1
              ? "One thing to know"
              : `${made.noted} things to know`}
          </summary>
          <p className="muted">
            This is how the source sent it. Nothing was changed.
          </p>
          <ul>
            {made.notes.map((note) => (
              <li key={note.day + note.text}>
                {note.day}: {note.text}.
              </li>
            ))}
          </ul>
          {made.noted > made.notes.length && (
            <p className="muted">
              Only the first {made.notes.length} are here.
            </p>
          )}
        </details>
      )}
    </>
  );
}

function useDetail(about: About, format: Format) {
  return useSetDetail(about[format], format);
}

function FilesOf({ about, format }: { about: About; format: Format }) {
  const { data: d, error } = useDetail(about, format);
  if (error) return <p role="alert">{error.message}</p>;
  if (!d) return <p role="status">Reading…</p>;
  return (
    <div className="md-files">
      <h4>{words[format]}</h4>
      <p className="muted">
        Its name in FinThesis is <code>{d.item.name}</code>
      </p>
      <ul>
        {d.versions.map((v) => (
          <li key={v.version}>
            Version {v.version}: {v.files} {v.files === 1 ? "file" : "files"},{" "}
            {v.created_at.slice(0, 10)}
            {v.adapter && `, made by ${v.adapter}`}
            {v.deleted && ". Some of its files were deleted"}
            {!v.deleted &&
              v.state === "missing" &&
              ", some files were not found"}
            {v.state === "changed" && ", some files have changed"}
          </li>
        ))}
      </ul>
    </div>
  );
}

function FilesAndSource({ set, about: a }: { set: Set; about: About }) {
  const [open, show] = useState(false);
  const check = set.work("check");
  return (
    <details className="md-source" onToggle={(e) => show(e.currentTarget.open)}>
      <summary>Files and source</summary>
      {open && (
        <div className="stack">
          <div className="row">
            <button
              type="button"
              onClick={() => set.act.mutate({ path: "folder/open" })}
            >
              Open folder
            </button>
            <button
              type="button"
              disabled={check?.state === "running"}
              onClick={() => set.act.mutate({ path: "work/check" })}
            >
              {check?.state === "running" ? "Checking…" : "Check the files"}
            </button>
          </div>
          <Problem set={set} path="folder/open" />
          <Problem set={set} path="work/check" />
          {check && check.state !== "running" && (
            <p role="status">{check.message}</p>
          )}
          {a.original && <FilesOf about={a} format="original" />}
          {a.standard && <FilesOf about={a} format="standard" />}
        </div>
      )}
    </details>
  );
}

/** Files that are not where they were: look for them, then save the new places. */
function FindFiles({ set }: { set: Set }) {
  const [choosing, choose] = useState(false);
  const work = set.work("find");
  return (
    <section className="md-lost" aria-label="Files not found">
      <strong>Some files are not where they were.</strong>
      {work?.state === "running" ? (
        <div className="row">
          <span role="status">
            Looking. {work.done} of {work.total} found so far.
          </span>
          <button
            type="button"
            onClick={() => set.act.mutate({ path: "stop", action: "find" })}
          >
            Stop
          </button>
        </div>
      ) : choosing ? (
        <FolderPicker
          label="Look in this folder"
          choose={(folder) => {
            choose(false);
            set.act.mutate({ path: "find", folder });
          }}
          cancel={() => choose(false)}
        />
      ) : (
        <>
          {work?.state === "done" && (
            <div role="status">
              <p>
                {work.count
                  ? `${work.count} found${work.lost ? `, ${work.lost} still missing` : ""}. Nothing is moved or copied.`
                  : "None of them is in that folder."}
              </p>
              <ul className="md-paths">
                {(work.found ?? []).slice(0, 10).map((f) => (
                  <li key={f.path}>
                    <code>{f.path}</code>
                  </li>
                ))}
              </ul>
              {!!work.different?.length && (
                <p className="muted">
                  Not accepted, because something else is inside:{" "}
                  {work.different.slice(0, 3).join(", ")}
                </p>
              )}
            </div>
          )}
          {work?.state === "failed" && <p role="alert">{work.message}</p>}
          <div className="row">
            {!!work?.count && work.state === "done" && (
              <button
                type="button"
                className="primary"
                onClick={() => set.act.mutate({ path: "find/save" })}
              >
                Save the new places
              </button>
            )}
            <button type="button" onClick={() => choose(true)}>
              {work ? "Look in another folder" : "Find the files"}
            </button>
          </div>
        </>
      )}
      <Problem set={set} path="find" />
      <Problem set={set} path="find/save" />
    </section>
  );
}

/** Data fetched for a project goes with it, unless the user keeps it. */
function Keep({ about: a }: { about: About }) {
  const client = useQueryClient();
  const keep = useMutation({
    mutationFn: async () => {
      if (a.original)
        await post("/my-data/keep", { kind: "raw", name: a.original });
      if (a.standard)
        await post("/my-data/keep", { kind: "canonical", name: a.standard });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["my-data"] }),
  });
  return (
    <div className="stack">
      <p className="muted">
        It was fetched for a project. If you delete the project, FinThesis asks
        whether to delete this data too.
      </p>
      <button
        type="button"
        disabled={keep.isPending}
        onClick={() => keep.mutate()}
      >
        Keep it
      </button>
      {keep.error && <p role="alert">{keep.error.message}</p>}
    </div>
  );
}

export default function MyDataSet({
  row,
  free,
  workspace,
  order,
  deleted,
}: {
  row: Row;
  free: number;
  workspace: Workspace;
  /** Opens the panel that orders data, in place of this one. */
  order: (order: Order) => void;
  deleted: (results: Deleted[]) => void;
}) {
  const client = useQueryClient();
  const set = useSet(row);
  const [deleting, remove] = useState(false);
  const [using, use] = useState(false);
  const saved =
    set.act.isSuccess && set.act.variables.path === "find/save"
      ? set.act.submittedAt
      : 0;
  useEffect(() => {
    if (saved) void client.invalidateQueries({ queryKey: ["my-data"] });
  }, [saved, client]);
  const a = set.query.data;
  return (
    <>
      <header>
        <h2>{row.kind}</h2>
        <p className="muted">
          {[row.step, row.market, row.source_name].filter(Boolean).join(", ")}
        </p>
      </header>
      {set.query.isPending && <p role="status">Opening…</p>}
      {set.query.error && <p role="alert">{set.query.error.message}</p>}
      {a && (
        <>
          {row.state === "missing" && <FindFiles set={set} />}
          {row.state === "changed" && (
            <p role="alert">
              A file has changed since it was added. Check the files, under
              Files and source.
            </p>
          )}
          <div className="row">
            <button
              type="button"
              className="primary"
              aria-expanded={using}
              onClick={() => use(!using)}
            >
              Use in a notebook
            </button>
            <UseInCode about={a} workspace={workspace} />
            <button
              type="button"
              className="md-danger"
              aria-expanded={deleting}
              onClick={() => remove(!deleting)}
            >
              {a.own ? "Take off the list…" : "Delete…"}
            </button>
          </div>
          {deleting && (
            <MyDelete
              rows={[row]}
              done={(results) => {
                remove(false);
                deleted(results);
              }}
              cancel={() => remove(false)}
            />
          )}
          {using && <UseInNotebook about={a} workspace={workspace} />}
          <WhatYouHave
            row={row}
            set={set}
            about={a}
            free={free}
            workspace={workspace}
            order={order}
          />
          <FormatPart row={row} set={set} about={a} />
          <MyInside
            about={a}
            source={row.source_name}
            work={set.work("count")}
            act={set.act.mutate}
          />
          <Problem set={set} path="work/count" />
          <section aria-label="Used in">
            <h3>Used in</h3>
            <p>
              {row.projects.length
                ? row.projects.map((p, i) => (
                    <span key={p.id}>
                      {i > 0 && ", "}
                      <a
                        href={"/projects/" + p.id}
                        onClick={(e) => {
                          e.preventDefault();
                          workspace.navigate("/projects/" + p.id);
                        }}
                      >
                        {displayName(p.name)}
                      </a>
                    </span>
                  ))
                : "Not used yet"}
            </p>
            {!a.keep && <Keep about={a} />}
          </section>
          <Readers row={row} />
          {a.terms && (
            <p className="muted md-terms">
              {/^https?:/.test(a.terms) ? (
                <a href={a.terms} target="_blank" rel="noreferrer">
                  The rules of {row.source_name}
                </a>
              ) : (
                a.terms
              )}
            </p>
          )}
          <FilesAndSource set={set} about={a} />
        </>
      )}
    </>
  );
}
