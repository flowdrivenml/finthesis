/** Sidebar arrangement. Pure, so it can be tested without a browser. */
import { groups, tools, type Group } from "./tools.ts";

export type Section = { id: string; name: string; tools: string[] };

function build(wanted: Record<string, string[]>): Section[] {
  return Object.entries(wanted).map(([id, items]) => ({
    id,
    name: groups[id as Group],
    tools: items,
  }));
}

export function defaultSections(): Section[] {
  return (Object.keys(groups) as Group[])
    .map((group) => ({
      id: group as string,
      name: groups[group],
      tools: tools
        .filter((t) => t.group === group && t.defaultPinned)
        .map((t) => t.id),
    }))
    .filter((section) => section.tools.length);
}

export const presets: {
  id: string;
  name: string;
  about: string;
  sections: () => Section[];
}[] = [
  {
    id: "minimal",
    name: "Minimal",
    about: "Notebooks and data only",
    sections: () =>
      build({ research: ["home", "notebooks"], data: ["my-data"] }),
  },
  {
    id: "quant",
    name: "Quant research",
    about: "Projects, markets and your work",
    sections: defaultSections,
  },
  {
    id: "ml",
    name: "Machine learning",
    about: "Adds MLflow and Optuna",
    sections: () => [
      ...defaultSections(),
      ...build({ experiments: ["mlflow", "optuna"] }),
    ],
  },
  {
    id: "development",
    name: "Development",
    about: "Editors, terminals and checks",
    sections: () =>
      build({
        research: ["home", "notebooks", "projects", "environments", "toolbox"],
        data: ["data-sources", "my-data"],
        system: ["configuration", "diagnostics", "runs"],
      }),
  },
];

export const pinnedTools = (sections: Section[]) =>
  new Set(sections.flatMap((s) => s.tools));

export function unpinTool(sections: Section[], id: string): Section[] {
  return sections.map((s) => ({
    ...s,
    tools: s.tools.filter((t) => t !== id),
  }));
}

/** Adds to the tool's own section, creating it again if it was removed. */
export function pinTool(sections: Section[], id: string): Section[] {
  if (pinnedTools(sections).has(id)) return sections;
  const group = tools.find((t) => t.id === id)?.group;
  if (!group) return sections;
  return sections.some((s) => s.id === group)
    ? sections.map((s) =>
        s.id === group ? { ...s, tools: [...s.tools, id] } : s,
      )
    : [...sections, { id: group, name: groups[group], tools: [id] }];
}

/** Places a tool before another one, or at the end of a section. */
export function moveTool(
  sections: Section[],
  id: string,
  section: string,
  before?: string,
): Section[] {
  if (id === before) return sections;
  return unpinTool(sections, id).map((s) => {
    if (s.id !== section) return s;
    const at = before ? s.tools.indexOf(before) : -1;
    const next = [...s.tools];
    next.splice(at < 0 ? next.length : at, 0, id);
    return { ...s, tools: next };
  });
}

/** One step up or down, crossing into the neighbouring section at the edges. */
export function stepTool(
  sections: Section[],
  id: string,
  by: -1 | 1,
): Section[] {
  const from = sections.findIndex((s) => s.tools.includes(id));
  if (from < 0) return sections;
  const list = sections[from].tools;
  const at = list.indexOf(id);
  if (at + by >= 0 && at + by < list.length) {
    const next = [...list];
    [next[at], next[at + by]] = [next[at + by], next[at]];
    return sections.map((s, i) => (i === from ? { ...s, tools: next } : s));
  }
  const to = sections[from + by];
  return to
    ? moveTool(sections, id, to.id, by > 0 ? to.tools[0] : undefined)
    : sections;
}

export function addSection(sections: Section[]): Section[] {
  let n = 1;
  while (sections.some((s) => s.id === "section-" + n)) n++;
  return [...sections, { id: "section-" + n, name: "New section", tools: [] }];
}
