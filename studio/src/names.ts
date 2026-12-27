/** How stored names are shown. The names themselves never change. */
export const notebookTitle = (file: string) =>
  file
    .replace(/^notebooks\//, "")
    .replace(/\.(py|ipynb)$/i, "")
    .replace(/[_-]+/g, " ")
    .trim();

export function displayName(name: string): string {
  const words = name.replace(/[_-]+/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : name;
}

/** Project names have no spaces. This is the name a typed title creates. */
export function storedName(typed: string): string {
  const value = typed.trim();
  return /\s/.test(value) ? value.toLowerCase().replace(/\s+/g, "_") : value;
}

/** What the input accepts: a stored name, or words that become one. */
export const projectNamePattern = "\\s*[a-zA-Z0-9][a-zA-Z0-9_\\- ]{0,95}\\s*";

/** "workspace:research/projects/starter@1.0.0" reads as "Starter (1.0.0)". */
export function bundleTitle(reference: string): string {
  const match = /([^/:]+)@([^@/]+)$/.exec(reference);
  return match ? `${displayName(match[1])} (${match[2]})` : reference;
}

type Named = { id: string; name: string; kind?: string; source?: string };

/** An imported project keeps the name it came with, such as "ffn". */
const titleOf = (project: Named) =>
  project.source ? project.name : displayName(project.name);

export function notebookCount(project: {
  notebooks: string[];
  imported_notebooks?: string[];
}): number {
  return project.notebooks.length + (project.imported_notebooks?.length ?? 0);
}

/** The real name is added only when two projects would look the same. */
export function projectTitle(project: Named, all: Named[] = []): string {
  if (project.kind === "scratchpad") return "Scratchpad";
  const title = titleOf(project);
  const clash = all.some(
    (other) => other.id !== project.id && titleOf(other) === title,
  );
  return clash ? `${title} (${project.name})` : title;
}

export function editedOn(seconds: number, now = new Date()): string {
  const date = new Date(seconds * 1000);
  const day = (d: Date) =>
    new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const ago = Math.round((day(now) - day(date)) / 86_400_000);
  if (ago === 0) return "today";
  if (ago === 1) return "yesterday";
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
  });
}
