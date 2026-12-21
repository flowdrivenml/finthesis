import { createSearchAPI } from "fumadocs-core/search/server";
import { readFileSync } from "node:fs";
import { pages } from "@/lib/source";
export const dynamic = "force-static";
export const { staticGET: GET } = createSearchAPI("simple", {
  indexes: pages
    .filter((p) => !p.archived)
    .map(({ title, url, file }) => ({
      title,
      url,
      content: readFileSync("content/" + file, "utf8").replace(
        /<a id="[^"]+"><\/a>|\]\([^)]*\)|[|`#]/g,
        " ",
      ),
    })),
});
