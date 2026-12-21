import { mkdirSync, copyFileSync, readdirSync, rmSync } from "node:fs";
import { dirname } from "node:path";

// Mirror downloads without exposing source pages or build configuration.
for (const directory of ["examples", "assets"]) {
  rmSync("public/" + directory, { recursive: true, force: true });
  for (const file of readdirSync("content/" + directory, {
    recursive: true,
    withFileTypes: true,
  })) {
    if (
      !file.isFile() ||
      file.parentPath.includes("__pycache__") ||
      file.name.startsWith(".") ||
      /\.mdx?$/.test(file.name)
    )
      continue;
    const source = file.parentPath + "/" + file.name;
    const destination = source.replace(/^content\//, "public/");
    mkdirSync(dirname(destination), { recursive: true });
    copyFileSync(source, destination);
  }
}
// The synthetic starter and the downloadable notebook use the same generator.
copyFileSync(
  "../forge/studio/dataset_fixtures.py",
  "public/examples/notebooks/dataset_fixtures.py",
);
copyFileSync(
  "node_modules/mermaid/dist/mermaid.min.js",
  "public/assets/mermaid.min.js",
);

// Distribute the notices for the bundled typefaces and diagram runtime.
mkdirSync("public/assets/licenses", { recursive: true });
for (const name of [
  "@fontsource-variable/source-serif-4",
  "@fontsource-variable/source-sans-3",
  "@fontsource-variable/jetbrains-mono",
  "katex",
  "mermaid",
]) {
  copyFileSync(
    "node_modules/" + name + "/LICENSE",
    "public/assets/licenses/" + name.split("/").at(-1) + ".txt",
  );
}
