import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { readFileSync } from "node:fs";

export default defineConfig({
  plugins: [
    react(),
    tailwind(),
    {
      name: "font-licenses",
      generateBundle() {
        const fonts = "../docs/content/assets/branding/fonts/";
        for (const font of ["geologica", "red-hat-mono", "stix-two-text"])
          this.emitFile({
            type: "asset",
            fileName: "assets/" + font + ".txt",
            source: readFileSync(fonts + "LICENSE-" + font + ".txt"),
          });
      },
    },
  ],
  build: {
    outDir: "../forge/studio/assets",
    emptyOutDir: true,
    // Studio's content policy loads fonts from files only, never from data URLs.
    assetsInlineLimit: (file) => (file.endsWith(".woff2") ? false : undefined),
  },
});
