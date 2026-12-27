import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import { notebookTitle } from "../names";
import { toneFor } from "./art/index.ts";
import { Cover } from "./Cover";
import { CoverEditor } from "./CoverEditor";
import {
  keep,
  lookFor,
  styles,
  type ProjectStyle,
  type Saved,
} from "./look.ts";
import { storePicture } from "./picture.ts";

type Project = {
  id: string;
  name: string;
  notebooks: string[];
  covers?: Record<string, Saved>;
  cover?: Saved;
  cover_style?: ProjectStyle;
};

const asChoice = (saved: Saved) =>
  typeof saved === "string"
    ? { topic: saved, look: null }
    : { topic: null, look: saved ?? null };

/** "Change cover" for one notebook, or for the project when no notebook is
 * named. Nothing changes until Save. */
export function ChangeCover({
  project,
  notebook,
  title,
  close,
}: {
  project: Project;
  notebook?: string;
  title: string;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  const saved = notebook ? project.covers?.[notebook] : project.cover;
  const name = notebook ?? project.name;
  const [value, change] = useState<Saved>(saved ?? null);
  const [same, setSame] = useState(true);
  const [before, setBefore] = useState<{
    saved: Saved;
    style: ProjectStyle;
  }>();
  const client = useQueryClient();
  const address = "/projects/" + project.id + "/cover";
  const refresh = () => client.invalidateQueries({ queryKey: ["projects"] });
  const write = (next: Saved) =>
    notebook
      ? post(address, { notebook, ...asChoice(next) })
      : post(address + "/project", { look: next ?? null });
  const save = useMutation({
    mutationFn: () => write(keep(name, value)),
    onSuccess: async () => {
      await refresh();
      close();
    },
  });
  const look = lookFor(name, value, project.cover_style);
  const whole: ProjectStyle = {
    style: look.style,
    colours: same && look.style !== "charts" ? look.colours : null,
  };
  const names = project.notebooks.map((n) => n.slice("notebooks/".length));
  const byHand = names.filter((n) => n !== notebook && project.covers?.[n]);
  const spread = useMutation({
    mutationFn: async (undo: boolean) => {
      if (undo && before) {
        await post(address + "/style", { style: before.style ?? null });
        await write(before.saved);
        return;
      }
      const chosen = keep(name, value);
      await write(chosen);
      await post(address + "/style", { style: whole });
    },
    onSuccess: async (_, undo) => {
      setBefore(
        undo ? undefined : { saved: saved, style: project.cover_style },
      );
      await refresh();
    },
  });
  function apply() {
    const kept = byHand.length
      ? ` ${byHand.length} you chose by hand stay as they are.`
      : "";
    if (
      window.confirm(
        `Use ${styles[look.style]} for this project's other covers?${kept} Other projects do not change.`,
      )
    )
      spread.mutate(false);
  }
  const chooser = useRef<HTMLInputElement>(null);
  const own = useMutation({
    mutationFn: (file: File) => storePicture(project.id, file),
    onSuccess: (picture) =>
      change({
        style: look.style,
        title: look.title,
        seed: look.seed,
        picture,
      }),
  });
  const busy = save.isPending || spread.isPending;
  const error = save.error ?? spread.error;
  return (
    <dialog
      ref={dialog}
      className="cover-dialog"
      aria-labelledby="cover-dialog-title"
      onClose={close}
    >
      <h2 id="cover-dialog-title">Change cover</h2>
      <p>{title}</p>
      <CoverEditor
        owner={project.id}
        name={name}
        title={title}
        value={value}
        onChange={change}
        fallback={notebook ? undefined : "landscape"}
        project={notebook ? project.cover_style : undefined}
        disabled={busy}
      />
      <div className="row">
        <button
          type="button"
          disabled={busy || own.isPending}
          onClick={() => chooser.current?.click()}
        >
          Use my own picture
        </button>
        <input
          ref={chooser}
          type="file"
          hidden
          aria-label="Your picture"
          accept="image/png,image/jpeg,image/webp"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) own.mutate(file);
          }}
        />
        <span className="muted" role="status">
          {own.isPending
            ? "Resizing…"
            : look.picture
              ? "Press Save cover to keep it."
              : "PNG, JPEG or WebP, up to 5 MB. It stays on this computer."}
        </span>
      </div>
      {own.error && <p role="alert">{own.error.message}</p>}
      {notebook && (
        <section aria-label="The whole project" className="cover-project">
          <h3>The whole project in this style</h3>
          <ul>
            {names.slice(0, 12).map((other) => (
              <li key={other}>
                <Cover
                  project={project.id}
                  look={
                    other === notebook
                      ? look
                      : lookFor(
                          other,
                          project.covers?.[other],
                          whole.colours
                            ? whole
                            : { ...whole, colours: toneFor(other) },
                        )
                  }
                />
                <span>{notebookTitle(other)}</span>
              </li>
            ))}
          </ul>
          {look.style !== "charts" && (
            <label className="cover-check">
              <input
                type="checkbox"
                checked={same}
                onChange={(e) => setSame(e.target.checked)}
              />
              One colour set for all of them
            </label>
          )}
          <div className="row">
            <button type="button" disabled={busy} onClick={apply}>
              Use this style for the whole project
            </button>
            {before ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => spread.mutate(true)}
              >
                Undo
              </button>
            ) : (
              project.cover_style && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    post(address + "/style", { style: null }).then(refresh)
                  }
                >
                  Stop using one project style
                </button>
              )
            )}
          </div>
          <p role="status">
            {before
              ? "Done. Automatic covers in this project now use this style."
              : ""}
          </p>
        </section>
      )}
      {error && <p role="alert">{error.message}</p>}
      <div className="row cover-dialog-actions">
        <button type="button" onClick={() => dialog.current?.close()}>
          {before ? "Close" : "Cancel"}
        </button>
        <button
          type="button"
          className="primary"
          disabled={busy}
          onClick={() => save.mutate()}
        >
          Save cover
        </button>
      </div>
    </dialog>
  );
}
