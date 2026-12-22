import { memo } from "react";
import type { EngineFrame, FrameCell } from "./engineFrame";
import { colorCss } from "./engineFrame";
function cellStyle(cell: FrameCell): React.CSSProperties {
  const mods = cell.modifier.split("|").map((m) => m.trim());
  const style: React.CSSProperties = {
    color: colorCss(cell.fg),
    backgroundColor: cell.bg === "Reset" ? undefined : colorCss(cell.bg),
  };
  if (mods.includes("BOLD")) style.fontWeight = 700;
  if (mods.includes("DIMMED")) style.opacity = 0.65;
  if (mods.includes("ITALIC")) style.fontStyle = "italic";
  if (mods.includes("UNDERLINED")) style.textDecoration = "underline";
  if (mods.includes("CROSSED_OUT")) style.textDecoration = "line-through";
  if (mods.includes("REVERSED")) {
    style.color = colorCss(cell.bg);
    style.backgroundColor = colorCss(cell.fg);
  }
  return style;
}

export const NAV_KEYS: Record<string, string> = {
  ArrowUp: "up",
  ArrowDown: "down",
  PageUp: "page_up",
  PageDown: "page_down",
  Home: "home",
  End: "end",
  Tab: "tab",
  Enter: "enter",
  Backspace: "backspace",
};

export const EngineTui = memo(function EngineTui({
  frame,
  live,
  onNavigate,
}: {
  frame: EngineFrame;
  live: boolean;
  onNavigate?: (action: string) => void;
}) {
  const rows: React.ReactNode[] = [];
  for (let y = 0; y < frame.height; y++) {
    const cells: React.ReactNode[] = [];
    for (let x = 0; x < frame.width; x++) {
      const cell = frame.palette[frame.indices[y * frame.width + x]];
      cells.push(
        <span key={x} style={cellStyle(cell)}>
          {cell.symbol || " "}
        </span>,
      );
    }
    rows.push(
      <div key={y} className="engine-tui-row">
        {cells}
      </div>,
    );
  }
  return (
    <div
      className="engine-tui"
      role="application"
      tabIndex={live ? 0 : -1}
      aria-label={
        live
          ? "Native Engine display. Click to focus, then use arrow keys, Page Up, Page Down, Home, End, Tab, Enter, d, a, or question mark to navigate."
          : "Retained final native Engine display"
      }
      data-live={live}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.currentTarget.blur();
          return;
        }
        if (!live || !onNavigate) return;
        const action =
          NAV_KEYS[event.key] ??
          (event.key.length === 1 && ["d", "D", "a", "?"].includes(event.key)
            ? event.key
            : undefined);
        if (!action) return;
        event.preventDefault();
        onNavigate(action);
      }}
    >
      {rows}
    </div>
  );
});
