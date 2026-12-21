import {
  Callout as Note,
  type CalloutType,
} from "fumadocs-ui/components/callout";
import type { CSSProperties, ReactNode } from "react";
const kinds = {
  info: ["Information", "info", "blue"],
  tip: ["Tip", "idea", "cyan"],
  important: ["Important", "warning", "gold"],
  warning: ["Warning", "warning", "orange"],
  error: ["Error", "error", "coral"],
  success: ["Success", "success", "mint"],
  prerequisite: ["Prerequisite", "info", "gold"],
  compatibility: ["Compatibility", "info", "blue"],
  example: ["Example", "idea", "cyan"],
  research: ["Research note", "idea", "lavender"],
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
