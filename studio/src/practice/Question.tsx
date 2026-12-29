/** One question. The person answers first; only then is ours shown. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { post } from "../api";
import type { components } from "../schema";
import { Formula } from "./Formula";
import Helper from "./Helper";
import { useChange, type Question as Asked } from "./model";
import { ratingName, t } from "./texts";

export default function Question({
  question,
  place,
  subject,
  rated,
}: {
  question: Asked;
  place: string;
  subject: string;
  rated: () => void;
}) {
  const client = useQueryClient();
  const [text, type] = useState("");
  const [picked, pick] = useState("");
  const [part, open] = useState(-1);
  const [claim, setClaim] = useState(false);
  const [shown, show] = useState<Asked>();
  const current = shown ?? question;
  const { kind, reveal } = current;
  const choosing = kind === "code" || kind === "mistake";
  const response = reveal ? reveal.response : choosing ? picked : text;

  const check = useMutation({
    mutationFn: (gaveUp: boolean) =>
      post<Asked>("/practice/check", {
        card: current.card,
        turn: current.turn,
        response: gaveUp ? "" : choosing ? picked : text,
        gave_up: gaveUp,
        claim,
      } satisfies components["schemas"]["PracticeCheck"]),
    onSuccess: show,
    onError: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  const rate = useChange(
    (rating: components["schemas"]["PracticeRate"]["rating"]) => [
      "/practice/rate",
      { card: current.card, turn: current.turn, rating },
    ],
    rated,
  );

  const ask =
    kind === "word"
      ? current.reverse
        ? t.wordReverse
        : t.wordQuestion
      : current.question || t.ownQuestion(current.name);
  const lines = kind === "code" ? current.options : current.lines;
  const ready = !!(choosing ? picked : text.trim());
  const submit = () => ready && !reveal && check.mutate(false);
  const error = check.error ?? rate.error;

  return (
    <section className="panel pr-question" aria-label={t.title}>
      <div className="between muted">
        <span>
          {subject}
          {current.new && <> · {t.newOne}</>}
        </span>
        <span>{place}</span>
      </div>
      <h2>{ask}</h2>
      {kind === "word" && <p className="pr-word">{current.question}</p>}
      {current.formula && <Formula tex={current.formula} block />}
      {current.parts!.length > 0 && (
        <>
          <div className="row pr-parts" role="group" aria-label={t.formula}>
            {current.parts!.map((each, index) => (
              <button
                key={index}
                aria-label={each.say}
                aria-pressed={part === index}
                onClick={() => open(part === index ? -1 : index)}
              >
                <span aria-hidden="true">
                  <Formula tex={each.tex} />
                </span>
              </button>
            ))}
          </div>
          <p aria-live="polite">
            {part < 0 ? t.stuck : current.parts![part].means}
          </p>
        </>
      )}
      {current.code && <pre className="pr-code">{current.code}</pre>}

      {choosing ? (
        <div className="pr-lines" role="group" aria-label={t.chooseLine}>
          {lines!.map((line, index) => (
            <button
              key={index}
              className={
                "mono" +
                (reveal && reveal.right === index ? " pr-good" : "") +
                (reveal &&
                reveal.response === String(index) &&
                reveal.right !== index
                  ? " pr-bad"
                  : "")
              }
              aria-pressed={response === String(index)}
              disabled={!!reveal}
              onClick={() => pick(String(index))}
            >
              {line}
            </button>
          ))}
        </div>
      ) : reveal ? null : kind === "number" ? (
        <div className="row">
          <input
            aria-label={t.yourAnswer}
            placeholder={t.yourAnswer}
            inputMode="decimal"
            autoComplete="off"
            value={text}
            onChange={(e) => type(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && submit()}
          />
          {current.unit && <span>{current.unit}</span>}
        </div>
      ) : (
        <textarea
          rows={3}
          aria-label={t.yourAnswer}
          placeholder={t.yourWords}
          value={text}
          onChange={(e) => type(e.target.value)}
        />
      )}

      {!reveal && (
        <div className="row">
          <button className="primary" disabled={!ready} onClick={submit}>
            {kind === "number" || choosing ? t.check : t.show}
          </button>
          <button onClick={() => check.mutate(true)}>{t.dontKnow}</button>
          {current.new && (
            <label className="row pr-claim">
              <input
                type="checkbox"
                checked={claim}
                onChange={(e) => setClaim(e.target.checked)}
              />
              {t.claim}
            </label>
          )}
        </div>
      )}
      {error && <p role="alert">{error.message}</p>}

      {reveal && (
        <>
          <div
            className={
              "pr-answer" + (reveal.correct === true ? " pr-good" : "")
            }
            aria-live="polite"
          >
            <h3>
              {reveal.gave_up
                ? t.fine
                : reveal.correct === null
                  ? t.compare
                  : reveal.correct
                    ? t.right
                    : t.wrong}
            </h3>
            {!choosing && reveal.response && (
              <p className="muted">
                {t.youWrote}: {reveal.response}
              </p>
            )}
            {reveal.answer ? (
              <p className={kind === "code" ? "mono" : undefined}>
                {reveal.answer}
              </p>
            ) : (
              kind !== "mistake" && <p>{t.noOwnAnswer}</p>
            )}
            {reveal.more && <p className="muted">{reveal.more}</p>}
            {reveal.source && (
              <p>
                <a href={reveal.source} target="_blank" rel="noreferrer">
                  {t.source}: {reveal.source_name} <ExternalLink aria-hidden />
                </a>
              </p>
            )}
          </div>
          <div className="row" role="group" aria-label={t.how}>
            {reveal.choices.map(({ rating, days }) => (
              <button
                key={rating}
                className={
                  "pr-rate" +
                  (rating === (reveal.choices.length === 1 ? "forgot" : "knew")
                    ? " primary"
                    : "")
                }
                disabled={rate.isPending}
                onClick={() => rate.mutate(rating)}
              >
                <span>{ratingName[rating]}</span>
                <small>{t.returns(days)}</small>
              </button>
            ))}
          </div>
          <Helper
            actions={
              reveal.gave_up
                ? ["explain", "suggest"]
                : ["explain", "comment", "suggest"]
            }
            card={current.card}
            turn={current.turn}
          />
        </>
      )}
    </section>
  );
}
