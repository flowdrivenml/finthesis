import type { MetadataRoute } from "next";
import { pages } from "@/lib/source";
import { site } from "@/lib/metadata";
export const dynamic = "force-static";
export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: site },
    ...pages
      .filter((p) => !p.archived)
      .map((p) => ({ url: site + p.slug + "/" })),
  ];
}
