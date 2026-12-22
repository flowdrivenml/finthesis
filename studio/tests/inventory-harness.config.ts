import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

// Builds only the Inventory test harness into a temporary directory chosen
// by the browser test (HARNESS_OUT). The production build is unaffected.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: process.env.HARNESS_OUT ?? "tests/.inventory-harness-dist",
    emptyOutDir: true,
    rollupOptions: {
      input: resolve(import.meta.dirname, "inventory-harness.html"),
    },
  },
});
