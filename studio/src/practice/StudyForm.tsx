/** A chosen piece becomes something to learn, with a first question of the person's. */
import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { Studied, Subjects } from "./model";
import { t } from "./texts";

export type Piece = {
  text: string;
  met_kind: "" | "paper" | "article" | "page";
  met: string;
  link: string;
};

const looksLikeFormula = (text: string) =>
  /\\[A-Za-z]+|[_^]\{|^\$.*\$$/s.test(text.trim());

export default function StudyForm({
  piece,
  open,
}: {
  piece: Piece;
  open: (id: string) => void;
}) {
  const short = piece.text.replace(/\s+/g, " ").trim();
  const [question, setQuestion] = useState(
    looksLikeFormula(short)
      ? t.whatFormula
      : t.whatMeans(short.length > 60 ? short.slice(0, 59) + "…" : short),
  );
  const [words, setWords] = useState("");
  const [subject, setSubject] = useState("math");
  const client = useQueryClient();
  const subjects = useQuery({
    queryKey: ["practice", "subjects"],
    queryFn: ({ signal }) => api<Subjects>("/practice/subjects", signal),
  });
  const study = useMutation({
    mutationFn: () =>
      post<Studied>("/practice/study", {
        ...piece,
        question,
        words,
        subject,
      }),
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  if (study.data)
    return (
      <div className="pr-done">
        <p role="status">
          {study.data.existing ? t.studiedThere(study.data.name) : t.studied}
        </p>
        <button onClick={() => open(study.data.id)}>{t.open}</button>
      </div>
    );
  return (
    <form
      className="stack"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        study.mutate();
      }}
    >
      <label>
        {t.firstQuestion}
        <input
          autoFocus
          required
          maxLength={300}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
      </label>
      <label>
        {t.yourAnswerOptional}
        <textarea
          rows={2}
          maxLength={2000}
          value={words}
          onChange={(e) => setWords(e.target.value)}
        />
      </label>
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
      {study.error && <p role="alert">{study.error.message}</p>}
      <button type="submit" disabled={study.isPending}>
        {t.addStudy}
      </button>
    </form>
  );
}
