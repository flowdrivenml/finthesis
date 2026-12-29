/** "Waiting for you": cards an agent or a model suggested. Only your yes keeps one. */
import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { useChange, type Inbox as Waiting, type Suggested } from "./model";
import { t } from "./texts";

export default function Inbox() {
  const list = useQuery({
    queryKey: ["practice", "inbox"],
    queryFn: ({ signal }) => api<Waiting>("/practice/inbox", signal),
  });
  if (list.error) return <p role="alert">{list.error.message}</p>;
  if (!list.data?.cards.length) return null;
  return (
    <section className="panel pad stack" aria-label={t.waiting}>
      <h3>{t.waiting}</h3>
      <p className="muted">{t.waitingNote}</p>
      <ul className="pr-cards">
        {list.data.cards.map((card) => (
          <One key={card.id} card={card} />
        ))}
      </ul>
    </section>
  );
}

function One({ card }: { card: Suggested }) {
  const [question, setQuestion] = useState(card.question);
  const [answer, setAnswer] = useState(card.answer);
  const keep = useChange(() => [
    `/practice/inbox/${card.id}/keep`,
    { question, answer, subject: card.subject },
  ]);
  const discard = useChange(() => [`/practice/inbox/${card.id}/discard`]);
  return (
    <li>
      <form
        className="stack"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          keep.mutate();
        }}
      >
        <p className="muted">{t.suggestedBy(card.origin)}</p>
        {card.similar && (
          <p className="pr-fading pr-text">{t.similar(card.similar)}</p>
        )}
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
            required
            rows={2}
            maxLength={2000}
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
          />
        </label>
        {card.more && <p className="muted pr-text">{card.more}</p>}
        {(keep.error || discard.error) && (
          <p role="alert">{(keep.error ?? discard.error)!.message}</p>
        )}
        <div className="row">
          <button type="submit" disabled={keep.isPending}>
            {t.keep}
          </button>
          <button type="button" onClick={() => discard.mutate()}>
            {t.discard}
          </button>
        </div>
      </form>
    </li>
  );
}
