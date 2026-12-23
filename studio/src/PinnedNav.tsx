import {
  ChevronDown,
  ChevronUp,
  Database,
  FlaskConical,
  FolderOpen,
  BookOpen,
  Workflow,
  X,
} from "lucide-react";
import type { Project } from "./api";
import { pinPath } from "./pins";
import { useGone } from "./usePinned";
import type { useLayout } from "./useLayout";

const icons = {
  project: FolderOpen,
  notebook: BookOpen,
  dataset: Database,
  recipe: Workflow,
  study: FlaskConical,
};

/** The user's own work, below the tool sections. */
export default function PinnedNav({
  layout,
  projects,
  editing,
  navigate,
  openProject,
}: {
  layout: ReturnType<typeof useLayout>;
  projects: Project[] | undefined;
  editing: boolean;
  navigate: (path: string) => void;
  openProject: (id: string) => void;
}) {
  const gone = useGone(layout.pins, projects);
  if (!layout.pins.length) return null;
  return (
    <section className={editing ? "sb-edit" : ""} aria-label="Pinned work">
      <div className="eyebrow">Pinned</div>
      <ul className="sb-pins">
        {layout.pins.map((pin) => {
          const Icon = icons[pin.kind];
          const missing = gone(pin);
          const here = location.pathname + location.search === pinPath(pin);
          return (
            <li key={pin.kind + pin.project + pin.key}>
              {missing ? (
                <span className="sb-gone">
                  <Icon aria-hidden="true" />
                  <span>
                    {pin.label} <small>not found</small>
                  </span>
                </span>
              ) : (
                <a
                  href={pinPath(pin)}
                  title={pin.label}
                  aria-label={pin.label}
                  aria-current={here ? "page" : undefined}
                  onClick={(e) => {
                    if (e.metaKey || e.ctrlKey) return;
                    e.preventDefault();
                    if (pin.kind === "study" && pin.project)
                      openProject(pin.project);
                    navigate(pinPath(pin));
                  }}
                >
                  <Icon />
                  <span>{pin.label}</span>
                </a>
              )}
              {editing && (
                <>
                  <button
                    className="icon"
                    aria-label={"Move " + pin.label + " up"}
                    onClick={() => layout.pin(pin, "up")}
                  >
                    <ChevronUp />
                  </button>
                  <button
                    className="icon"
                    aria-label={"Move " + pin.label + " down"}
                    onClick={() => layout.pin(pin, "down")}
                  >
                    <ChevronDown />
                  </button>
                </>
              )}
              {(editing || missing) && (
                <button
                  className="icon"
                  aria-label={"Unpin " + pin.label}
                  onClick={() => layout.pin(pin, "unpin")}
                >
                  <X />
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
