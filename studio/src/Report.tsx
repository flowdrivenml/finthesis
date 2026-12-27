/** "Report a problem", from the Help menu and from every error message. */
import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { Context, Project } from "./api";
import {
  cleanError,
  environment,
  kinds,
  link,
  OPEN,
  SECURITY_ADDRESS,
  type Kind,
  type Report as Draft,
} from "./report.ts";
import { resolvePage, tool } from "./tools";
import "./Report.css";

const BUTTON = "report-link";

/** Give each error message its own report button, whichever page drew it. */
function useErrorButtons(open: (error: Element) => void) {
  useEffect(() => {
    function add() {
      for (const alert of document.querySelectorAll('[role="alert"]')) {
        if (
          alert.closest(".report-dialog") ||
          alert.querySelector(`.${BUTTON}`)
        )
          continue;
        const button = document.createElement("button");
        button.type = "button";
        button.className = BUTTON;
        button.textContent = "Report a problem";
        button.onclick = () => open(alert);
        alert.append(button);
      }
    }
    add();
    const observer = new MutationObserver(add);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      document.querySelectorAll(`.${BUTTON}`).forEach((b) => b.remove());
    };
  }, []);
}

export function Report() {
  const client = useQueryClient();
  const [draft, edit] = useState<Draft>();
  // Inside a native dialog, the report must be drawn within it to be usable.
  const [within, setWithin] = useState<HTMLElement>();
  const [copied, setCopied] = useState(false);

  function start(error?: Element) {
    const projects = client
      .getQueriesData<Project[]>({ queryKey: ["projects"] })
      .flatMap(([, data]) => data ?? []);
    const user = client.getQueryData<{ username?: string }>([
      "discover",
      "login",
    ])?.username;
    const names = [
      ...projects.flatMap((p) => [
        p.name,
        ...p.notebooks.map((n) =>
          n.replace(/^notebooks\//, "").replace(/\.(py|ipynb)$/, ""),
        ),
      ]),
      ...(user ? [user] : []),
    ].flatMap((name) => [name, name.replaceAll("_", " ")]);
    const copy = error?.cloneNode(true) as Element | undefined;
    copy?.querySelectorAll("button, a").forEach((e) => e.remove());
    const resolved = resolvePage(location.pathname);
    const page = tool(resolved?.page ?? "")?.name ?? "Home";
    setWithin(error?.closest("dialog") ?? undefined);
    setCopied(false);
    edit({
      kind: "problem",
      title: "",
      happened: copy?.textContent
        ? "Studio showed: " + cleanError(copy.textContent.trim(), names)
        : "",
      expected: "",
      steps: "",
      details: environment(
        client.getQueryData<Context>(["context"])?.version ?? "unknown",
        navigator.userAgent,
        page,
      ),
    });
  }
  useErrorButtons(start);
  useEffect(() => {
    const open = () => start();
    addEventListener(OPEN, open);
    return () => removeEventListener(OPEN, open);
  }, []);
  if (!draft) return null;
  const set = (part: Partial<Draft>) => {
    setCopied(false);
    edit({ ...draft, ...part });
  };
  const out = link(draft);
  return (
    <Dialog.Root open onOpenChange={(open) => !open && edit(undefined)}>
      <Dialog.Portal container={within}>
        <Dialog.Overlay className="report-overlay" />
        <Dialog.Content className="report-dialog panel pad stack">
          <Dialog.Title>Report a problem</Dialog.Title>
          <Dialog.Description className="muted">
            Studio posts nothing. You read the report on GitHub and submit it
            there.
          </Dialog.Description>
          <label>
            Kind
            <select
              value={draft.kind}
              onChange={(e) => set({ kind: e.target.value as Kind })}
            >
              {Object.entries(kinds).map(([key, [name]]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Title
            <input
              value={draft.title}
              onChange={(e) => set({ title: e.target.value })}
            />
          </label>
          {(
            [
              ["happened", "What happened"],
              ["expected", "What you expected"],
              ["steps", "Steps"],
            ] as const
          ).map(([key, name]) => (
            <label key={key}>
              {name}
              <textarea
                rows={3}
                value={draft[key]}
                onChange={(e) => set({ [key]: e.target.value })}
              />
            </label>
          ))}
          <label>
            Added by Studio. Edit or remove it.
            <textarea
              rows={2}
              value={draft.details}
              onChange={(e) => set({ details: e.target.value })}
            />
          </label>
          <details>
            <summary>What GitHub will receive</summary>
            <pre>{out.text || "Nothing yet."}</pre>
          </details>
          {out.long && (
            <p role="status">
              This is too long for a link. Copy the text, open the empty form
              and paste it there.
            </p>
          )}
          <div className="row">
            {out.long && (
              <button
                type="button"
                onClick={() =>
                  void navigator.clipboard
                    .writeText(out.text)
                    .then(() => setCopied(true))
                }
              >
                {copied ? "Copied" : "Copy text"}
              </button>
            )}
            <a
              className="button primary"
              href={out.address}
              target="_blank"
              rel="noreferrer"
            >
              {out.long ? "Open an empty form" : "Continue on GitHub"}
            </a>
            <Dialog.Close asChild>
              <button type="button">Close</button>
            </Dialog.Close>
          </div>
          <p className="muted">
            A security problem?{" "}
            <a href={SECURITY_ADDRESS} target="_blank" rel="noreferrer">
              Report it privately
            </a>
            .
          </p>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
