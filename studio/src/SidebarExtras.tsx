import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import type { Project } from "./api";
import { pinnedTools, pinTool, presets, unpinTool } from "./layout";
import { projectTitle } from "./names";
import { PinButton } from "./PinButton";
import { tools } from "./tools";
import type { useLayout } from "./useLayout";
import "./Apps.css";

/** Ready layouts, Studio's pages and project pins, part of Edit sidebar. */
export default function SidebarExtras({
  layout,
  projects,
}: {
  layout: ReturnType<typeof useLayout>;
  projects: Project[] | undefined;
}) {
  const [asked, ask] = useState("");
  const pinned = pinnedTools(layout.sections);
  const current = JSON.stringify(layout.sections);
  const apply = (id: string) => {
    layout.arrange(presets.find((p) => p.id === id)!.sections());
    ask("");
  };
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild>
        <button>Layouts and pages</button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content
          className="app-dialog panel pad stack"
          aria-describedby={undefined}
        >
          <Dialog.Title asChild>
            <h2>Layouts and pages</h2>
          </Dialog.Title>
          {layout.error && <p role="alert">{layout.error.message}</p>}
          <section className="stack" aria-labelledby="layouts">
            <h3 id="layouts">Sidebar layout</h3>
            <div className="sb-presets">
              {presets.map((preset) => (
                <button
                  key={preset.id}
                  aria-pressed={JSON.stringify(preset.sections()) === current}
                  onClick={() =>
                    // Ask only before replacing an arrangement the user made.
                    layout.customised &&
                    !presets.some(
                      (p) => JSON.stringify(p.sections()) === current,
                    )
                      ? ask(preset.id)
                      : apply(preset.id)
                  }
                >
                  <strong>{preset.name}</strong>
                  <span className="muted">{preset.about}</span>
                </button>
              ))}
            </div>
            {asked && (
              <div className="row" role="alert">
                <p>
                  Replace your own sidebar layout with{" "}
                  {presets.find((p) => p.id === asked)!.name}?
                </p>
                <button className="primary" onClick={() => apply(asked)}>
                  Replace layout
                </button>
                <button onClick={() => ask("")}>Keep mine</button>
              </div>
            )}
          </section>
          <section aria-labelledby="pages">
            <h3 id="pages">Studio pages</h3>
            <ul className="sb-choices">
              {tools
                .filter((item) => item.kind !== "app")
                .map((item) => (
                  <li key={item.id}>
                    <span>{item.name}</span>
                    <button
                      aria-pressed={pinned.has(item.id)}
                      aria-label={
                        (pinned.has(item.id) ? "Unpin " : "Pin ") + item.name
                      }
                      onClick={() =>
                        layout.arrange(
                          pinned.has(item.id)
                            ? unpinTool(layout.sections, item.id)
                            : pinTool(layout.sections, item.id),
                        )
                      }
                    >
                      {pinned.has(item.id) ? "Pinned" : "Pin"}
                    </button>
                  </li>
                ))}
            </ul>
          </section>
          {!!projects?.length && (
            <section aria-labelledby="work">
              <h3 id="work">Your projects</h3>
              <ul className="sb-choices">
                {projects.map((item) => (
                  <li key={item.id}>
                    <span>{projectTitle(item, projects)}</span>
                    <PinButton
                      target={{
                        kind: "project",
                        key: item.id,
                        project: "",
                        label: projectTitle(item, projects),
                      }}
                    />
                  </li>
                ))}
              </ul>
            </section>
          )}
          <div className="row">
            <Dialog.Close asChild>
              <button>Close</button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
