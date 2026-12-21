"use client";
import { useEffect, useRef, useState } from "react";

type Field = { id: string; name: string; section: string; description: string };

// Read the rendered canonical tables and Settings Explorer entries once.
// A filter only narrows the jump list. Deep links always reach the full text.
function collectFields(root: HTMLElement) {
  const fields = new Map<string, Field>();
  let section = "";
  let sectionId = "";
  for (const element of root.querySelectorAll(
    "h2, h3, tbody tr, a[id^='setting-']:not(td *)",
  )) {
    if (element.matches("h2,h3")) {
      section = element.querySelector("a")?.textContent.trim() ?? "";
      sectionId = element.id;
      continue;
    }
    if (element instanceof HTMLTableRowElement) {
      const headers = element.closest("table")?.tHead?.rows[0].cells;
      const column = Array.from(headers ?? []).findIndex((header) =>
        /^(Field\b|TOML path$|Path$)/.test(header.textContent.trim()),
      );
      const cell = element.cells[Math.max(0, column)];
      const id = cell?.querySelector("a[id]")?.id;
      if (!cell || (!id && column < 0)) continue;
      const group = column > 0 ? element.cells[0].textContent : "";
      const description = Array.from(element.cells)
        .slice(Math.max(0, column) + 1)
        .map((value, index) => {
          const title = headers?.[Math.max(0, column) + index + 1].textContent;
          return title && ["Type", "Required", "Default"].includes(title)
            ? title + " " + value.textContent
            : value.textContent;
        })
        .join(" · ");
      for (const code of cell.querySelectorAll("code")) {
        const name = code.textContent;
        fields.set([id || sectionId, group, name].join("/"), {
          id: id || sectionId,
          name,
          section: group ? section + " · " + group : section,
          description,
        });
      }
      continue;
    }
    const name = element.id.slice("setting-".length);
    let next = (
      element.parentElement?.matches("p") ? element.parentElement : element
    ).nextElementSibling;
    let description = "";
    while (next && !next.matches("h2,h3,a[id],:has(a[id])")) {
      description += " " + next.textContent;
      next = next.nextElementSibling;
    }
    description = description.trim().replace(name, "").trim();
    fields.set(element.id, { id: element.id, name, section, description });
  }
  return Array.from(fields.values());
}

function FieldCopy({ name }: { name: string }) {
  const [status, setStatus] = useState("Copy");
  useEffect(() => {
    if (status === "Copy") return;
    const timer = setTimeout(() => setStatus("Copy"), 1800);
    return () => clearTimeout(timer);
  }, [status]);
  return (
    <button
      type="button"
      aria-label={status + " " + name}
      aria-live="polite"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(name);
          setStatus("Copied");
        } catch {
          setStatus("Copy failed");
        }
      }}
    >
      {status}
    </button>
  );
}

export function FieldFinder() {
  const marker = useRef<HTMLDivElement>(null);
  const [fields, setFields] = useState<Field[]>([]);
  useEffect(() => {
    const root = marker.current?.parentElement;
    if (root) setFields(collectFields(root));
  }, []);

  const [query, setQuery] = useState("");
  const tokens = query.toLowerCase().trim().split(/\s+/);
  const matches = fields.filter(({ name, description, section }) => {
    const text = [name, description, section].join(" ").toLowerCase();
    return tokens.every((token) => text.includes(token));
  });
  return (
    <div
      ref={marker}
      hidden={fields.length === 0}
      className="not-prose field-finder"
    >
      <label>
        Find a field
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Name, section, type, default or description"
        />
      </label>
      <span role="status">
        {matches.length} of {fields.length} field references
      </span>
      {query.trim() && matches.length > 0 && (
        <ul>
          {matches.map((field) => (
            <li key={field.section + field.id + field.name}>
              <a href={"#" + field.id}>
                <code>{field.name}</code>
              </a>
              <FieldCopy name={field.name} />
              <small>{field.section}</small>
              {field.description && <p>{field.description}</p>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
