import { Cover } from "./Cover";
import { lookFor } from "./look.ts";
import "./covers.css";

/** Up to three notebook covers standing for a set of notebooks. */
export function Mosaic({ names }: { names: string[] }) {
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
        <Cover key={name} look={lookFor(name, null)} />
      ))}
    </span>
  );
}
