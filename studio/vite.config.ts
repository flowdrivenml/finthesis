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
        for (const font of [
          "source-serif-4",
          "source-sans-3",
          "jetbrains-mono",
        ])
          this.emitFile({
            type: "asset",
            fileName: "assets/" + font + ".txt",
            source: readFileSync(
              "node_modules/@fontsource-variable/" + font + "/LICENSE",
            ),
          });
      },
    },
  ],
  build: { outDir: "../forge/studio/assets", emptyOutDir: true },
});
