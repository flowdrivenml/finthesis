/** What I know: every idea, its state, and why it has that state. */
import { useState, type FormEvent } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api, post } from "../api";
import IdeaDetail from "./IdeaDetail";
import { type Go, type Ideas, type State, type Subjects } from "./model";
import { stateName, t } from "./texts";

const states = ["fading", "learning", "known", "used", "met"] as const;
const PAGE = 200;

export default function Known({ go, chosen }: { go: Go; chosen: string }) {
  const [search, find] = useState("");
  const [state, filter] = useState<State | "">("");
  const [subject, narrow] = useState("");
  const [offset, turn] = useState(0);
  const [adding, add] = useState(false);
  const [note, say] = useState("");
  const query = new URLSearchParams({
    search,
    subject,
    offset: String(offset),
    ...(state && { state }),
  });
  const list = useQuery({
    queryKey: ["practice", "ideas", query.toString()],
    queryFn: ({ signal }) => api<Ideas>("/practice/ideas?" + query, signal),
    placeholderData: keepPreviousData,
  });
  const subjects = useQuery({
    queryKey: ["practice", "subjects"],
    queryFn: ({ signal }) => api<Subjects>("/practice/subjects", signal),
  });
  const data = list.data;
  const all = data ? states.reduce((sum, s) => sum + data.counts[s], 0) : 0;
  const current = chosen || data?.ideas[0]?.id || "";

  return (
    <div className="pr-columns pr-known-columns">
      <section className="panel pad stack">
        <div className="row" role="group" aria-label={t.show_}>
          <button
            aria-pressed={!state}
            onClick={() => {
              filter("");
              turn(0);
            }}
          >
            {t.all} {all}
          </button>
          {states.map((name) => (
            <button
              key={name}
              aria-pressed={state === name}
              onClick={() => {
                filter(name);
                turn(0);
              }}
            >
              {stateName[name]} {data?.counts[name] ?? 0}
            </button>
          ))}
        </div>
        <div className="row">
          <input
            type="search"
            aria-label={t.search}
            placeholder={t.search}
            value={search}
            onChange={(e) => {
              find(e.target.value);
              turn(0);
            }}
          />
          <select
            aria-label={t.subject}
            value={subject}
            onChange={(e) => {
              narrow(e.target.value);
              turn(0);
            }}
          >
            <option value="">{t.anySubject}</option>
            {subjects.data?.subjects.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <button onClick={() => add(!adding)} aria-expanded={adding}>
            {t.addIdea}
          </button>
        </div>
        {adding && (
          <AddIdea
            subjects={subjects.data?.subjects ?? []}
            done={(id) => {
              add(false);
              say(t.added);
              if (id) go({ idea: id });
            }}
          />
        )}
        <p role="status" className="muted">
          {note}
        </p>
        {list.error && <p role="alert">{list.error.message}</p>}
        {data && !data.total && (
          <p>{search || state || subject ? t.noMatch : t.emptyMap}</p>
        )}
        <ul className="pr-ideas">
          {data?.ideas.map((idea) => (
            <li key={idea.id}>
              <button
                aria-pressed={idea.id === current}
                onClick={() => go({ idea: idea.id })}
              >
                <strong>{idea.name}</strong>
                <span className={"pr-" + idea.state}>
                  {stateName[idea.state]}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {data && data.total > PAGE && (
          <div className="between">
            <button
              disabled={!offset}
              onClick={() => turn(Math.max(0, offset - PAGE))}
            >
              {t.previous}
            </button>
            <span className="muted">
              {t.shown(offset + 1, offset + data.ideas.length, data.total)}
            </span>
            <button
              disabled={offset + PAGE >= data.total}
              onClick={() => turn(offset + PAGE)}
            >
              {t.next}
            </button>
          </div>
        )}
      </section>
      {current && (
        <IdeaDetail
          key={current}
          id={current}
          go={go}
          subjects={subjects.data?.subjects ?? []}
        />
      )}
    </div>
  );
}

function AddIdea({
  subjects,
  done,
}: {
  subjects: Subjects["subjects"];
  done: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("math");
  const [words, setWords] = useState("");
  const [question, setQuestion] = useState("");
  const client = useQueryClient();
  const add = useMutation({
    mutationFn: () =>
      post<{ id: string }>("/practice/ideas", {
        name,
        subject,
        words,
        question,
      }),
    onSuccess: ({ id }) => done(id),
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  return (
    <form
      className="stack"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <label>
        {t.name}
        <input
          required
          maxLength={80}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label>
        {t.subject}
        <select value={subject} onChange={(e) => setSubject(e.target.value)}>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        {t.words}
        <textarea
          rows={2}
          maxLength={2000}
          placeholder={t.wordsHint}
          value={words}
          onChange={(e) => setWords(e.target.value)}
        />
      </label>
      <label>
        {t.ownQuestionLabel}
        <input
          maxLength={300}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
      </label>
      <button className="primary">{t.add}</button>
      {add.error && <p role="alert">{add.error.message}</p>}
    </form>
  );
}
