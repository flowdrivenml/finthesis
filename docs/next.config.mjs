/** @type {import('next').NextConfig} */
export default {
  output: "export",
  basePath: "/finthesis",
  trailingSlash: true,
  images: { unoptimized: true },
  devIndicators: false,
  // Keep the repository authoring instructions under version control.
  agentRules: false,
  experimental: { cpus: 4, agentUpgrade: false },
  serverExternalPackages: [
    "@mdx-js/mdx",
    "remark-gfm",
    "remark-math",
    "rehype-katex",
  ],
};
