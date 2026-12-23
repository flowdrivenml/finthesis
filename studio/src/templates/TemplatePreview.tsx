import { useState, type KeyboardEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  MoreHorizontal,
  Plus,
  Star,
  Files,
  X,
} from "lucide-react";
import { post } from "../api";
import { label } from "../notebooks";
import { DependencyPanel } from "./DependencyPanel";
import { CopyButton } from "./highlight";
import { NotebookView } from "./NotebookView";
import { SourceView } from "./SourceView";
import {
  category,
  identity,
  origins,
  selection,
  type Item,
  type Preview,
} from "./model";

const tabs = ["Notebook", "Source", "Environment"] as const;
type Tab = (typeof tabs)[number];

export type Action = "edit" | "metadata" | "rename" | "delete";

function exportSource(item: Item, source: string) {
  const url = URL.createObjectURL(new Blob([source], { type: "text/plain" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = item.name + (item.editor === "marimo" ? ".py" : ".ipynb");
  link.click();
  URL.revokeObjectURL(url);
}

export function TemplatePreview({
  item,
  project,
  environment,
  favorite,
  toggleFavorite,
  previous,
  next,
  close,
  use,
  duplicate,
  act,
  navigate,
  restoreFocus,
}: {
  item: Item;
  project: string;
  environment: string;
  favorite: boolean;
  toggleFavorite: () => void;
  previous?: () => void;
  next?: () => void;
  close: () => void;
  use: (environment: string) => void;
  duplicate: () => void;
  act: (action: Action) => void;
  navigate: (path: string) => void;
  restoreFocus: () => void;
}) {
  const [tab, setTab] = useState<Tab>("Notebook");
  const [full, setFull] = useState(false);
  const [chosen, choose] = useState(item.preferred_environment || environment);
  const [Icon, name] = [category(item)[1], category(item)[0]];
  const preview = useQuery({
    queryKey: [
      "templates",
      "notebook",
      project,
      item.editor,
      item.reference,
      item.fingerprint,
    ],
    queryFn: () =>
      post<Preview>("/templates/notebook", selection(item, project)),
    retry: false,
    staleTime: Infinity,
  });
  function keys(event: KeyboardEvent) {
    const target = event.target as HTMLElement;
    if (target.closest("input,select,textarea,pre,[role=tablist],.tpl-table"))
      return;
    if (event.key === "ArrowLeft") previous?.();
    if (event.key === "ArrowRight") next?.();
  }
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content
          className={"tpl-preview" + (full ? " full" : "")}
          data-category={item.category}
          onKeyDown={keys}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            restoreFocus();
          }}
        >
          <header>
            <span className="tpl-icon">
              <Icon />
            </span>
            <div className="tpl-heading">
              <Dialog.Title>{item.title}</Dialog.Title>
              <Dialog.Description>
                {item.description || "No description yet."}
              </Dialog.Description>
              <p className="tpl-facts">
                <span className="tpl-badge">{label[item.editor]}</span>
                <span className="tpl-category">{name}</span>
                <span>{origins[item.scope]}</span>
                <span>
                  {item.cells} {item.cells === 1 ? "cell" : "cells"}
                </span>
                {item.modified && (
                  <span>
                    Modified{" "}
                    {new Date(item.modified * 1000).toLocaleDateString()}
                  </span>
                )}
              </p>
            </div>
            <div className="tpl-actions">
              <button
                type="button"
                className="primary"
                onClick={() => use(chosen)}
              >
                <Plus />
                Use template
              </button>
              <button type="button" onClick={duplicate}>
                <Files />
                Duplicate
              </button>
              <button
                type="button"
                className="icon"
                aria-pressed={favorite}
                aria-label="Favorite"
                onClick={toggleFavorite}
              >
                <Star fill={favorite ? "currentColor" : "none"} />
              </button>
              <details className="tpl-menu">
                <summary aria-label="More actions">
                  <MoreHorizontal size={18} />
                </summary>
                <div>
                  <button
                    type="button"
                    disabled={!preview.data}
                    onClick={() =>
                      preview.data && exportSource(item, preview.data.source)
                    }
                  >
                    Export file
                  </button>
                  {item.scope !== "builtin" && (
                    <>
                      <button type="button" onClick={() => act("edit")}>
                        Edit notebook
                      </button>
                      <button type="button" onClick={() => act("metadata")}>
                        Edit details
                      </button>
                      <button type="button" onClick={() => act("rename")}>
                        Rename
                      </button>
                      <button type="button" onClick={() => act("delete")}>
                        Delete
                      </button>
                    </>
                  )}
                </div>
              </details>
              <button
                type="button"
                className="icon tpl-fullscreen"
                aria-label={full ? "Exit fullscreen" : "Expand to fullscreen"}
                onClick={() => setFull(!full)}
              >
                {full ? <Minimize2 /> : <Maximize2 />}
              </button>
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="icon"
                  aria-label="Close preview"
                >
                  <X />
                </button>
              </Dialog.Close>
            </div>
          </header>
          <nav>
            <div
              role="tablist"
              aria-label="Preview"
              onKeyDown={(event) => {
                const step =
                  event.key === "ArrowRight"
                    ? 1
                    : event.key === "ArrowLeft"
                      ? -1
                      : 0;
                if (!step) return;
                const to =
                  tabs[(tabs.indexOf(tab) + step + tabs.length) % tabs.length];
                setTab(to);
                document.getElementById("tpl-tab-" + to)?.focus();
              }}
            >
              {tabs.map((value) => (
                <button
                  key={value}
                  id={"tpl-tab-" + value}
                  type="button"
                  role="tab"
                  aria-selected={tab === value}
                  aria-controls="tpl-panel"
                  tabIndex={tab === value ? 0 : -1}
                  onClick={() => setTab(value)}
                >
                  {value}
                </button>
              ))}
            </div>
            <div className="row">
              {preview.data && tab === "Notebook" && (
                <CopyButton
                  text={preview.data.cells
                    .filter((c) => c.kind === "code")
                    .map((c) => c.source)
                    .join("\n\n")}
                  label="Copy all code"
                  caption="Copy all code"
                />
              )}
              <button
                type="button"
                className="icon"
                aria-label="Previous template"
                disabled={!previous}
                onClick={previous}
              >
                <ChevronLeft />
              </button>
              <button
                type="button"
                className="icon"
                aria-label="Next template"
                disabled={!next}
                onClick={next}
              >
                <ChevronRight />
              </button>
            </div>
          </nav>
          <div
            id="tpl-panel"
            role="tabpanel"
            aria-labelledby={"tpl-tab-" + tab}
            className="tpl-body"
            key={identity(item) + tab}
          >
            {tab === "Environment" ? (
              <DependencyPanel
                item={item}
                project={project}
                environment={chosen}
                choose={choose}
                navigate={navigate}
              />
            ) : preview.error ? (
              <p role="alert">{preview.error.message}</p>
            ) : !preview.data ? (
              <p role="status">Loading preview…</p>
            ) : tab === "Source" ? (
              <SourceView preview={preview.data} />
            ) : (
              <NotebookView preview={preview.data} />
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
