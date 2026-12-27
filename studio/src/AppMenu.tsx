import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Ellipsis } from "lucide-react";
import { api } from "./api";
import { withProject, type AppItem, type OpenPlan } from "./apps";
import { pinnedTools, pinTool, unpinTool } from "./layout";
import { tool } from "./tools";
import type { useLayout } from "./useLayout";

/** Pinning, what Studio sets when opening, and the official website. */
export function AppMenu({
  app,
  project,
  layout,
  add,
  children,
}: {
  app: AppItem;
  project: string;
  layout: ReturnType<typeof useLayout>;
  add: () => void;
  children?: React.ReactNode;
}) {
  const box = useRef<HTMLDetailsElement>(null);
  const [wanted, setWanted] = useState(false);
  const starts =
    app.action === "open" &&
    app.opens !== "service" &&
    app.opens !== "container" &&
    app.opens !== "notebook";
  const plan = useQuery({
    queryKey: ["apps", "settings", app.id, project],
    queryFn: ({ signal }) =>
      api<OpenPlan>(withProject(`/apps/${app.id}/settings`, project), signal),
    enabled: wanted,
    staleTime: 0,
  });
  // Only listed tools can be pinned: saved sidebars refer to them by ID.
  const pinnable = !!tool(app.id);
  const pinned = pinnedTools(layout.sections).has(app.id);
  if (!pinnable && !starts && !app.website && !app.package) return null;
  const close = () => {
    if (box.current) box.current.open = false;
    setWanted(false);
  };
  return (
    <details
      className="app-menu"
      ref={box}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) close();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        close();
        box.current?.querySelector("summary")?.focus();
      }}
    >
      <summary aria-label={"More about " + app.name}>
        <Ellipsis />
      </summary>
      <div className="app-menu-list">
        {pinnable && (
          <button
            disabled={!layout.loaded}
            onClick={() => {
              layout.arrange(
                pinned
                  ? unpinTool(layout.sections, app.id)
                  : pinTool(layout.sections, app.id),
              );
              close();
            }}
          >
            {pinned ? "Unpin from sidebar" : "Pin to sidebar"}
          </button>
        )}
        {children}
        {app.package && (
          <button
            onClick={() => {
              close();
              add();
            }}
          >
            Add to an environment…
          </button>
        )}
        {starts && (
          <button aria-expanded={wanted} onClick={() => setWanted(!wanted)}>
            What Studio sets
          </button>
        )}
        {app.website && (
          <a href={app.website} target="_blank" rel="noreferrer">
            Official website
          </a>
        )}
        {wanted && plan.error && <p role="alert">{plan.error.message}</p>}
        {wanted && plan.data && (
          <div className="app-plan">
            <dl>
              <dt>Program</dt>
              <dd>{plan.data.program}</dd>
              <dt>Folder</dt>
              <dd>{plan.data.folder}</dd>
              {plan.data.settings.map((setting) => (
                <div key={setting.name}>
                  <dt>{setting.name}</dt>
                  <dd>{setting.value}</dd>
                </div>
              ))}
            </dl>
            {plan.data.notes.map((note) => (
              <p className="muted" key={note}>
                {note}
              </p>
            ))}
          </div>
        )}
      </div>
    </details>
  );
}
