import type { Language, Schema } from "./types";

type Choice = Schema["DataChoice"];

const readable = (item: Choice, language: Language) =>
  language === "other" || item[language];

/** Data by its id. What a language cannot read simply is said before it is chosen. */
export function DataPicker({
  data,
  language,
  chosen,
  choose,
}: {
  data: Choice[];
  language: Language;
  chosen: string[];
  choose: (ids: string[]) => void;
}) {
  const unreadable = data.filter((item) => !readable(item, language));
  const why = [...new Set(unreadable.map((item) => item.why))];
  if (!data.length)
    return (
      <p className="muted">
        You have no data yet. Get some, or add your own files, first.
      </p>
    );
  return (
    <fieldset className="code-data">
      <legend>Data it reads</legend>
      <div className="code-list">
        {data.map((item) => (
          <label key={item.id}>
            <input
              type="checkbox"
              checked={chosen.includes(item.id)}
              disabled={!readable(item, language)}
              onChange={(e) =>
                choose(
                  e.target.checked
                    ? [...chosen, item.id]
                    : chosen.filter((id) => id !== item.id),
                )
              }
            />
            <span>
              {item.name}
              <small className="muted">
                {" "}
                · {item.type}
                {!readable(item, language) && " · cannot be read here"}
              </small>
            </span>
          </label>
        ))}
      </div>
      {why.map((text) => (
        <p key={text} className="muted">
          {text}
        </p>
      ))}
    </fieldset>
  );
}
