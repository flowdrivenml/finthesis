/** One idea: its state and why, the person's own words, and what they can do. */
import { useState, type FormEvent, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, X } from "lucide-react";
import { api } from "../api";
import {
  useChange,
  type Go,
  type Idea,
  type Ideas,
  type Row,
  type Subjects,
} from "./model";
import { date, metKinds, ratingName, stateName, t, why } from "./texts";

export default function IdeaDetail({
  id,
  go,
  subjects,
}: {
  id: string;
  go: Go;
  subjects: Subjects["subjects"];
}) {
  const found = useQuery({
    queryKey: ["practice", "idea", id],
    queryFn: ({ signal }) =>
      api<Idea>("/practice/ideas/" + encodeURIComponent(id), signal),
    // A merged idea answers with its target: never show that again after an undo.
    gcTime: 0,
  });
  const path = (action = "") =>
    "/practice/ideas/" + encodeURIComponent(found.data?.id ?? id) + action;
  const claim = useChange(() => [path("/claim")]);
  const send = useChange(() => ["/practice/anki/send", { ideas: [id] }]);
  const save = useChange((body: object) => [path(), body]);
  const apply = useChange((body: object) => [path("/use"), body]);
  const merge = useChange(
    (target: string) => [path("/merge"), { target }],
    () => go({ idea: "" }),
  );
  const unmerge = useChange((source: string) => [
    "/practice/ideas/" + encodeURIComponent(source) + "/unmerge",
  ]);
  const remove = useChange(
    () => [path("/remove")],
    () => go({ idea: "" }),
  );
  const [sure, ask] = useState(false);

  if (found.error) return <p role="alert">{found.error.message}</p>;
  const idea = found.data;
  if (!idea) return <p role="status">{t.loading}</p>;
  const error =
    claim.error ??
    save.error ??
    apply.error ??
    merge.error ??
    unmerge.error ??
    remove.error;

  return (
    <article className="panel pad stack pr-idea" aria-label={idea.name}>
      <div>
        <h2>{idea.name}</h2>
        <p className={"pr-" + idea.state}>
          <strong>{stateName[idea.state]}</strong>
        </p>
        <p className="muted">{why(idea)}</p>
        {idea.claimed && <p className="muted">{t.claimed}</p>}
        {!!idea.in_anki && <p className="muted">{t.inAnkiNow(idea.in_anki)}</p>}
      </div>
      <div className="row">
        <button
          className="primary"
          disabled={idea.cards === (idea.in_anki ?? 0)}
          onClick={() => go({ tab: "", of: idea.id, from: "known" })}
        >
          {t.askNow}
        </button>
        {idea.state !== "known" && idea.state !== "used" && !idea.claimed && (
          <button onClick={() => claim.mutate()}>{t.claim}</button>
        )}
        {idea.cards > (idea.in_anki ?? 0) && (
          <button onClick={() => send.mutate()}>{t.ankiSend}</button>
        )}
      </div>
      {error && <p role="alert">{error.message}</p>}

      <Words key={idea.words} idea={idea} save={save.mutate} />

      <Section title={t.met}>
        <p>
          {idea.met_kind && metKinds[idea.met_kind]}
          {idea.met_kind && idea.met && ": "}
          {idea.met}
        </p>
        {idea.link && /^https?:\/\//.test(idea.link) && (
          <a href={idea.link} target="_blank" rel="noreferrer">
            {t.openLink} <ExternalLink aria-hidden />
          </a>
        )}
        <Details
          key={[idea.met_kind, idea.met, idea.link, idea.also].join()}
          idea={idea}
          save={save.mutate}
        />
      </Section>

      <Section title={t.first}>
        {!idea.first.length && <p className="muted">{t.nobody}</p>}
        <div className="row">
          {idea.first.map((other) => (
            <span key={other.id} className="row">
              <button onClick={() => go({ idea: other.id })}>
                {other.name}{" "}
                <span className={"pr-" + other.state}>
                  {stateName[other.state]}
                </span>
              </button>
              <button
                className="icon"
                aria-label={t.takeOut(other.name)}
                onClick={() =>
                  save.mutate({
                    first: idea.first
                      .filter((i) => i.id !== other.id)
                      .map((i) => i.id),
                  })
                }
              >
                <X aria-hidden />
              </button>
            </span>
          ))}
        </div>
        <Picker
          label={t.first}
          not={[idea.id, ...idea.first.map((i) => i.id)]}
          choose={(other) =>
            save.mutate({ first: [...idea.first.map((i) => i.id), other.id] })
          }
          text={(other) => other.name}
        />
      </Section>

      <Section title={t.use}>
        {idea.uses.map((use, index) => (
          <p key={index}>
            <span className="muted">
              {use.kind === "example" ? t.example : t.usedIt} · {date(use.day)}
            </span>
            <br />
            {use.text}
          </p>
        ))}
        <Apply key={idea.uses.length} apply={apply.mutate} />
      </Section>

      {idea.history.length > 0 && (
        <Section title={t.history}>
          <ul className="pr-history">
            {idea.history.map((answer, index) => (
              <li key={index} className="between">
                <span>{date(answer.day)}</span>
                <span>{ratingName[answer.rating]}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <details>
        <summary>{t.merge}</summary>
        <p className="muted">{t.mergeHint}</p>
        <Picker
          label={t.merge}
          not={[idea.id]}
          choose={(other) => merge.mutate(other.id)}
          text={(other) => t.mergeInto(other.name)}
        />
      </details>
      {idea.merged.length > 0 && (
        <Section title={t.merged}>
          {idea.merged.map((other) => (
            <button key={other.id} onClick={() => unmerge.mutate(other.id)}>
              {t.unmerge(other.name)}
            </button>
          ))}
        </Section>
      )}
      {!idea.builtin &&
        (sure ? (
          <div className="row">
            <span>{t.removeSure}</span>
            <button onClick={() => remove.mutate()}>{t.remove}</button>
            <button onClick={() => ask(false)}>{t.cancel}</button>
          </div>
        ) : (
          <div>
            <button onClick={() => ask(true)}>{t.remove}</button>
          </div>
        ))}
      <p className="muted">
        {t.subject}: {subjects.find((s) => s.id === idea.subject)?.name}
      </p>
    </article>
  );
}

const Section = ({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) => (
  <section className="pr-section">
    <h3>{title}</h3>
    {children}
  </section>
);

function Words({ idea, save }: { idea: Idea; save: (body: object) => void }) {
  const [words, write] = useState(idea.words);
  return (
    <form
      className="pr-section"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save({ words });
      }}
    >
      <h3>{t.words}</h3>
      <textarea
        rows={3}
        maxLength={2000}
        aria-label={t.words}
        placeholder={t.wordsHint}
        value={words}
        onChange={(e) => write(e.target.value)}
      />
      {words !== idea.words && (
        <div>
          <button>{t.save}</button>
        </div>
      )}
    </form>
  );
}

function Details({ idea, save }: { idea: Idea; save: (body: object) => void }) {
  const [kind, setKind] = useState(idea.met_kind);
  const [met, setMet] = useState(idea.met);
  const [link, setLink] = useState(idea.link);
  const [also, setAlso] = useState(idea.also.join(", "));
  return (
    <details>
      <summary>{t.metEdit}</summary>
      <form
        className="stack"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          save({
            met_kind: kind,
            met,
            link,
            also: also.split(",").filter((name) => name.trim()),
          });
        }}
      >
        <label>
          {t.metKind}
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as Idea["met_kind"])}
          >
            {Object.entries(metKinds).map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t.metText}
          <input
            maxLength={200}
            value={met}
            onChange={(e) => setMet(e.target.value)}
          />
        </label>
        <label>
          {t.link}
          <input
            type="url"
            pattern="https?://.*"
            maxLength={500}
            value={link}
            onChange={(e) => setLink(e.target.value)}
          />
        </label>
        <label>
          {t.also}
          <input value={also} onChange={(e) => setAlso(e.target.value)} />
        </label>
        <div>
          <button>{t.save}</button>
        </div>
      </form>
    </details>
  );
}

