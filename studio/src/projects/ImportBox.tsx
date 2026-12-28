import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Download, Upload } from "lucide-react";
import { api, post } from "../api";
import {
  begin,
  dropped,
  isFolderPath,
  isPath,
  send,
  takeNext,
  type Job,
  type Request,
} from "./importing.ts";
import "./Import.css";

type State =
  | { at: "idle"; error?: string }
  | { at: "where" }
  | { at: "existing"; project: string; name: string; request: Request }
  | { at: "working"; step: string; job?: string }
  | { at: "failed"; message: string; request: Request };

/** Paste a link or drop anything. Nothing in it is run. */
export function ImportBox({ navigate }: { navigate: (path: string) => void }) {
  const client = useQueryClient();
  // A link handed over by another page is only filled in; nothing starts.
  const [text, type] = useState(
    () => new URLSearchParams(location.search).get("link") ?? "",
  );
  const [state, set] = useState<State>({ at: "idle" });
  const [over, hover] = useState(false);
  const chooser = useRef<HTMLInputElement>(null);
  const abort = useRef(new AbortController());
  // Leaving the page stops listening; the import itself carries on.
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  const open = async (project: string) => {
    await client.invalidateQueries({ queryKey: ["projects"] });
    if (here.current) navigate("/projects/" + project);
  };

  async function follow(identity: string, request: Request) {
    for (;;) {
      const job = await api<Job>("/imports/" + identity);
      if (!here.current) return;
      if (job.status === "complete") return open(job.project ?? "");
      if (job.status === "cancelled") return set({ at: "idle" });
      if (job.status === "failed")
        return set({ at: "failed", message: job.message ?? "", request });
      set({ at: "working", step: job.step, job: identity });
      await new Promise((done) => setTimeout(done, 400));
    }
  }

  async function start(request: Request) {
    set({ at: "working", step: "Starting" });
    try {
      const started = await begin(request);
      if (started.existing)
        return set({
          at: "existing",
          project: started.existing,
          name: started.name ?? "",
          request,
        });
      await follow(started.job!.id, request);
    } catch (error) {
      set({ at: "failed", message: (error as Error).message, request });
    }
  }

  async function receive(files: () => ReturnType<typeof dropped>) {
    abort.current = new AbortController();
    try {
      set({ at: "working", step: "Reading what you dropped" });
      const upload = await send(
        await files(),
        (step) => set({ at: "working", step }),
        abort.current.signal,
      );
      await start({ upload });
    } catch (error) {
      set({
        at: "idle",
        error: abort.current.signal.aborted
          ? undefined
          : (error as Error).message,
      });
    }
  }

  // "Open in FinThesis" elsewhere in Studio starts here.
  const started = useRef(false);
  useEffect(() => {
    const link = !started.current && takeNext();
    if (!link) return;
    started.current = true;
    type(link);
    void start({ link });
  });

  // A finthesis:// link only fills in the box; the reader decides.
  const [outside, fromOutside] = useState(false);
  useEffect(() => {
    post<unknown>("/imports/waiting")
      .then((link) => {
        if (!here.current || typeof link !== "string" || !link) return;
        type(link);
        fromOutside(true);
      })
      // Not being able to ask must not disturb the page.
      .catch(() => {});
  }, []);

  const busy = state.at === "working";
  return (
    <section
      className={"import-box" + (over ? " import-over" : "")}
      aria-label="Import a project"
      onDragOver={(e) => {
        e.preventDefault();
        hover(true);
      }}
      onDragLeave={() => hover(false)}
      onDrop={(e) => {
        e.preventDefault();
        hover(false);
        if (busy) return;
        const link = e.dataTransfer.getData("text/uri-list");
        if (link && !e.dataTransfer.files.length) {
          type(link);
          return;
        }
        // Entries must be taken while the drop is still being handled.
        const files = dropped(e.dataTransfer);
        void receive(() => files);
      }}
    >
      <form
        className="import-form"
        onSubmit={(e) => {
          e.preventDefault();
          const value = text.trim();
          if (!value) return;
          if (isFolderPath(value)) return set({ at: "where" });
          void start(isPath(value) ? { path: value } : { link: value });
        }}
      >
        <input
          className="flex-1"
          aria-label="Paste a link or drop anything here"
          placeholder="Paste a link or drop anything here"
          value={text}
          disabled={busy}
          onChange={(e) => {
            type(e.target.value);
            set({ at: "idle" });
          }}
        />
        <button className="primary" disabled={busy || !text.trim()}>
          <Download aria-hidden="true" />
          Import
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => chooser.current?.click()}
        >
          <Upload aria-hidden="true" />
          Choose file
        </button>
        <input
          ref={chooser}
          type="file"
          hidden
          accept=".zip,.ipynb,.py"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void receive(async () => [{ file, path: file.name }]);
          }}
        />
      </form>
      <p className="muted import-help">
        A link from GitHub, Gist, GitLab, Colab or Hugging Face, a folder path,
        a ZIP or one notebook. Nothing in it runs.
      </p>
      {outside && state.at === "idle" && (
        <p role="status">
          This link came from outside Studio. Check it, then press Import.
        </p>
      )}
      {state.at === "where" && (
        <div className="row" role="group" aria-label="Where to keep the folder">
          <span>Use the folder where it is, or make a copy?</span>
          <button
            onClick={() =>
              void start({ path: text.trim(), copy_folder: false })
            }
          >
            Use it where it is
          </button>
          <button onClick={() => void start({ path: text.trim() })}>
            Make a copy
          </button>
        </div>
      )}
      {state.at === "existing" && (
        <div className="row" role="alert">
          <span>You imported this before, as {state.name}.</span>
          <button onClick={() => void open(state.project)}>Open it</button>
          <button onClick={() => void start({ ...state.request, again: true })}>
            Make a second copy
          </button>
        </div>
      )}
      {state.at === "working" && (
        <div className="row">
          <span role="status">{state.step}…</span>
          <button
            onClick={() => {
              abort.current.abort();
              if (state.job) void post(`/imports/${state.job}/cancel`);
              else set({ at: "idle" });
            }}
          >
            Cancel
          </button>
        </div>
      )}
      {state.at === "failed" && (
        <div className="row" role="alert">
          <span>{state.message}</span>
          <button onClick={() => void start(state.request)}>Try again</button>
        </div>
      )}
      {state.at === "idle" && state.error && <p role="alert">{state.error}</p>}
    </section>
  );
}
