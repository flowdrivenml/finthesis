import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { useChange, type Go, type Subjects as List } from "./model";
import { kindName, t } from "./texts";

export default function Subjects({ go }: { go: Go }) {
  const [open, show] = useState("");
  const list = useQuery({
    queryKey: ["practice", "subjects"],
    queryFn: ({ signal }) => api<List>("/practice/subjects", signal),
  });
  const turn = useChange(({ id, on }: { id: string; on: boolean }) => [
    "/practice/subjects/" + id,
    { on },
  ]);
  const badge = useChange((on: boolean) => ["/practice/badge", { on }]);
  if (list.error) return <p role="alert">{list.error.message}</p>;
  if (!list.data) return <p role="status">{t.loading}</p>;
  return (
    <section className="panel pad">
      <p>{t.subjectsNote}</p>
      <ul className="pr-subjects">
        {list.data.subjects.map((subject) => {
          const total = subject.known + subject.shaky + subject.new || 1;
          return (
            <li key={subject.id}>
              <div className="between">
                <h3>{subject.name}</h3>
                <div className="pr-bar">
                  <div aria-hidden="true">
                    <span
                      style={{ width: `${(subject.known / total) * 100}%` }}
                    />
                    <span
                      style={{ width: `${(subject.shaky / total) * 100}%` }}
                    />
                  </div>
                  <small className="muted">
                    {t.counts(subject.known, subject.shaky, subject.new)}
                  </small>
                </div>
                <button
                  aria-label={subject.name}
                  aria-pressed={subject.on}
                  onClick={() =>
                    turn.mutate({ id: subject.id, on: !subject.on })
                  }
                >
                  {subject.on ? t.on : t.off}
                </button>
              </div>
              <button
                className="pr-quiet"
                aria-expanded={open === subject.id}
                onClick={() => show(open === subject.id ? "" : subject.id)}
              >
                {t.cards(subject.cards.length)}
              </button>
              {open === subject.id && (
                <ul className="pr-cards">
                  {subject.cards.map((card) => (
                    <li key={card.card} className="between">
                      <span>
                        {/* A word card's name is its answer. */}
                        {card.kind === "word" ? kindName.word : card.name}
                        <span className="muted"> · {kindName[card.kind]}</span>
                        {card.question && (
                          <small className="pr-asks muted">
                            {card.question}
                          </small>
                        )}
                      </span>
                      <button
                        onClick={() =>
                          go({ tab: "", card: card.card, from: "subjects" })
                        }
                      >
                        {t.askNow}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      <label className="row">
        <input
          type="checkbox"
          checked={list.data.badge}
          onChange={(e) => badge.mutate(e.target.checked)}
        />
        {t.badge}
      </label>
      {(turn.error || badge.error) && (
        <p role="alert">{(turn.error ?? badge.error)!.message}</p>
      )}
    </section>
  );
}
