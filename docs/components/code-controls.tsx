"use client";
import {
  Children,
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Tab, Tabs } from "fumadocs-ui/components/tabs";

export function CodeTabs({
  labels,
  children,
}: {
  labels: string[];
  children: ReactNode;
}) {
  const examples = Children.toArray(children).filter(
    (child) => typeof child !== "string",
  );
  return (
    <Tabs items={labels} className="code-tabs">
      {examples.map((child, index) => (
        <Tab key={labels[index]} value={labels[index]}>
          {child}
        </Tab>
      ))}
    </Tabs>
  );
}

const Registry = createContext<{
  testing: boolean;
  select: (testing: boolean) => void;
} | null>(null);
export function RegistryScope({ children }: { children: ReactNode }) {
  const [testing, select] = useState(false);
  return (
    <Registry.Provider value={{ testing, select }}>
      {children}
    </Registry.Provider>
  );
}

type Props = {
  children: ReactNode;
  testingExample?: ReactNode;
  label: string;
  title?: string;
  description?: string;
  wrap: boolean;
  long: boolean;
  prompt?: "python" | "shell";
};
export function CodePanel({
  children,
  testingExample,
  label,
  title,
  description,
  wrap,
  long,
  prompt,
}: Props) {
  const registry = useContext(Registry);
  const group = useId();
  const source = useRef<HTMLPreElement>(null);
  const [message, setMessage] = useState("");
  const [expanded, expand] = useState(false);
  const [wrapped, toggleWrap] = useState(wrap);
  const testing = testingExample && registry?.testing;
  useEffect(() => {
    setMessage("");
  }, [testing]);
  useEffect(() => {
    if (!message) return;
    const timeout = setTimeout(() => setMessage(""), 2200);
    return () => clearTimeout(timeout);
  }, [message]);

  async function copy() {
    let text = source.current!.textContent;
    if (prompt) {
      const prefix = prompt === "python" ? /^(>>>|\.\.\.)( |$)/ : /^[$>] /;
      text = text
        .split("\n")
        .filter((line) => prefix.test(line))
        .map((line) => line.replace(prefix, ""))
        .join("\n");
    }
    try {
      await navigator.clipboard.writeText(text);
      setMessage("Copied");
    } catch {
      setMessage("Select text to copy");
    }
  }
  return (
    <figure className="example not-prose">
      <figcaption>
        <strong>{label}</strong>
        {title && <span className="filename">{title}</span>}
        {testingExample && registry && (
          <fieldset aria-label="Registry">
            {["Default", "Testing"].map((item, i) => (
              <label key={item}>
                <input
                  type="radio"
                  name={group}
                  checked={registry.testing === !!i}
                  onChange={() => registry.select(!!i)}
                />
                {item}
              </label>
            ))}
          </fieldset>
        )}
        <span className="code-tools">
          <button
            type="button"
            aria-label="Wrap lines"
            title="Wrap lines"
            aria-pressed={wrapped}
            onClick={() => toggleWrap(!wrapped)}
          >
            <svg
              aria-hidden
              width="17"
              height="17"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
            >
              <path d="M2 5h20M2 11h15a4 4 0 0 1 0 8h-5m3-3-3 3 3 3M2 17h5" />
            </svg>
          </button>
          <button type="button" aria-live="polite" onClick={copy}>
            <svg
              aria-hidden
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
            >
              <rect x="8" y="8" width="13" height="13" rx="2" />
              <path d="M5 16H3V3h13v2" />
            </svg>
            {message || "Copy"}
          </button>
        </span>
        {description && <span className="code-description">{description}</span>}
      </figcaption>
      <pre
        ref={source}
        id={group}
        aria-label={title || label}
        tabIndex={0}
        data-wrap={wrapped}
        data-short={long && !expanded}
      >
        {testing ? testingExample : children}
      </pre>
      {long && (
        <button
          className="expand"
          type="button"
          aria-expanded={expanded}
          aria-controls={group}
          onClick={() => expand(!expanded)}
        >
          {expanded ? "Collapse example" : "Expand full example"}
        </button>
      )}
    </figure>
  );
}
