export type Section = {
  title: string;
  trail: string[];
  heading: string;
  url: string;
  body: string;
  commands: string[];
};

function scoreMatch(
  entry: Section,
  label: string,
  query: string,
  complete: boolean,
  text: string,
) {
  if (label === query) return entry.heading ? 90 : 100;
  if (entry.commands.includes(query)) return 80;
  if (label.includes(query)) return 70;
  if (complete) return 60;
  if (text.includes(query)) return 50;
  return 40;
}

export function rank(index: Section[], input: string) {
  const query = input.toLowerCase().trim().replace(/\s+/g, " ");
  if (!query) return [];
  const terms = query.split(" ");
  const hits = [];
  for (const entry of index) {
    const label = (entry.heading || entry.title).toLowerCase();
    const text = entry.body.toLowerCase();
    const matches = terms.filter((t) => label.includes(t)).length;
    const complete = matches === terms.length;
    const context = entry.title.toLowerCase();
    if (
      !complete &&
      !terms.every((t) => text.includes(t) || context.includes(t))
    )
      continue;
    // Do not surface every child section of a matching page.
    if (!complete && !terms.some((t) => text.includes(t))) continue;
    const score = scoreMatch(entry, label, query, complete, text);
    const topic = entry.url.split("/").at(-2)!.replaceAll("-", " ");
    const relevance =
      score +
      (query.split(/[ _]/).includes(topic) ? 3 : 0) +
      (entry.heading ? 0 : 2) +
      (label.startsWith(query) ? 1 : 0);
    const pos = text.indexOf(query);
    const start =
      pos >= 0
        ? pos
        : terms.reduce((best, t) => (best < 0 ? text.indexOf(t) : best), -1);
    const from = Math.max(0, entry.body.lastIndexOf(" ", start - 28) + 1);
    const to = entry.body.indexOf(" ", start + 96);
    const snippet =
      complete || start < 0
        ? ""
        : (from > 0 ? "… " : "") +
          entry.body.slice(from, to < 0 ? undefined : to) +
          (to < 0 ? "" : " …");
    hits.push({ entry, relevance, snippet });
  }
  // Prefer distinct destinations for broad terms while keeping section links.
  const seen = new Set<string>();
  return hits
    .sort((a, b) => b.relevance - a.relevance)
    .filter(({ entry }) => {
      const page = entry.url.split("#")[0];
      if (seen.has(page)) return false;
      seen.add(page);
      return true;
    })
    .slice(0, 12);
}
