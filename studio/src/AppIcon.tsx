import { useState } from "react";
import {
  Activity,
  BookOpen,
  Bot,
  Braces,
  ChartLine,
  Code2,
  Gauge,
  GitBranch,
  MemoryStick,
  Sigma,
  SlidersHorizontal,
  Terminal,
  Type,
  type LucideIcon,
} from "lucide-react";
import { iconPath } from "./apps";
import { goalIcon } from "./tools";

// Tools that often have no picture get their own symbol and colour, so every
// tile is easy to tell apart.
const marks: Record<string, [LucideIcon, string]> = {
  codex: [Bot, "teal"],
  opencode: [Braces, "violet"],
  aider: [Code2, "green"],
  marimo: [BookOpen, "green"],
  jupyterlab: [BookOpen, "orange"],
  optuna: [SlidersHorizontal, "blue"],
  perf: [Gauge, "yellow"],
  "py-spy": [Activity, "orange"],
  nvtop: [ChartLine, "green"],
  heaptrack: [MemoryStick, "violet"],
  hotspot: [Activity, "coral"],
  lazygit: [GitBranch, "coral"],
  terminal: [Terminal, "blue"],
  quarto: [Sigma, "teal"],
  typst: [Type, "teal"],
};
const goalColours: Record<string, string> = {
  code: "blue",
  ai: "coral",
  notebooks: "orange",
  ml: "violet",
  data: "yellow",
  speed: "orange",
  fpga: "teal",
  terminal: "blue",
  writing: "violet",
};

/** The app's picture from the backend. A coloured symbol stands in until one
 * has loaded, and stays when there is none. */
export function AppIcon({ id, goal }: { id: string; goal?: string | null }) {
  const [state, setState] = useState<"loading" | "loaded" | "missing">(
    "loading",
  );
  const [Symbol, colour] = marks[id] ?? [
    goalIcon(goal),
    goalColours[goal ?? ""] ?? "grey",
  ];
  return (
    <span
      className={
        "app-icon " + (state === "loaded" ? "app-picture" : "app-" + colour)
      }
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
