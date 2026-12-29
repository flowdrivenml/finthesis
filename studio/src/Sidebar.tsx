import { Fragment, useState } from "react";
import {
  CircleHelp,
  GripVertical,
  LayoutGrid,
  ChevronDown,
  ChevronUp,
  Pencil,
  X,
} from "lucide-react";
import { addSection, moveTool, stepTool, unpinTool } from "./layout";
import { openContainer } from "./containers";
import { openService } from "./services";
import { tool, type Tool } from "./tools";
import type { useLayout } from "./useLayout";
import type { Project } from "./api";
import PinnedNav from "./PinnedNav";
import DataSourcesMenu from "./DataSourcesMenu";
import Flyout from "./discover/Flyout";
import SidebarExtras from "./SidebarExtras";
import PracticeCount from "./practice/Count";
import "./Sidebar.css";

type Props = {
  layout: ReturnType<typeof useLayout>;
  active: string | undefined;
  project: string;
  navigate: (path: string) => void;
  editing: boolean;
  edit: (on: boolean) => void;
  projects: Project[] | undefined;
  openProject: (id: string) => void;
  /** The data environment, which Discover's saved choices are kept under. */
  scope: string;
};

function plain(event: React.MouseEvent) {
  if (event.metaKey || event.ctrlKey) return false;
  event.preventDefault();
  return true;
}

export default function Sidebar(props: Props) {
  const { layout, active, project, navigate, editing, edit } = props;
  const [dragged, drag] = useState("");
  const { sections, arrange } = layout;
  // A tool that no longer exists stays in the saved file and is not drawn.
  const known = (ids: string[]) =>
    ids.map(tool).filter((item): item is Tool => !!item);
  const link = ({ id, name, icon: Icon, path, kind }: Tool) => (
    <a
      href={path}
      key={id}
      aria-label={name}
      title={name}
      aria-current={active === id ? "page" : undefined}
      onClick={(e) => {
        if (!plain(e)) return;
        if (kind === "service") openService(id, project, () => navigate(path));
        else if (kind === "container")
          openContainer(id, (reason) =>
            navigate(path + (reason === "notice" ? "&notice=1" : "")),
          );
        else navigate(path);
      }}
    >
      <Icon />
      <span>{name}</span>
      {id === "practice" && <PracticeCount />}
    </a>
  );
  const drop = (section: string, before?: string) => ({
    onDragOver: (e: React.DragEvent) => dragged && e.preventDefault(),
    onDrop: (e: React.DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (dragged) arrange(moveTool(sections, dragged, section, before));
      drag("");
    },
  });
  return (
    <nav aria-label="Workspace">
      {!editing &&
        // Never show the default sidebar in place of one still loading.
        !layout.loading &&
        sections.map((section) => {
          const items = known(section.tools);
          const old = items.find((item) => item.replaced);
          return items.length ? (
            <section key={section.id}>
              <div className="eyebrow">{section.name}</div>
              {items.map((item) => (
                <Fragment key={item.id}>
                  {item === old && (
                    <div className="sb-old">
                      Current tools <small>Will be replaced</small>
                    </div>
                  )}
                  {item.id === "discover" ? (
                    <Flyout scope={props.scope} navigate={navigate}>
                      {link(item)}
                    </Flyout>
                  ) : item.id === "data-sources" ? (
                    <DataSourcesMenu item={item} navigate={navigate} />
                  ) : (
                    link(item)
                  )}
                </Fragment>
              ))}
            </section>
          ) : null;
        })}
      {!editing && <PinnedNav {...props} editing={false} />}
      {editing && (
        <>
          {sections.map((section) => (
            <section
              key={section.id}
              className="sb-edit"
              aria-label={section.name + " section"}
              {...drop(section.id)}
            >
              <div className="row">
                <input
                  aria-label={"Name of section " + section.name}
                  defaultValue={section.name}
                  maxLength={40}
                  key={section.name}
                  onBlur={(e) => {
                    const name = e.target.value.trim();
                    if (name && name !== section.name)
                      arrange(
                        sections.map((s) =>
                          s.id === section.id ? { ...s, name } : s,
                        ),
                      );
                    else e.target.value = section.name;
                  }}
                  onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                />
                <button
                  className="icon"
                  aria-label={"Remove section " + section.name}
                  onClick={() =>
                    arrange(sections.filter((s) => s.id !== section.id))
                  }
                >
                  <X />
                </button>
              </div>
              <ul>
                {known(section.tools).map(({ id, name }) => (
                  <li
                    key={id}
                    draggable
                    onDragStart={(e) => {
                      drag(id);
                      e.dataTransfer.setData("text/plain", id);
                    }}
                    onDragEnd={() => drag("")}
                    {...drop(section.id, id)}
                  >
                    <GripVertical aria-hidden="true" />
                    <span>{name}</span>
                    <button
                      className="icon"
                      aria-label={"Move " + name + " up"}
                      onClick={() => arrange(stepTool(sections, id, -1))}
                    >
                      <ChevronUp />
                    </button>
                    <button
                      className="icon"
                      aria-label={"Move " + name + " down"}
                      onClick={() => arrange(stepTool(sections, id, 1))}
                    >
                      <ChevronDown />
                    </button>
                    <button
                      className="icon"
                      aria-label={"Unpin " + name}
                      onClick={() => arrange(unpinTool(sections, id))}
                    >
                      <X />
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <PinnedNav {...props} editing />
          <SidebarExtras layout={layout} projects={props.projects} />
          <button
            disabled={sections.length >= 12}
            onClick={() => arrange(addSection(sections))}
          >
            Add section
          </button>
          <button onClick={() => arrange(null)}>Reset</button>
          <button className="primary" onClick={() => edit(false)}>
            Done
          </button>
        </>
      )}
      <div className="sb-end">
        {layout.loaded && !layout.noted && (
          <div className="sb-note" role="note">
            <p>
              MLflow, Optuna, Storage, Diagnostics and Run history are in Edit
              sidebar and Ctrl K.
            </p>
            <button onClick={layout.dismissNote}>Got it</button>
          </div>
        )}
        <a
          href="/apps"
          aria-label="Apps"
          title="Apps"
          aria-current={active === "toolbox" ? "page" : undefined}
          onClick={(e) => plain(e) && navigate("/apps")}
        >
          <LayoutGrid />
          <span>Apps</span>
        </a>
        {!editing && (
          <button
            className="sb-action"
            aria-label="Edit sidebar"
            title="Edit sidebar"
            onClick={() => edit(true)}
          >
            <Pencil />
            <span>Edit sidebar</span>
          </button>
        )}
        <a
          className="manual"
          href="https://flowdrivenml.github.io/finthesis/"
          target="_blank"
          rel="noreferrer"
        >
          <CircleHelp />
          <span>Documentation</span>
        </a>
      </div>
    </nav>
  );
}
