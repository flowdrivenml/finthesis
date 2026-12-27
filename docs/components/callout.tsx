import {
  Callout as Note,
  type CalloutType,
} from "fumadocs-ui/components/callout";
import type { CSSProperties, ReactNode } from "react";
const kinds = {
  info: ["Information", "info", "time"],
  tip: ["Tip", "idea", "up-text"],
  important: ["Important", "warning", "choice"],
  warning: ["Careful", "warning", "choice"],
  error: ["Stop", "error", "down-text"],
  success: ["Success", "success", "up-text"],
  prerequisite: ["Prerequisite", "info", "time"],
  compatibility: ["Compatibility", "info", "time"],
  example: ["Example", "idea", "time"],
  research: ["Research note", "idea", "word"],
} satisfies Record<string, [string, CalloutType, string]>;
export function Callout({
  type = "info",
  title,
  children,
}: {
  type?: keyof typeof kinds | "warn" | "idea";
  title?: string;
  children: ReactNode;
}) {
  const [label, icon, color] =
    kinds[type === "warn" ? "warning" : type === "idea" ? "tip" : type];
  return (
    <Note
      className="technical-note"
      type={icon}
      style={{ "--callout-color": "var(--" + color + ")" } as CSSProperties}
      title={title && title !== label ? label + " · " + title : label}
    >
      {children}
    </Note>
  );
}
