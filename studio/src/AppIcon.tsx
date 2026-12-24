import { useState } from "react";
import { iconPath } from "./apps";
import { goalIcon } from "./tools";

/** The app's picture from the backend. A symbol for its goal stands in until
 * one has loaded, and stays when there is none. */
export function AppIcon({ id, goal }: { id: string; goal?: string | null }) {
  const [state, setState] = useState<"loading" | "loaded" | "missing">(
    "loading",
  );
  const Symbol = goalIcon(goal);
  return (
    <span
      className={state === "loaded" ? "app-icon" : "app-icon app-symbol"}
      aria-hidden="true"
    >
      {state !== "loaded" && <Symbol />}
      {state !== "missing" && (
        // An <img> never runs anything inside an SVG.
        <img
          src={iconPath(id)}
          alt=""
          hidden={state !== "loaded"}
          onLoad={() => setState("loaded")}
          onError={() => setState("missing")}
        />
      )}
    </span>
  );
}
