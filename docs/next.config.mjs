/** @type {import('next').NextConfig} */
export default {
  output: "export",
  basePath: "/finthesis",
  trailingSlash: true,
  images: { unoptimized: true },
  devIndicators: false,
  experimental: { cpus: 4 },
  serverExternalPackages: [
    "@mdx-js/mdx",
    "remark-gfm",
    "remark-math",
    "rehype-katex",
  ],
};
