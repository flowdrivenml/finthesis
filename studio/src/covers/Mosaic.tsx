import { NotebookCover } from "./NotebookCover";
import { topicFor, type Topic } from "./topic";
import "./covers.css";

/** Up to three notebook covers standing for a set of notebooks. */
export function Mosaic({
  names,
  chosen,
}: {
  names: string[];
  chosen?: Record<string, Topic>;
}) {
  const shown = names.slice(0, 3);
  if (!shown.length)
    return (
      <span className="mosaic empty" aria-hidden="true">
        No notebooks yet
      </span>
    );
  return (
    <span className={"mosaic count-" + shown.length} aria-hidden="true">
      {shown.map((name) => (
        <NotebookCover
          key={name}
          topic={topicFor(name, chosen?.[name])}
          seed={name}
        />
      ))}
    </span>
  );
}
