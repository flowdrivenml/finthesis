import { spawn } from "node:child_process";
import { createReadStream, existsSync, readdirSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { chromium, type Browser } from "playwright";

// Shared lifecycle for component browser tests: build a Vite harness,
// serve it over HTTP, launch Chromium, and release everything on test
// teardown (awaited server shutdown, temporary directory removal).
// Feature-specific fixtures and assertions stay in each test file.

export type Harness = {
  browser: Browser;
  url: string;
  dist: string;
  server: Server;
  cleanup: () => Promise<void>;
};

const types: Record<string, string> = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".json": "application/json",
};

function serve(dist: string): Promise<{ server: Server; url: string }> {
  const html = readdirSync(dist, { recursive: true }).find((p) =>
    String(p).endsWith(".html"),
  )!;
  const htmlPath = join(dist, String(html));
  const server = createServer((req, res) => {
    const path = decodeURIComponent(new URL(req.url!, "http://x").pathname);
    const file = join(dist, path);
    if (existsSync(file) && !path.includes("..")) {
      res.writeHead(200, {
        "content-type": types[extname(file)] ?? "text/plain",
      });
      createReadStream(file).pipe(res);
    } else {
      res.writeHead(200, { "content-type": "text/html" });
      createReadStream(htmlPath).pipe(res);
    }
  });
  return new Promise((resolve) =>
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address() as { port: number };
      resolve({ server, url: `http://127.0.0.1:${port}` });
    }),
  );
}

export async function startHarness(
  config: string,
  prefix: string,
): Promise<Harness> {
  const dist = await mkdtemp(join(tmpdir(), prefix + "-"));
  try {
    await new Promise<void>((resolve, reject) => {
      // Harnesses build side by side into their own folders.
      const args = ["vite", "build", "--config", config, "--bypass-lock"];
      const child = spawn("npx", args, {
        env: { ...process.env, HARNESS_OUT: dist },
        stdio: "inherit",
      });
      child.on("exit", (code) =>
        code === 0
          ? resolve()
          : reject(new Error(`harness build failed: ${code}`)),
      );
    });
    const { server, url } = await serve(dist);
    const browser = await chromium.launch();
    const cleanup = async () => {
      await browser.close();
      await new Promise<void>((resolve) => server.close(() => resolve()));
      await rm(dist, { recursive: true, force: true });
    };
    return { browser, url, dist, server, cleanup };
  } catch (error) {
    await rm(dist, { recursive: true, force: true });
    throw error;
  }
}
