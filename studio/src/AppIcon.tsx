import { useState } from "react";
import { iconPath } from "./apps";
import { goalIcon } from "./tools";

/** The app's picture from the backend, else a symbol for its goal. */
export function AppIcon({ id, goal }: { id: string; goal?: string | null }) {
  const [missing, setMissing] = useState(false);
  const Symbol = goalIcon(goal);
  return missing ? (
    <span className={"app-icon app-symbol goal-" + goal} aria-hidden="true">
      <Symbol />
    </span>
  ) : (
    <span className="app-icon" aria-hidden="true">
      {/* An <img> never runs anything inside an SVG. */}
      <img src={iconPath(id)} alt="" onError={() => setMissing(true)} />
    </span>
  );
}
