import { NotebookCover } from "./NotebookCover";
import { matchTopic, topicFor, topicNames, topics, type Topic } from "./topic";

/** `chosen` is the user's own choice. Without one the name decides. */
export function CoverPicker({
  name,
  chosen,
  choose,
  disabled,
}: {
  name: string;
  chosen: Topic | null;
  choose: (topic: Topic | null) => void;
  disabled?: boolean;
}) {
  const current = topicFor(name, chosen);
  return (
    <fieldset className="cover-picker" disabled={disabled}>
      <legend>
        <strong>Cover: {topics[current][0]}</strong>{" "}
        <span className="muted" aria-live="polite">
          {chosen
            ? "chosen by you"
            : matchTopic(name)
              ? "matched to the name"
              : "default until the name matches a topic"}
        </span>
      </legend>
      {chosen && (
        <button type="button" onClick={() => choose(null)}>
          Choose for me
        </button>
      )}
      <div>
        {topicNames.map((topic) => (
          <button
            key={topic}
            type="button"
            className="cover-option"
            aria-pressed={topic === current}
            onClick={() => choose(topic)}
          >
            <NotebookCover topic={topic} seed="topic" />
            <span>{topics[topic][0]}</span>
          </button>
        ))}
      </div>
    </fieldset>
  );
}
