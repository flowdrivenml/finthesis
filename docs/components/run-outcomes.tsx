"use client";

import { useState } from "react";

const phases = ["Preparation", "Execution", "Verification", "Registration"];
const examples = [
  {
    label: "Registered",
    states: ["Ready", "Completed", "Verified", "Registered"],
    action:
      "Open the registry publication and check its primary files before reading the data.",
  },
  {
    label: "Registration failed",
    states: ["Ready", "Completed", "Verified", "Failed"],
    action:
      "Keep the committed files and execution intent. Check the registry error and use registration recovery before considering a new computation.",
  },
  {
    label: "Preparation blocked",
    states: ["Blocked", "Not reached", "Not reached", "Not reached"],
    action:
      "Inspect the preparation diagnostics and selected inputs. Resolve the blocker before submitting work to the Engine.",
  },
  {
    label: "Missing report",
    states: ["Unknown", "Unknown", "Unknown", "Unknown"],
    action:
      "Check the indexed status, retained attempt outcome and logs. A missing report alone establishes neither success nor failure.",
  },
] as const;

export function RunOutcomes() {
  const [selected, select] = useState(0);
  const example = examples[selected];
  return (
    <figure className="not-prose run-outcomes">
      <figcaption>Illustrative outcomes for a Merge job</figcaption>
      <div role="group" aria-label="Choose an outcome">
        {examples.map(({ label }, index) => (
          <button
            type="button"
            key={label}
            aria-pressed={index === selected}
            onClick={() => select(index)}
          >
            {label}
          </button>
        ))}
      </div>
      <div aria-live="polite" aria-atomic="true">
        <dl>
          {phases.map((phase, index) => (
            <div key={phase} data-state={example.states[index]}>
              <dt>{phase}</dt>
              <dd>{example.states[index]}</dd>
            </div>
          ))}
        </dl>
        <p>{example.action}</p>
      </div>
    </figure>
  );
}