function Apply({ apply }: { apply: (body: object) => void }) {
  const [text, write] = useState("");
  return (
    <div className="stack">
      <textarea
        rows={2}
        maxLength={2000}
        aria-label={t.useText}
        placeholder={t.useText}
        value={text}
        onChange={(e) => write(e.target.value)}
      />
      <div className="row">
        <button
          disabled={!text.trim()}
          onClick={() => apply({ kind: "example", text })}
        >
          {t.example}
        </button>
        <button
          disabled={!text.trim()}
          onClick={() => apply({ kind: "used", text })}
        >
          {t.usedIt}
        </button>
        <span className="muted">{t.useHint}</span>
      </div>
    </div>
  );
}

/** Find one of your ideas by name. It stays quick however many there are. */
function Picker({
  label,
  not,
  choose,
  text,
}: {
  label: string;
  not: string[];
  choose: (row: Row) => void;
  text: (row: Row) => string;
}) {
  const [search, find] = useState("");
  const list = useQuery({
    queryKey: ["practice", "ideas", "pick", search],
    queryFn: ({ signal }) =>
      api<Ideas>("/practice/ideas?" + new URLSearchParams({ search }), signal),
    enabled: !!search.trim(),
  });
  return (
    <div className="stack">
      <input
        type="search"
        aria-label={label + ": " + t.findIdea}
        placeholder={t.findIdea}
        value={search}
        onChange={(e) => find(e.target.value)}
      />
      {search.trim() && (
        <div className="row">
          {list.data?.ideas
            .filter((row) => !not.includes(row.id))
            .slice(0, 8)
            .map((row) => (
              <button
                key={row.id}
                onClick={() => {
                  find("");
                  choose(row);
                }}
              >
                {text(row)}
              </button>
            ))}
        </div>
      )}
    </div>
  );
}
