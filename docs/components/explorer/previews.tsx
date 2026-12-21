import Link from "next/link";
import { type ReactNode, useId, useState } from "react";
import type { Plan, Workflow } from "./model";
import {
  defaults,
  examples,
  hasDepth,
  recipes,
  type Settings,
} from "./recipes";
import "./previews.css";

type Props = { workflow: Workflow; plan: Plan };
const languages = ["TOML", "Python", "CLI"] as const;
type Language = (typeof languages)[number];

// Generated snippets have a small, fixed vocabulary. Style source tokens
// directly as React text nodes, keeping the clipboard independent of markup.
function highlight(text: string, language: Language) {
  const pattern =
    /(#.*|"[^"\n]*"|\[+[a-z]+\]+|--[a-z-]+|\d{4}-[\dT:Z-]+|[\d_]+|\w+|&&|=)/g;
  return text.split(pattern).map((token, i, parts) => {
    if (i % 2 === 0) return token;
    let kind = "key";
    if (token.startsWith("#")) kind = "comment";
    else if (
      token.startsWith('"') ||
      token === "explorer" ||
      token === "integrity_policy"
    )
      kind = "value";
    else if (/^\d/.test(token)) kind = "number";
    else if (token.startsWith("[") || /^(=|&&|ft)$/.test(token))
      kind = "section";
    else if (/^(from|import|await|--cache-only|--section)$/.test(token))
      kind = "keyword";
    else if (language === "Python" && !parts[i + 1]?.startsWith("("))
      return token;
    return (
      <span key={i} className={"we-" + kind}>
        {token}
      </span>
    );
  });
}

function Block({
  language,
  text,
  label,
  href,
}: {
  language: Language;
  text: string;
  label: string;
  href: string;
}) {
  const [notice, setNotice] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setNotice("Copied");
      setTimeout(() => setNotice(""), 2000);
    } catch {
      setNotice("Select and copy the text below.");
    }
  }
  return (
    <div className="we-recipe">
      <div className="we-spread">
        <Link href={href}>{label} ↗</Link>
        <button onClick={copy} aria-live="polite">
          {notice === "Copied"
            ? notice
            : language === "TOML"
              ? "Copy recipe"
              : "Copy " + language}
        </button>
      </div>
      {notice && notice !== "Copied" && <p role="alert">{notice}</p>}
      <pre tabIndex={0} aria-label={label}>
        <code>{highlight(text, language)}</code>
      </pre>
    </div>
  );
}

