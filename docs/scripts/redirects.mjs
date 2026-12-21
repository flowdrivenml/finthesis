import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import redirects from "../redirects.json" with { type: "json" };
for (const [from, to] of Object.entries(redirects)) {
  if (
    ![from, to].every((s) => /^[\w/-]+$/.test(s)) ||
    existsSync("out/" + from + "/index.html") ||
    !existsSync("out/" + to + "/index.html") ||
    to in redirects
  )
    throw Error(from + " → " + to);
  mkdirSync("out/" + from, { recursive: true });
  const url = "/finthesis/" + to + "/";
  writeFileSync(
    "out/" + from + "/index.html",
    `<!doctype html><html lang="en"><meta charset="utf-8"><title>FinThesis · Moved</title>
<meta name="robots" content="noindex"><link rel="canonical" href="${url}"><script>location.replace("${url}"+location.search+location.hash)</script>
<noscript><meta http-equiv="refresh" content="0;url=${url}"></noscript><a href="${url}">Continue to FinThesis</a></html>`,
  );
}
