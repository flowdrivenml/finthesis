/** Select a piece of text, and explain it, keep it as a note, or learn it.
 *  Nothing is sent anywhere until a button is pressed. */
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post } from "../api";
import type { Explained } from "./model";
import Helper, { useHelpers } from "./Helper";
import StudyForm, { type Piece } from "./StudyForm";
import { stateName, t } from "./texts";
import "./SelectionMenu.css";

const Formula = lazy(() =>
  import("./Formula").then((m) => ({ default: m.Formula })),
);

type Chosen = Piece & { x: number; y: number };
const OURS = ".pr-select";
const WRITING = "input,textarea,select,[contenteditable=true],.cm-editor";

function read(page: string): Chosen | null {
  const selection = getSelection();
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null;
  const text = selection.toString().trim();
  if (text.length < 2) return null;
  const range = selection.getRangeAt(0);
  const node = range.commonAncestorContainer;
  const element = node instanceof Element ? node : node.parentElement;
  if (!element?.closest("main") || element.closest(`${OURS},${WRITING}`))
    return null;
  const box =
    element.closest("article") ?? element.closest("li,section,dialog");
  const title =
    box?.querySelector("h1,h2,h3,h4")?.textContent ??
    document.querySelector("main h1")?.textContent ??
    "";
  const link =
    box?.querySelector<HTMLAnchorElement>('a[href^="http"]')?.href ?? "";
  const place = range.getBoundingClientRect();
  return {
    text,
    met_kind:
      page === "papers" ? "paper" : page === "news" ? "article" : "page",
    met: title.trim().slice(0, 200),
    link: link.length <= 500 && !/\s/.test(link) ? link : "",
    x: Math.max(8, Math.min(place.left, innerWidth - 380)),
    y: Math.max(8, Math.min(place.bottom + 8, innerHeight - 120)),
  };
}

export default function SelectionMenu({
  page,
  navigate,
}: {
  page: string;
  navigate: (path: string) => void;
}) {
  const [chosen, choose] = useState<Chosen | null>(null);
  const [mode, open] = useState<"menu" | "explain" | "study">("menu");
  const first = useRef<HTMLButtonElement>(null);
  // While a panel is open, losing the selection must not close it.
  const held = useRef(false);
  held.current = mode !== "menu";
  const client = useQueryClient();
  // Read only once something is selected.
  const helpers = useHelpers(chosen !== null).data;
  const note = useMutation({
    mutationFn: (piece: Chosen) =>
      post("/practice/notes", {
        text: piece.text,
        title: piece.met,
        source: piece.met_kind,
        link: piece.link,
      }),
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
  const explain = useMutation({
    mutationFn: (text: string) =>
      post<Explained>("/practice/explain", { text }),
  });
  const { reset: resetNote } = note;
  const { reset: resetExplain } = explain;
  const close = () => {
    choose(null);
    open("menu");
    resetNote();
    resetExplain();
  };
  const closing = useRef(close);
  closing.current = close;
  useEffect(() => closing.current(), [page]);
  useEffect(() => {
    let timer = 0;
    const look = () => {
      clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (held.current || document.activeElement?.closest(OURS)) return;
        const found = read(page);
        choose(found);
        resetNote();
        resetExplain();
      }, 250);
    };
    const keys = (e: KeyboardEvent) => {
      if (e.key === "Escape") closing.current();
      if (e.altKey && e.code === "KeyP" && first.current) {
        e.preventDefault();
        first.current.focus();
      }
    };
    document.addEventListener("selectionchange", look);
    document.addEventListener("keydown", keys);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("selectionchange", look);
      document.removeEventListener("keydown", keys);
    };
  }, [page, resetNote, resetExplain]);
  if (!chosen) return null;
  const long = chosen.text.length > 1000;
  const go = (path: string) => {
    close();
    navigate(path);
  };
  return (
    <div
      className="pr-select practice panel"
      role="dialog"
      aria-label={t.selected}
      style={{ left: chosen.x, top: mode === "menu" ? chosen.y : undefined }}
      data-open={mode !== "menu" || undefined}
    >
      <p className="pr-hidden" role="status">
        {t.shortcut}
      </p>
      {long ? (
        <p>{t.tooLong}</p>
      ) : (
        <div className="row">
          <button
            ref={first}
            aria-pressed={mode === "explain"}
            onClick={() => {
              open("explain");
              explain.mutate(chosen.text);
            }}
          >
            {t.explain}
          </button>
          <button
            disabled={note.isPending || note.isSuccess}
            onClick={() => note.mutate(chosen)}
          >
            {t.addNote}
          </button>
          <button aria-pressed={mode === "study"} onClick={() => open("study")}>
            {t.addStudy}
          </button>
          <button aria-label={t.close} onClick={close}>
            ×
          </button>
        </div>
      )}
      {note.isSuccess && <p role="status">{t.noted}</p>}
      {(note.error || explain.error) && (
        <p role="alert">{(note.error ?? explain.error)!.message}</p>
      )}
      {mode === "explain" && explain.data && (
        <div className="stack">
          {!explain.data.found.length && <p>{t.nothingExplains}</p>}
          {explain.data.found.map((found) => (
            <section key={found.idea} className="pr-answer">
              <div className="between">
                <strong>{found.name}</strong>
                <span className={"pr-" + found.state}>
                  {stateName[found.state]}
                </span>
              </div>
              {found.formula && (
                <Suspense fallback={<code>{found.formula}</code>}>
                  <Formula tex={found.formula} block />
                </Suspense>
              )}
              <p className="pr-text">{found.answer}</p>
              {found.more && <p className="muted">{found.more}</p>}
              <button
                className="pr-quiet"
                onClick={() => go("/practice?tab=known&idea=" + found.idea)}
              >
                {t.open}
              </button>
            </section>
          ))}
          {explain.data.found.length > 0 && (
            <p className="muted">{t.explainNoHelper}</p>
          )}
          {helpers && !(helpers.kind && helpers.explain) ? (
            <button
              className="pr-quiet"
              onClick={() => go("/practice?tab=helpers")}
            >
              {t.chooseHelper}
            </button>
          ) : (
            <Helper
              key={chosen.text}
              actions={["selection"]}
              text={chosen.text}
            />
          )}
        </div>
      )}
      {mode === "study" && (
        <StudyForm
          piece={{
            text: chosen.text,
            met_kind: chosen.met_kind,
            met: chosen.met,
            link: chosen.link,
          }}
          open={(id) => go("/practice?tab=known&idea=" + id)}
        />
      )}
    </div>
  );
}
