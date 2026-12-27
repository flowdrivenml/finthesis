/** What the reader pasted or dropped, as the API wants it. */
import { ApiError, post } from "../api";
import type { components } from "../schema";

type Schema = components["schemas"];
export type Job = Schema["ImportJob"] & { status: string };
export type Request = Partial<Schema["Begin"]>;

// A link chosen elsewhere in Studio. Kept in memory, never in the address, so
// that no outside page can start an import.
let waiting = "";
export const importNext = (link: string) => {
  waiting = link;
};
export const takeNext = () => {
  const link = waiting;
  waiting = "";
  return link;
};

export const isPath = (text: string) => /^(\/|~)/.test(text.trim());
export const isFolderPath = (text: string) =>
  isPath(text) && !/\.(zip|ipynb|py)$/i.test(text.trim());

/** Markdown for the README: HTML removed, and pictures turned into links, so
 * a remote picture is only fetched when the reader opens it. */
export function readable(markdown: string): string {
  return markdown
    .split(/(```[\s\S]*?```)/)
    .map((part, i) =>
      i % 2
        ? part
        : part
            .replace(/<!--[\s\S]*?-->/g, "")
            .replace(/<(script|style)\b[\s\S]*?<\/\1\s*>/gi, "")
            .replace(/<img\b[^>]*>/gi, (tag) => {
              const source = /\bsrc=["']([^"']+)["']/i.exec(tag)?.[1];
              const alt = /\balt=["']([^"']*)["']/i.exec(tag)?.[1];
              return source ? `![${alt ?? ""}](${source})` : "";
            })
            .replace(/<\/?[a-zA-Z][^<>]*>/g, "")
            // A linked picture becomes one link, to where the picture pointed.
            .replace(
              /\[!\[([^\]]*)\]\([^)]*\)\]\(([^)]*)\)/g,
              (_, alt, to) => `[Picture: ${alt || "open"}](${to})`,
            )
            .replace(
              /!\[([^\]]*)\]\(([^)\s]+)[^)]*\)/g,
              (_, alt, to) => `[Picture: ${alt || "open"}](${to})`,
            ),
    )
    .join("");
}

type Dropped = { file: File; path: string };

async function walk(entry: FileSystemEntry, found: Dropped[]): Promise<void> {
  if (found.length > 5000)
    throw new Error("That folder has too many files. Paste its path instead.");
  if (entry.isFile) {
    const file = await new Promise<File>((done, fail) =>
      (entry as FileSystemFileEntry).file(done, fail),
    );
    found.push({ file, path: entry.fullPath.slice(1) });
    return;
  }
  if (/^(\.venv|venv|node_modules|__pycache__)$/.test(entry.name)) return;
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((done, fail) =>
      reader.readEntries(done, fail),
    );
    if (!batch.length) return;
    for (const child of batch) await walk(child, found);
  }
}

/** The files of one dropped file or folder, with their paths. */
export async function dropped(transfer: DataTransfer): Promise<Dropped[]> {
  const entries = [...transfer.items]
    .map((item) => item.webkitGetAsEntry())
    .filter((entry) => entry !== null);
  if (entries.length !== 1) throw new Error("Drop one file or one folder.");
  const found: Dropped[] = [];
  await walk(entries[0], found);
  if (!found.length) throw new Error("That folder is empty.");
  return found;
}

export async function send(
  files: Dropped[],
  progress: (step: string) => void,
  signal: AbortSignal,
): Promise<string> {
  const upload = crypto.randomUUID().replaceAll("-", "");
  for (const [i, { file, path }] of files.entries()) {
    progress(`Receiving ${i + 1} of ${files.length}: ${path}`);
    const response = await fetch(
      "/api/v1/imports/upload?upload=" +
        upload +
        "&name=" +
        encodeURIComponent(path),
      {
        method: "POST",
        headers: { "X-FinThesis": "studio" },
        body: file,
        signal,
      },
    );
    if (!response.ok) {
      const problem = await response.json().catch(() => null);
      throw new ApiError(
        problem?.detail ?? "Studio could not receive that file.",
        response.status,
      );
    }
  }
  return upload;
}

export const begin = (request: Request) =>
  post<Schema["ImportStarted"]>("/imports", request);
