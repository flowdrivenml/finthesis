/** The person's own cards and notes, and moving everything out and in. */
import { useState, type ChangeEvent, type FormEvent } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api, post } from "../api";
import {
  useChange,
  type Go,
  type Imported,
  type Mine,
  type MyCards as Cards,
  type Note,
  type Notes,
  type Subjects,
} from "./model";
import AnkiPanel from "./AnkiPanel";
import Inbox from "./Inbox";
import StudyForm from "./StudyForm";
import { stateName, t } from "./texts";

const LARGEST = 30 * 1024 * 1024;

export default function MyCards({ go }: { go: Go }) {
  const list = useQuery({
    queryKey: ["practice", "mine"],
    queryFn: ({ signal }) => api<Cards>("/practice/mine", signal),
  });
  const line = useChange<boolean>((on) => ["/practice/paper-line", { on }]);
  return (
    <div className="pr-columns pr-known-columns">
      <Inbox />
      <section className="panel pad stack">
        <h3>{t.newCard}</h3>
        <CardForm />
        <h3>{t.myCards}</h3>
        {list.error && <p role="alert">{list.error.message}</p>}
        {list.data && !list.data.cards.length && <p>{t.noCards}</p>}
        <ul className="pr-cards">
          {list.data?.cards.map((card) => (
            <Own key={card.id} card={card} go={go} />
          ))}
        </ul>
        {list.data && (
          <label className="row">
            <input
              type="checkbox"
              checked={list.data.paper_line}
              onChange={(e) => line.mutate(e.target.checked)}
            />
            {t.paperLineSetting}
          </label>
        )}
      </section>
      <div className="stack">
        <NoteList go={go} />
        <AnkiPanel />
        <Move />
      </div>
    </div>
  );
}

