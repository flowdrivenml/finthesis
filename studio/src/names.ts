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

type Named = { id: string; name: string; kind?: string };

/** The real name is added only when two projects would look the same. */
export function projectTitle(project: Named, all: Named[] = []): string {
  if (project.kind === "scratchpad") return "Scratchpad";
  const title = displayName(project.name);
  const clash = all.some(
    (other) => other.id !== project.id && displayName(other.name) === title,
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
