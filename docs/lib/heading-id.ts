export function headingId(title: string, used: Set<string>) {
  const stem = title
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9_\s-]/g, "")
    .trim()
    .replace(/[\s-]+/g, "-");
  let id = stem;
  for (let n = 1; used.has(id); n++) id = stem + "_" + n;
  used.add(id);
  return id;
}
