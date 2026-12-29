/** Anki, for the phone. A card sent there is asked only there. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import {
  useChange,
  type AnkiCards,
  type BroughtBack,
  type Subjects,
} from "./model";
import { kindName, t } from "./texts";

const ADD_ON = "https://ankiweb.net/shared/info/2055492159";

export default function AnkiPanel() {
  const [chosen, choose] = useState<string[]>([]);
  const [own, setOwn] = useState(false);
  const client = useQueryClient();
  const subjects = useQuery({
    queryKey: ["practice", "subjects"],
    queryFn: ({ signal }) => api<Subjects>("/practice/subjects", signal),
  });
  const sent = useQuery({
    queryKey: ["practice", "anki"],
    queryFn: ({ signal }) => api<AnkiCards>("/practice/anki", signal),
  });
  const send = useChange(
    () => ["/practice/anki/send", { subjects: chosen, own }],
    () => {
      choose([]);
      setOwn(false);
    },
  );
  const back = useMutation({
    mutationFn: () => post<BroughtBack>("/practice/anki/bring-back"),
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  const takeBack = useChange((card: string) => [
    "/practice/anki/take-back",
    { card },
  ]);
  const cards = sent.data?.cards ?? [];
  const error = send.error ?? takeBack.error ?? sent.error;
  return (
    <section className="panel pad stack" aria-label={t.anki}>
      <h3>{t.anki}</h3>
      <p className="muted">{t.ankiNote}</p>
      <fieldset className="stack">
        <legend>{t.ankiChoose}</legend>
        {subjects.data?.subjects.map((s) => (
          <label key={s.id} className="row">
            <input
              type="checkbox"
              checked={chosen.includes(s.id)}
              onChange={(e) =>
                choose(
                  e.target.checked
                    ? [...chosen, s.id]
                    : chosen.filter((id) => id !== s.id),
                )
              }
            />
            {s.name}
          </label>
        ))}
        <label className="row">
          <input
            type="checkbox"
            checked={own}
            onChange={(e) => setOwn(e.target.checked)}
          />
          {t.ankiOwn}
        </label>
      </fieldset>
      <button
        disabled={send.isPending || (!chosen.length && !own)}
        onClick={() => send.mutate()}
      >
        {t.ankiSend}
      </button>
      {error && <p role="alert">{error.message}</p>}

      {cards.length > 0 && (
        <>
          <p role="status">{t.inAnkiCount(cards.length)}</p>
          <a className="app-link" href="/api/v1/practice/anki/file" download>
            {t.ankiFile}
          </a>
          <p className="muted">{t.ankiImport}</p>

          <h3>{t.ankiAnswers}</h3>
          <p className="muted">{t.ankiAnswersNote}</p>
          <p>
            <a href={ADD_ON} target="_blank" rel="noreferrer">
              {t.ankiAddOn}
            </a>
          </p>
          <button disabled={back.isPending} onClick={() => back.mutate()}>
            {t.ankiBring}
          </button>
          {back.data && (
            <p role="status">
              {t.ankiBrought(back.data.answers, back.data.missing)}
            </p>
          )}
          {back.error && <p role="alert">{back.error.message}</p>}
          <p className="muted">{t.ankiButtons}</p>

          <details>
            <summary>{t.ankiList}</summary>
            <p className="muted">{t.ankiRemove}</p>
            <button onClick={() => takeBack.mutate("")}>{t.takeAllBack}</button>
            <ul className="pr-cards">
              {cards.map((card) => (
                <li key={card.card} className="between">
                  <span className="pr-text">
                    {card.kind === "word" ? kindName.word : card.name}
                    <small className="pr-asks muted">{card.question}</small>
                  </span>
                  <button onClick={() => takeBack.mutate(card.card)}>
                    {t.takeBack}
                  </button>
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </section>
  );
}
