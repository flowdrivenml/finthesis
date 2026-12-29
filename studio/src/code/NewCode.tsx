import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import { DataPicker } from "./DataPicker";
import type { Language, Schema } from "./types";

const buttons: [Language | "notebook", string][] = [
  ["notebook", "Python notebook"],
  ["python", "Python script"],
  ["rust", "Rust"],
  ["sql", "SQL"],
  ["other", "Something else"],
];

/** A new program: a language, a name and the data. It works before it is changed. */
export function NewCode({
  project,
  initial,
  made,
  notebook,
  close,
}: {
  project: string;
  initial: { language?: string | null; data?: string | null };
  made: (id: string) => void;
  notebook: () => void;
  close: () => void;
}) {
  const asked = initial.language as Language;
  const [language, setLanguage] = useState<Language>(
    buttons.some(([id]) => id === asked) ? asked : "rust",
  );
  const [name, setName] = useState("");
  const [data, setData] = useState(initial.data ? [initial.data] : []);
  const [build, setBuild] = useState("");
  const [run, setRun] = useState("");
  const client = useQueryClient();
  const offered = useQuery({
    queryKey: ["programs", "new"],
    queryFn: ({ signal }) => api<Schema["NewCode"]>("/programs/new", signal),
  });
  const need = offered.data?.needs.find((n) => n.language === language);
  const choices = offered.data?.data ?? [];
  const usable = data.filter((id) =>
    choices.some(
      (item) => item.id === id && (language === "other" || item[language]),
    ),
  );
  const create = useMutation({
    mutationFn: () =>
      post<Schema["Made"]>("/projects/" + project + "/programs", {
        language,
        name,
        data: usable,
        build,
        run,
      }),
    async onSuccess(result) {
      await client.invalidateQueries({ queryKey: ["programs", project] });
      void client.invalidateQueries({ queryKey: ["my-data"] });
      made(result.id);
    },
  });
  return (
    <form
      className="panel pad code-new"
      aria-label="New code"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <fieldset>
        <legend>Language</legend>
        <div className="row">
          {buttons.map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={id === language}
              onClick={() => (id === "notebook" ? notebook() : setLanguage(id))}
            >
              {label}
            </button>
          ))}
        </div>
        {need && <p className="muted">{need.note}</p>}
        {!!need?.steps.length && (
          <ol>
            {need.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        )}
      </fieldset>
      <label className="code-field">
        Name
        <input
          value={name}
          maxLength={80}
          required
          placeholder="momentum-fast"
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      {language === "other" && (
        <>
          <label className="code-field">
            Build command, if it needs one
            <input
              className="mono"
              value={build}
              placeholder="go build -o app ."
              onChange={(e) => setBuild(e.target.value)}
            />
          </label>
          <label className="code-field">
            Run command
            <input
              className="mono"
              value={run}
              required
              placeholder="./app"
              onChange={(e) => setRun(e.target.value)}
            />
          </label>
        </>
      )}
      {offered.data && (
        <DataPicker
          data={choices}
          language={language}
          chosen={data}
          choose={setData}
        />
      )}
      {(offered.error || create.error) && (
        <p role="alert">{(offered.error ?? create.error)!.message}</p>
      )}
      <div className="row">
        <button
          type="submit"
          className="primary"
          disabled={
            create.isPending ||
            !need?.ready ||
            (language !== "other" && !usable.length)
          }
        >
          Make it
        </button>
        <button type="button" onClick={close}>
          Cancel
        </button>
        <span className="muted">
          {language === "other"
            ? "You get a folder with finthesis.toml and notes on what your program is given."
            : "You get a small program that already reads this data and runs."}
        </span>
      </div>
    </form>
  );
}
