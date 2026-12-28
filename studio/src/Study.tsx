/** People and books worth studying, each with a reason that can be checked. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowLeft, ExternalLink } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { NewProject } from "./Projects";
import { openReport } from "./report.ts";
import type { components } from "./schema";
import "./Apps.css";
import "./Study.css";

type Schema = components["schemas"];
type Data = Schema["StudyPage"];
type Book = Schema["StudyBook"];
type Person = Schema["StudyPerson"];
type Kind = Schema["StudyNotebook"]["kind"];
type Status = Schema["StudyNote"]["status"];

const tabs = [
  ["people", "People"],
  ["books", "Books"],
  ["how", "How we chose"],
] as const;
const topics = [
  "Testing ideas",
  "How markets work",
  "Algorithmic trading",
  "Machine learning",
  "Options",
  "Risk",
  "Strategies",
];

const external = { target: "_blank", rel: "noreferrer" };
const surname = (name: string) => name.split(" ").slice(-1)[0];
const date = (iso: string) =>
  new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
const stale = (iso: string) =>
  Date.now() - Date.parse(iso) > 365 * 24 * 60 * 60 * 1000;

export default function Study({ projects, navigate }: Workspace) {
  const params = new URLSearchParams(location.search);
  const tab = params.get("tab") ?? "people";
  const topic = params.get("topic") ?? "";
  const chosen = params.get("id") ?? "";
  const go = (changes: Record<string, string>) => {
    const next = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(changes))
      if (value) next.set(key, value);
      else next.delete(key);
    navigate("/study" + (next.size ? "?" + next : ""));
  };
  const [making, make] = useState<Kind>();
  const [following, follow] = useState<string>();
  const study = useQuery({
    queryKey: ["study"],
    queryFn: ({ signal }) => api<Data>("/study", signal),
  });
  const notes = useQuery({
    queryKey: ["study-notes"],
    queryFn: ({ signal }) => api<Schema["StudyNotes"]>("/study/notes", signal),
  });
  const data = study.data;

  const entries: (Book | Person)[] =
    (tab === "books" ? data?.books : data?.people) ?? [];
  const shown = entries.filter((item) => !topic || item.topic === topic);
  const order = (a: Book | Person, b: Book | Person) =>
    "name" in a && "name" in b
      ? surname(a.name).localeCompare(surname(b.name))
      : Number((b as Book).start_here) - Number((a as Book).start_here) ||
        (a as Book).title.localeCompare((b as Book).title);
  const groups = [
    [
      tab === "books"
        ? "Used by at least three universities"
        : "Named by several sources",
      shown.filter((item) => !item.pick).sort(order),
    ],
    ["Our picks", shown.filter((item) => item.pick).sort(order)],
  ] as const;
  const current =
    shown.find((item) => item.id === chosen) ??
    groups[0][1][0] ??
    groups[1][1][0];

  return (
    <div className={"study" + (chosen ? " st-open" : "")}>
      <div>
        <h1>Study</h1>
        <p className="muted">
          Few people, few books. Each one is here for a reason you can check.
        </p>
        {data && (
          <p className="muted" role="status">
            {stale(data.study)
              ? `Checked more than a year ago, on ${date(data.study)}. Links and lists may have changed.`
              : `Last checked on ${date(data.study)}.`}
          </p>
        )}
      </div>
      <div className="st-tabs" role="group" aria-label="View">
        {tabs.map(([id, name]) => (
          <button
            key={id}
            aria-pressed={tab === id}
            onClick={() => go({ tab: id, topic: "", id: "" })}
          >
            {name}
          </button>
        ))}
      </div>
      {[study.error, notes.error].map(
        (error) =>
          error && (
            <p role="alert" key={error.message}>
              {error.message}
            </p>
          ),
      )}
      {data && tab === "how" && <How data={data} full={() => make("study")} />}
      {data && tab !== "how" && (
        <>
          <div className="st-topics" role="group" aria-label="Topic">
            {["", ...topics]
              .filter(
                (name) => !name || entries.some((item) => item.topic === name),
              )
              .map((name) => (
                <button
                  key={name}
                  aria-pressed={topic === name}
                  onClick={() => go({ topic: name, id: "" })}
                >
                  {name || "All"}
                </button>
              ))}
          </div>
          {tab === "books" && (
            <p className="muted">“Start here” is our opinion.</p>
          )}
          <div className="st-columns">
            <div className="st-list">
              {groups.map(
                ([title, items]) =>
                  !!items.length && (
                    <section key={title} aria-label={title}>
                      <h3>{title}</h3>
                      <ul>
                        {items.map((item) => (
                          <li key={item.id}>
                            <button
                              className="st-row"
                              aria-current={current?.id === item.id}
                              onClick={() => go({ id: item.id })}
                            >
                              <span>
                                <strong>
                                  {"name" in item ? item.name : item.title}
                                </strong>
                                <span className="muted">
                                  {"name" in item
                                    ? item.known_for
                                    : item.authors.join(", ")}
                                </span>
                              </span>
                              <span className="st-side muted">
                                {"start_here" in item && item.start_here && (
                                  <span className="st-start">Start here</span>
                                )}
                                {!item.pick &&
                                  ("sources" in item
                                    ? `${item.sources} sources`
                                    : `${item.universities} universities`)}
                              </span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ),
              )}
            </div>
            {current && (
              <article className="st-detail panel pad stack" key={current.id}>
                <button
                  className="st-back quiet"
                  onClick={() => go({ id: "" })}
                >
                  <ArrowLeft /> Back to the list
                </button>
                {"name" in current ? (
                  <PersonDetail
                    person={current}
                    books={data.books}
                    navigate={navigate}
                    open={(id) => go({ tab: "books", topic: "", id })}
                    make={make}
                    follow={follow}
                  />
                ) : (
                  <BookDetail book={current} navigate={navigate} make={make} />
                )}
                {notes.data && (
                  <Notes
                    id={current.id}
                    saved={notes.data.entries?.[current.id]}
                  />
                )}
              </article>
            )}
          </div>
        </>
      )}
      {making && (
        <MakeNotebook
          kind={making}
          projects={projects}
          navigate={navigate}
          close={() => make(undefined)}
        />
      )}
      {following !== undefined && (
        <Follow
          name={following}
          navigate={navigate}
          close={() => follow(undefined)}
        />
      )}
    </div>
  );
}

function Words({ learn, mind }: { learn: string; mind: string }) {
  return (
    <>
      <div>
        <h4 className="st-learn">What to learn</h4>
        <p>{learn}</p>
      </div>
      <div>
        <h4 className="st-mind">Keep in mind</h4>
        <p>{mind}</p>
      </div>
    </>
  );
}

function PersonDetail({
  person,
  books,
  navigate,
  open,
  make,
  follow,
}: {
  person: Person;
  books: Book[];
  navigate: Workspace["navigate"];
  open: (book: string) => void;
  make: (kind: Kind) => void;
  follow: (name: string) => void;
}) {
  const book = books.find((item) => item.id === person.book);
  return (
    <>
      <div>
        <h2>{person.name}</h2>
        <p className="muted">{person.known_for}</p>
      </div>
      <Words learn={person.learn} mind={person.mind} />
      {(!!person.papers.length || book) && (
        <div>
          <h4>Read first</h4>
          <ul className="st-links">
            {person.papers.map((paper) => (
              <li key={paper.title}>
                {paper.local ? (
                  <button
                    className="st-link"
                    onClick={() =>
                      navigate(
                        "/papers?" +
                          new URLSearchParams({ paper: paper.local! }),
                      )
                    }
                  >
                    {paper.title}
                  </button>
                ) : (
                  <a href={paper.url} {...external}>
                    {paper.title} <ExternalLink aria-hidden />
                  </a>
                )}
                <span className="muted">
                  {paper.authors.join(", ")}, {paper.year}
                </span>
              </li>
            ))}
            {book && (
              <li>
                <button className="st-link" onClick={() => open(book.id)}>
                  {book.title} (book)
                </button>
              </li>
            )}
          </ul>
        </div>
      )}
      <div className="row">
        {person.notebook && (
          <button
            className="primary"
            onClick={() => make(person.notebook as Kind)}
          >
            Try it in a notebook
          </button>
        )}
        <button onClick={() => follow(person.name)}>Follow new papers</button>
      </div>
      <div className="st-why">
        <h4>Why this person is here</h4>
        {person.pick && <p>Our pick. {person.pick}</p>}
        <ul>
          {person.awards.map((award) => (
            <li key={award.award + award.year}>
              <a href={award.url} {...external}>
                {award.award} {award.year}, {award.giver}
              </a>
              {award.source_kind !== "award giver" && (
                <span className="muted"> · source: {award.source_kind}</span>
              )}
            </li>
          ))}
          {book && (
            <li>
              <button className="st-link" onClick={() => open(book.id)}>
                Book on this list
              </button>
            </li>
          )}
        </ul>
      </div>
    </>
  );
}

function BookDetail({
  book,
  navigate,
  make,
}: {
  book: Book;
  navigate: Workspace["navigate"];
  make: (kind: Kind) => void;
}) {
  return (
    <>
      <div>
        <h2>{book.title}</h2>
        <p className="muted">
          {book.authors.join(", ")} · {book.year} · {book.level}
          {book.start_here && " · Start here (our opinion)"}
        </p>
      </div>
      <Words learn={book.learn} mind={book.mind} />
      <div className="row">
        {book.notebook && (
          <button
            className="primary"
            onClick={() => make(book.notebook as Kind)}
          >
            Try it in a notebook
          </button>
        )}
        <a
          className="button"
          href={
            "https://search.worldcat.org/search?q=" +
            encodeURIComponent(book.title + " " + book.authors[0])
          }
          {...external}
        >
          Find it in a library <ExternalLink aria-hidden />
        </a>
        {book.repository && (
          <button
            onClick={() =>
              navigate(
                "/projects?" + new URLSearchParams({ link: book.repository }),
              )
            }
          >
            Get the author’s code
          </button>
        )}
      </div>
      <div className="st-why">
        <h4>Why this book is here</h4>
        {book.pick && <p>Our pick. {book.pick}</p>}
        <p className="muted">Universities that count: {book.universities}</p>
        <Courses courses={book.courses} />
        {!!book.not_counted.length && (
          <details>
            <summary>
              Other lists, not counted ({book.not_counted.length})
            </summary>
            <Courses courses={book.not_counted} />
          </details>
        )}
      </div>
    </>
  );
}

function Courses({ courses }: { courses: Schema["StudyCourse"][] }) {
  return (
    <ul>
      {courses.map((course) => (
        <li key={course.url + course.course}>
          <a href={course.url} {...external}>
            {course.university}: {course.course}
          </a>
          {course.year && <span className="muted"> · {course.year}</span>}
          {course.why_not && <span className="muted"> · {course.why_not}</span>}
        </li>
      ))}
    </ul>
  );
}

function Notes({ id, saved }: { id: string; saved?: Schema["StudyNote"] }) {
  const client = useQueryClient();
  const [note, write] = useState(saved?.note ?? "");
  const status = saved?.status ?? "";
  const save = useMutation({
    mutationFn: (change: { note: string; status: Status }) =>
      post("/study/notes", { id, ...change }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["study-notes"] }),
  });
  return (
    <form
      className="st-notes stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate({ note, status });
      }}
    >
      <label>
        My notes (only on this computer)
        <textarea
          rows={3}
          maxLength={2000}
          value={note}
          onChange={(e) => write(e.target.value)}
        />
      </label>
      <div className="row">
        <div className="row" role="group" aria-label="Reading">
          {(
            [
              ["read", "Read"],
              ["reading", "Reading"],
              ["later", "Later"],
            ] as const
          ).map(([value, name]) => (
            <button
              type="button"
              key={value}
              aria-pressed={status === value}
              onClick={() =>
                save.mutate({ note, status: status === value ? "" : value })
              }
            >
              {name}
            </button>
          ))}
        </div>
        <button disabled={save.isPending || note === (saved?.note ?? "")}>
          Save note
        </button>
      </div>
      {save.error && <p role="alert">{save.error.message}</p>}
    </form>
  );
}

function How({ data, full }: { data: Data; full: () => void }) {
  const listed = data.books.filter((book) => !book.pick).length;
  return (
    <div className="st-how panel pad stack">
      <p>
        On {date(data.study)} we recorded {data.lists} university course and
        reading lists and read {data.lists_read} of them, from{" "}
        {data.universities} universities in {data.countries} countries.
      </p>
      <h3>Books</h3>
      <p>
        A book passes when at least three universities use it. A course taught
        by the book’s own author does not count, and two courses at one
        university count once. A list counts only if we found it by searching
        for a course topic. {listed} books pass.
      </p>
      <p>
        Our first draft counted wrongly: some of its links had been found by
        searching for a book’s title, which finds that book by construction, and
        for most of them nobody wrote down how they were found. Those links do
        not count any more. Books that fell short are still shown, under Our
        picks.
      </p>
      <h3>People</h3>
      <p>
        A person needs two independent sources: major awards, or a book that
        passed. A winner’s own page is not a source.
      </p>
      <h3>What is our opinion</h3>
      <p>
        Our picks, “Start here”, “What to learn” and “Keep in mind” are our
        opinion about methods. Nothing here promises that anything makes money.
      </p>
      <h3>What this misses</h3>
      <p>
        Trend following is thin: we found no university course devoted to it.
        Most lists are in English, many courses publish none, and sites that
        refused access were skipped.
      </p>
      <p>
        Nobody paid to be here, and we earn nothing from links. Nobody on this
        page works with FinThesis or recommends it. Is something wrong, or are
        you listed and don’t want to be? Tell us, and we will correct or remove
        it.
      </p>
      <div className="row">
        <button className="primary" onClick={full}>
          See the full study
        </button>
        <button onClick={openReport}>Report a problem</button>
      </div>
    </div>
  );
}

function MakeNotebook({
  kind,
  projects,
  navigate,
  close,
}: {
  kind: Kind;
  projects: Workspace["projects"];
  navigate: Workspace["navigate"];
  close: () => void;
}) {
  const [picked, setProject] = useState("");
  const [editor, setEditor] = useState("marimo");
  const project = picked || projects[0]?.id || "";
  const create = useMutation({
    mutationFn: () =>
      post<Schema["StudyNotebookMade"]>("/study/notebook", {
        kind,
        project,
        editor,
      }),
  });
  const full = kind === "study";
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content className="app-dialog panel pad stack">
          <Dialog.Title asChild>
            <h2>{full ? "See the full study" : "Try it in a notebook"}</h2>
          </Dialog.Title>
          <Dialog.Description className="muted">
            {full
              ? "Your own copy of the study notebook and its files, in a project. Nothing is run."
              : "A new notebook of your own in a project. Nothing is run or downloaded."}
          </Dialog.Description>
          {!projects.length && (
            <>
              <p>Make a project first.</p>
              <NewProject created={setProject} />
            </>
          )}
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <label>
              Project
              <select
                required
                value={project}
                onChange={(e) => setProject(e.target.value)}
              >
                {projects.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {!full && (
              <label>
                Editor
                <select
                  value={editor}
                  onChange={(e) => setEditor(e.target.value)}
                >
                  <option value="marimo">marimo</option>
                  <option value="jupyter">Jupyter</option>
                </select>
              </label>
            )}
            {create.error && <p role="alert">{create.error.message}</p>}
            {create.data?.get_data && (
              <p role="status">
                This notebook needs data you do not have yet.{" "}
                <button
                  type="button"
                  onClick={() => navigate(create.data!.get_data!)}
                >
                  Open Get data
                </button>{" "}
                The choices are filled in; nothing is downloaded until you say
                so.
              </p>
            )}
            {create.data?.notebook ? (
              <p role="status">
                Created {create.data.notebook}.{" "}
                <button
                  type="button"
                  onClick={() =>
                    navigate(
                      `/projects/${project}?file=` +
                        encodeURIComponent(create.data.notebook!),
                    )
                  }
                >
                  Open it
                </button>
              </p>
            ) : (
              <button
                className="primary"
                disabled={create.isPending || !project}
              >
                Create notebook
              </button>
            )}
          </form>
          <Dialog.Close asChild>
            <button>Close</button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Follow({
  name,
  navigate,
  close,
}: {
  name: string;
  navigate: Workspace["navigate"];
  close: () => void;
}) {
  const [author, write] = useState(name);
  const follow = useMutation({
    mutationFn: () =>
      post("/papers/follows", { kind: "author", value: author }),
  });
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content className="app-dialog panel pad stack">
          <Dialog.Title asChild>
            <h2>Follow new papers</h2>
          </Dialog.Title>
          <Dialog.Description className="muted">
            Papers will mark new papers by an author written exactly like this.
            Several people can share a name.
          </Dialog.Description>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              follow.mutate();
            }}
          >
            <label>
              Author to follow
              <input
                required
                maxLength={200}
                value={author}
                onChange={(e) => write(e.target.value)}
              />
            </label>
            {follow.error && <p role="alert">{follow.error.message}</p>}
            {follow.isSuccess ? (
              <p role="status">
                Following {author}.{" "}
                <button
                  type="button"
                  onClick={() => navigate("/papers?tab=following")}
                >
                  Open Papers
                </button>
              </p>
            ) : (
              <button className="primary" disabled={follow.isPending}>
                Follow
              </button>
            )}
          </form>
          <Dialog.Close asChild>
            <button>Close</button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
