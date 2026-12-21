"use client";
import { useState, type ReactNode } from "react";

// Keep content server-rendered, including the highlighted Python example.
export function Demonstration({
  views,
}: {
  views: { label: string; content: ReactNode }[];
}) {
  const [selected, select] = useState(0);
  return (
    <>
      <div role="tablist" aria-label="Synthetic dataset">
        {views.map(({ label }, index) => (
          <button
            key={label}
            type="button"
            role="tab"
            id={"stage-" + index}
            aria-controls={"view-" + index}
            aria-selected={index === selected}
            tabIndex={index === selected ? 0 : -1}
            onClick={() => select(index)}
            onKeyDown={(event) => {
              const next: Record<string, number> = {
                ArrowRight: (index + 1) % views.length,
                ArrowLeft: (index - 1 + views.length) % views.length,
                Home: 0,
                End: views.length - 1,
              };
              if (!Object.hasOwn(next, event.key)) return;
              event.preventDefault();
              select(next[event.key]);
              document.getElementById("stage-" + next[event.key])?.focus();
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {views.map(({ label, content }, index) => (
        <div
          key={label}
          id={"view-" + index}
          role="tabpanel"
          aria-labelledby={"stage-" + index}
          tabIndex={0}
          hidden={selected !== index}
        >
          {content}
        </div>
      ))}
    </>
  );
}