function CardForm({ card, done }: { card?: Mine; done?: () => void }) {
  const [question, setQuestion] = useState(card?.question ?? "");
  const [answer, setAnswer] = useState(card?.answer ?? "");
  const [link, setLink] = useState(card?.link ?? "");
  const [subject, setSubject] = useState(card?.subject ?? "math");
  const client = useQueryClient();
  const subjects = useQuery({
    queryKey: ["practice", "subjects"],
    queryFn: ({ signal }) => api<Subjects>("/practice/subjects", signal),
  });
  const save = useMutation({
    mutationFn: () =>
      card
        ? post("/practice/ideas/" + card.id, {
            question,
            words: answer,
            link,
            subject,
          })
        : post("/practice/mine", { question, answer, link, subject }),
    onSuccess: () => {
      if (done) done();
      else {
        setQuestion("");
        setAnswer("");
        setLink("");
      }
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  return (
    <form
      className="stack"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <label>
        {t.cardQuestion}
        <input
          required
          maxLength={300}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
      </label>
      <label>
        {t.cardAnswer}
        <textarea
          rows={2}
          maxLength={2000}
          value={answer}
          onChange={(e) => setAnswer(e.target.value)}
        />
      </label>
      <div className="row">
        <label>
          {t.subject}
          <select value={subject} onChange={(e) => setSubject(e.target.value)}>
            {subjects.data?.subjects.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label className="pr-grow">
          {t.cardLink}
          <input
            type="url"
            pattern="https?://.*"
            maxLength={500}
            value={link}
            onChange={(e) => setLink(e.target.value)}
          />
        </label>
      </div>
      {save.error && <p role="alert">{save.error.message}</p>}
      <div className="row">
        <button type="submit" disabled={save.isPending}>
          {card ? t.save : t.addCard}
        </button>
        {done && (
          <button type="button" onClick={done}>
            {t.cancel}
          </button>
        )}
      </div>
    </form>
  );
}

function Own({ card, go }: { card: Mine; go: Go }) {
  const [editing, edit] = useState(false);
  const [sure, ask] = useState(false);
  const pause = useChange(() => [
    "/practice/ideas/" + card.id,
    { paused: !card.paused },
  ]);
  const remove = useChange(() => ["/practice/ideas/" + card.id + "/remove"]);
  const takeBack = useChange(() => [
    "/practice/anki/take-back",
    { card: card.card },
  ]);
  if (editing)
    return (
      <li>
        <CardForm card={card} done={() => edit(false)} />
      </li>
    );
  return (
    <li className="stack">
      <div className="between">
        <strong>{card.question || card.name}</strong>
        <span className={"pr-" + card.state}>
          {card.in_anki
            ? t.inAnki
            : card.paused
              ? t.paused
              : stateName[card.state]}
        </span>
      </div>
      <span className="muted pr-text">{card.answer || t.noAnswerYet}</span>
      {card.link && (
        <a href={card.link} target="_blank" rel="noreferrer">
          {t.openLink}
        </a>
      )}
      <div className="row">
        {card.in_anki ? (
          <button onClick={() => takeBack.mutate()}>{t.takeBack}</button>
        ) : (
          <button
            onClick={() => go({ tab: "", card: card.card, from: "mine" })}
          >
            {t.askNow}
          </button>
        )}
        <button onClick={() => edit(true)}>{t.edit}</button>
        <button disabled={pause.isPending} onClick={() => pause.mutate()}>
          {card.paused ? t.resume : t.pause}
        </button>
        <button onClick={() => (sure ? remove.mutate() : ask(true))}>
          {sure ? t.removeCardSure : t.removeCard}
        </button>
      </div>
      {(pause.error || remove.error) && (
        <p role="alert">{(pause.error ?? remove.error)!.message}</p>
      )}
    </li>
  );
}

function NoteList({ go }: { go: Go }) {
  const [search, find] = useState("");
  const [writing, write] = useState(false);
  const list = useQuery({
    queryKey: ["practice", "notes", search],
    queryFn: ({ signal }) =>
      api<Notes>("/practice/notes?" + new URLSearchParams({ search }), signal),
    placeholderData: keepPreviousData,
  });
  return (
    <section className="panel pad stack">
      <h3>{t.notes}</h3>
      <p className="muted pr-text">
        {list.data && t.notesNote(list.data.folder)}
      </p>
      <div className="row">
        <input
          type="search"
          aria-label={t.searchNotes}
          placeholder={t.searchNotes}
          value={search}
          onChange={(e) => find(e.target.value)}
        />
        <button aria-expanded={writing} onClick={() => write(!writing)}>
          {t.newNote}
        </button>
      </div>
      {writing && <NoteForm done={() => write(false)} />}
      {list.error && <p role="alert">{list.error.message}</p>}
      {list.data && !list.data.notes.length && (
        <p>{search ? t.noNoteMatch : t.noNotes}</p>
      )}
      <ul className="pr-cards">
        {list.data?.notes.map((note) => (
          <OneNote key={note.id} note={note} go={go} />
        ))}
      </ul>
    </section>
  );
}

function NoteForm({ note, done }: { note?: Note; done: () => void }) {
  const [text, setText] = useState(note?.text ?? "");
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () =>
      post(
        note
          ? "/practice/notes/" + encodeURIComponent(note.id)
          : "/practice/notes",
        { text },
      ),
    onSuccess: done,
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  return (
    <form
      className="stack"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <label>
        {t.noteText}
        <textarea
          required
          rows={4}
          maxLength={4000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      {save.error && <p role="alert">{save.error.message}</p>}
      <div className="row">
        <button type="submit" disabled={save.isPending}>
          {t.save}
        </button>
        <button type="button" onClick={done}>
          {t.cancel}
        </button>
      </div>
    </form>
  );
}

function OneNote({ note, go }: { note: Note; go: Go }) {
  const [editing, edit] = useState(false);
  const [studying, study] = useState(false);
  const [sure, ask] = useState(false);
  const remove = useChange(() => [
    "/practice/notes/" + encodeURIComponent(note.id) + "/remove",
  ]);
  if (editing)
    return (
      <li>
        <NoteForm note={note} done={() => edit(false)} />
      </li>
    );
  const kind =
    note.source === "paper" || note.source === "article" ? note.source : "page";
  return (
    <li className="stack">
      {note.title && <strong>{note.title}</strong>}
      {note.broken && <p role="alert">{t.noteBroken}</p>}
      <p className="pr-text pr-note">{note.text}</p>
      <span className="muted">
        {note.added}{" "}
        {/^https?:\/\//.test(note.link) && (
          <a href={note.link} target="_blank" rel="noreferrer">
            {t.source}
          </a>
        )}
      </span>
      {!note.broken && (
        <div className="row">
          <button aria-expanded={studying} onClick={() => study(!studying)}>
            {t.toStudy}
          </button>
          <button onClick={() => edit(true)}>{t.edit}</button>
          <button onClick={() => (sure ? remove.mutate() : ask(true))}>
            {sure ? t.noteRemoveSure : t.noteRemove}
          </button>
        </div>
      )}
      {studying && (
        <StudyForm
          piece={{
            text: note.text.slice(0, 1000),
            met_kind: kind,
            met: note.title.slice(0, 200),
            link: /^https?:\/\/\S*$/.test(note.link) ? note.link : "",
          }}
          open={(idea) => go({ tab: "known", idea })}
        />
      )}
      {remove.error && <p role="alert">{remove.error.message}</p>}
    </li>
  );
}

function Move() {
  const client = useQueryClient();
  const take = useMutation({
    mutationFn: async (file: File) => {
      if (file.size > LARGEST) throw new Error(t.tooBig);
      return post<Imported>("/practice/import", { content: await file.text() });
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  return (
    <section className="panel pad stack">
      <h3>{t.move}</h3>
      <p className="muted">{t.moveNote}</p>
      <a className="app-link" href="/api/v1/practice/export" download>
        {t.moveOut}
      </a>
      <label>
        {t.moveIn}
        <input
          type="file"
          accept=".json,application/json"
          onChange={(e: ChangeEvent<HTMLInputElement>) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) take.mutate(file);
          }}
        />
      </label>
      {take.data && (
        <p role="status">
          {t.movedIn(take.data.ideas, take.data.answers, take.data.notes)}
        </p>
      )}
      {take.error && <p role="alert">{take.error.message}</p>}
    </section>
  );
}