function Disclosure({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  const [open, toggle] = useState(false);
  const id = useId();
  return (
    <div className="we-disclosure">
      <button
        aria-expanded={open}
        aria-controls={id}
        onClick={() => toggle(!open)}
      >
        {label} <span aria-hidden="true">{open ? "−" : "+"}</span>
      </button>
      <div id={id} hidden={!open}>
        {open && children}
      </div>
    </div>
  );
}

function Advanced({
  workflow,
  plan,
  settings,
  change,
}: Props & {
  settings: Settings;
  change: (next: Settings) => void;
}) {
  if (!plan.available.includes("merged")) return null;
  const depth = hasDepth(workflow);
  return (
    <Disclosure label="Advanced settings">
      <div className="we-row">
        <label>
          Merge order
          <select
            value={settings.ordering}
            onChange={(e) =>
              change({
                ...settings,
                ordering: e.target.value as Settings["ordering"],
              })
            }
          >
            <option value="auto">Automatic</option>
            <option value="causal">Causal</option>
            <option value="chronological" disabled={depth}>
              Chronological
            </option>
          </select>
        </label>
        {plan.last === "converted" && (
          <label>
            Maximum reference age
            <select
              value={settings.age}
              onChange={(e) =>
                change({
                  ...settings,
                  age: Number(e.target.value) as Settings["age"],
                })
              }
            >
              {[5, 60, 300].map((age) => (
                <option key={age} value={age}>
                  {age} seconds
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <p>
        {depth
          ? "Segmented depth requires causal replay. This preview reserves chronological order for trade-only inputs."
          : "Automatic order follows the registered inputs. Causal replay preserves dependencies within a stream."}{" "}
        <Link href="/concepts/ordering">Ordering rules →</Link>
      </p>
    </Disclosure>
  );
}

function Exchange({ workflow, plan }: Props) {
  const [language, choose] = useState<Language>("TOML");
  const [requested, change] = useState(defaults);
  const settings =
    requested.ordering === "chronological" && hasDepth(workflow)
      ? { ...requested, ordering: defaults.ordering }
      : requested;
  const files = recipes(workflow, plan, settings);
  const id = useId();
  const snippet =
    language === "TOML" ? null : examples(workflow, plan, settings)[language];
  const guide =
    language === "Python"
      ? "/python/processing"
      : "/reference/cli/" + files[0].name.toLowerCase();
  return (
    <>
      <Advanced
        workflow={workflow}
        plan={plan}
        settings={settings}
        change={change}
      />
      <div className="we-row" role="tablist" aria-label="Workflow examples">
        {languages.map((name, index) => (
          <button
            key={name}
            role="tab"
            id={id + name}
            aria-selected={language === name}
            aria-controls={id}
            tabIndex={language === name ? 0 : -1}
            onClick={() => choose(name)}
            onKeyDown={(e) => {
              const next = {
                ArrowRight: (index + 1) % languages.length,
                ArrowLeft: (index + languages.length - 1) % languages.length,
                Home: 0,
                End: languages.length - 1,
              }[e.key];
              if (next === undefined) return;
              e.preventDefault();
              choose(languages[next]);
              document.getElementById(id + languages[next])?.focus();
            }}
          >
            {name}
          </button>
        ))}
      </div>
      <div id={id} role="tabpanel" aria-labelledby={id + language}>
        {language !== "Python" ? (
          <p>
            {language === "CLI" ? "Save the current TOML" : "Save the recipe"}{" "}
            as <code>explorer.toml</code> in{" "}
            {files.length > 1 ? (
              <>
                both <code>acquisition/</code> and <code>normalization/</code>{" "}
                under <code>data/.config/workflows/data_engineering/</code>
              </>
            ) : (
              <code>
                data/.config/workflows/data_engineering/
                {files[0].name.toLowerCase()}/
              </code>
            )}
            . Refresh the saved recipe{files.length > 1 ? "s" : ""} after
            changing the selection.
          </p>
        ) : (
          <p>
            Run in a local notebook. Planning reads the selected registry. Check
            availability, profiles and specifications before execution.
          </p>
        )}
        {language === "TOML" &&
          files.map((file) => (
            <Block
              key={file.name + file.text}
              language={language}
              text={file.text}
              label={file.name + " · TOML"}
              href={"/reference/configuration/" + file.name.toLowerCase()}
            />
          ))}
        {snippet && (
          <>
            <Block
              key={snippet.review}
              language={language}
              text={snippet.review}
              label="Review the plan"
              href={guide}
            />
            <Disclosure
              label="Run locally after review"
              key={snippet.review + "run"}
            >
              <p>
                This can download archives and write to the registry.{" "}
                {plan.last === "normalized" &&
                  "Normalization selects matching registered archives. "}
                {language === "Python" &&
                  "Use a separate cell with explicit execution."}
              </p>
              <Block
                language={language}
                text={snippet.run}
                label="Execute the workflow"
                href={guide}
              />
            </Disclosure>
          </>
        )}
      </div>
      <p>
        Dates follow the{" "}
        <Link href="/getting-started/quickstart">Bybit Quick Start</Link>.
        {plan.last !== "raw" && (
          <>
            {" "}
            Normalization uses the local{" "}
            <Link href="/reference/configuration/normalization-runtime#integrity-policy-enabled">
              Engine integrity policy
            </Link>
            . Example failures leave it unchanged.
          </>
        )}
      </p>
    </>
  );
}

export function Previews({ workflow, plan }: Props) {
  if (workflow.source === "exchange") {
    if (Object.keys(plan.errors).length) return null;
    return (
      <details className="we-config">
        <summary>Preview workflow · TOML, Python and CLI</summary>
        <Exchange workflow={workflow} plan={plan} />
      </details>
    );
  }
  const local = workflow.source === "local";
  return (
    <details className="we-config">
      <summary>
        {local ? "Registration and profiles" : "Required identifiers"}
      </summary>
      <p>
        {local ? (
          <>
            Registration needs real file paths, source keys and format profiles.
            See the{" "}
            <Link href="/examples/catalogue">AAPL trade and depth example</Link>
            .
          </>
        ) : (
          <>
            Use{" "}
            {workflow.source === "merged"
              ? "the registry publication ID"
              : workflow.source === "converted"
                ? "the full indexed output reference"
                : "the registered primary-file IDs"}{" "}
            from <Link href="/workflows/inspection/datasets">Datasets</Link> in
            the same registry. A committed output keeps its original membership.
          </>
        )}
      </p>
    </details>
  );
}
