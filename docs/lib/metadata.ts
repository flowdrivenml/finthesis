import type { Metadata } from "next";

export const site = "https://flowdrivenml.github.io/finthesis/";

export function sharing(
  title: string,
  description: string,
  slug = "",
  archived = false,
): Metadata {
  const url = site + (slug ? slug + "/" : "");
  const image = site + "assets/branding/share.png";
  const label = slug ? title + " · FinThesis" : title;
  return {
    title: { absolute: label },
    description,
    alternates: { canonical: url },
    robots: archived ? { index: false } : undefined,
    openGraph: {
      type: "website",
      siteName: "FinThesis",
      url,
      title: label,
      description,
      images: [
        {
          url: image,
          width: 1200,
          height: 630,
          alt: "FinThesis · Every thesis begins with data.",
        },
      ],
    },
    twitter: {
      card: "summary_large_image",
      title: label,
      description,
      images: [image],
    },
  };
}
