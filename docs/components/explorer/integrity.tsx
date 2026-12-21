import Link from "next/link";
import { useState, type ReactNode } from "react";
import { normalization, policy } from "./normalization";
import { conversion, valuation } from "./conversion";
import { acquisition, merge } from "./streams";
import { publication, research } from "./publication";
import type { Lesson, Trial } from "./lesson";

export const sections = {
  inputs: ["Acquire", acquisition],
  normalized: ["Normalize", normalization],
  merged: ["Merge", merge],
  converted: ["Convert", conversion],
  publication: ["Publication", publication],
  research: ["Research", research],
} satisfies Record<string, [string, Lesson]>;
export type Area = keyof typeof sections;
export const areas = Object.keys(sections) as Area[];
export const fragment = (area: Area) =>
  "inspect-" + sections[area][0].toLowerCase();

export function Shield() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      width="15"
      height="15"
      aria-hidden="true"
    >
      <path d="M12 2 3 6v6q1 7 9 10 8-3 9-10V6Z M8 12l3 3 5-6" />
    </svg>
  );
}

function Result({ trial }: { trial: Trial }) {
  return (
    <div aria-live="polite" aria-atomic="true">
      <ol className="we-steps" data-count={trial.steps.length}>
        {trial.steps.map(([value, label, accent], i) => (
          <li data-stage={accent} key={i}>
            <strong>{value}</strong>
            <span>{label}</span>
          </li>
        ))}
      </ol>
      <div className="we-outcome" data-tone={trial.tone}>
        <span aria-hidden="true">
          {{ success: "✓", info: "i", warning: "!", error: "×" }[trial.tone]}
        </span>
        <div>
          <strong>{trial.title}</strong>
          <p>{trial.explanation}</p>
        </div>
      </div>
    </div>
  );
}

function Slider({
  label,
  value,
  min = 0,
  max,
  change,
  unit = "",
}: {
  label: string;
  value: number;
  min?: number;
  max: number;
  change: (n: number) => void;
  unit?: string;
}) {
  return (
    <label>
      <span>
        {label}{" "}
        <b>
          {value}
          {unit}
        </b>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        value={value}
        aria-label={label}
        aria-valuetext={value + unit}
        onChange={(e) => change(e.currentTarget.valueAsNumber)}
      />
    </label>
  );
}

function Threshold() {
  const [count, setCount] = useState(1);
  const [limit, setLimit] = useState(1);
  return (
    <details className="we-policy">
      <summary>Test an integrity threshold</summary>
      <p>
        For a feed that checks update continuity, try a count limit on{" "}
        <code>sequence_gap</code> with <code>action = "degrade"</code>. Other
        checks are assumed to pass. This example leaves your recipe unchanged.
      </p>
      <div className="we-sliders">
        <Slider label="Violations" max={10} value={count} change={setCount} />
        <Slider
          label="Permitted count"
          max={10}
          value={limit}
          change={setLimit}
        />
      </div>
      <Result trial={policy(count, limit)} />
    </details>
  );
}

const ages = [2, 8, -1];

function Experiment({ area, lesson }: { area: Area; lesson: Lesson }) {
  const [index, select] = useState(lesson.initial ?? 0);
  const [age, setAge] = useState(ages[0]);
  const timing = area === "converted" && index < ages.length;
  return (
    <>
      <h3>{lesson.trials[index].question ?? lesson.question}</h3>
      <p>{lesson.trials[index].intro ?? lesson.intro}</p>
      <div
        data-options={lesson.trials.length}
        className="we-choices"
        role="group"
        aria-label="Example outcomes"
      >
        {lesson.trials.map(({ label }, i) => (
          <button
            type="button"
            key={label}
            aria-pressed={i === index && !(timing && age === 0)}
            onClick={() => {
              select(i);
              if (area === "converted" && i < ages.length) setAge(ages[i]);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {timing && (
        <div className="we-sliders">
          <Slider
            label="Reference age at event"
            min={-2}
            max={10}
            unit=" s"
            value={age}
            change={(n) => {
              setAge(n);
              select(n <= 0 ? 2 : n > 5 ? 1 : 0);
            }}
          />
          <p>
            {age === 0
              ? "Same time · the external trade must be earlier."
              : "Negative values put the trade after the event."}
          </p>
        </div>
      )}
      <Result trial={timing ? valuation(age) : lesson.trials[index]} />
      {area === "normalized" && <Threshold />}
    </>
  );
}

export function Integrity({
  area,
  choose,
  children,
}: {
  area: Area;
  choose: (id: Area, scroll: boolean) => void;
  children: ReactNode;
}) {
  const [name, lesson] = sections[area];
  const next = areas[(areas.indexOf(area) + 1) % areas.length];
  return (
    <section
      className="we-proof we-box"
      id="integrity"
      aria-label="Interactive integrity examples"
      data-stage={area}
    >
      <nav aria-label="Data integrity">
        <h2 className="we-label">
          <Shield /> Data integrity
        </h2>
        {areas.map((id) => (
          <button
            type="button"
            id={fragment(id)}
            key={id}
            data-stage={id}
            aria-pressed={area === id}
            onClick={() => choose(id, false)}
          >
            {sections[id][0]}
          </button>
        ))}
      </nav>
      {children}
      <div className="we-analysis" key={area}>
        <div className="we-story">
          <div className="we-label">{name}　 /　 Illustrative example</div>

          <Experiment area={area} lesson={lesson} />
        </div>
        <div className="we-checks">
          <h3 className="we-label">What FinThesis checks</h3>
          {lesson.checks.map(([heading, text, path, link], i) => (
            <details key={heading} open={i === 0}>
              <summary>{heading}</summary>
              <p>
                {text} <Link href={path}>{link} ↗</Link>
              </p>
            </details>
          ))}
          <div className="we-spread">
            {area === "research" ? (
              <Link href="/python">Python workflows ↗</Link>
            ) : (
              <Link href="/concepts/evidence">Evidence guide ↗</Link>
            )}
            <button onClick={() => choose(next, true)}>Next example →</button>
          </div>
        </div>
      </div>
    </section>
  );
}
