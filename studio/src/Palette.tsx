import {
  BookOpen,
  Clock,
  FolderOpen,
  Pencil,
  Pin,
  Plus,
  SquareTerminal,
  Workflow,
} from "lucide-react";
import { CommandDialog, CommandGroup, CommandItem } from "./ui/command";
import type { Project } from "./api";
import { notebookTitle, projectTitle } from "./names";
import { notebookList } from "./notebooks";
import { pinPath, recent } from "./pins";
import { groups, tool, tools, type Group } from "./tools";
import { useLayout } from "./useLayout";
import { useToolbox } from "./useToolbox";

const preparation = {
  pipeline: "Review the Bybit quick start",
  acquisition: "Plan an archive download",
  import: "Import a local recording",
  registration: "Register a recording",
  normalize: "Normalize archives and manage profiles",
  merge: "Merge event streams",
  convert: "Configure optional conversion",
};

/** Ctrl K only navigates. Anything that writes is reviewed on its own page. */
export default function Palette({
  open,
  setOpen,
  scope,
  project,
  projects,
  navigate,
  openProject,
  editSidebar,
}: {
  open: boolean;
  setOpen: (open: boolean) => void;
  scope: string;
  project: string;
  projects: Project[];
  navigate: (path: string) => void;
  openProject: (id: string) => void;
  editSidebar: () => void;
}) {
  const layout = useLayout();
  const toolbox = useToolbox(open);
  const chosen = projects.find((p) => p.id === project);
  const visited = open ? recent(scope) : [];
  return (
    <CommandDialog open={open} onOpenChange={setOpen}>
      {!!layout.pins.length && (
        <CommandGroup heading="Pinned">
          {layout.pins.map((pin) => (
            <CommandItem
              key={pin.kind + pin.project + pin.key}
              value={`pinned ${pin.label} ${pin.kind} ${pin.project} ${pin.key}`}
              onSelect={() => {
                if (pin.kind === "study" && pin.project)
                  openProject(pin.project);
                navigate(pinPath(pin));
              }}
            >
              <Pin /> {pin.label}
              <small className="muted">{pin.kind}</small>
            </CommandItem>
          ))}
        </CommandGroup>
      )}
      {!!visited.length && (
        <CommandGroup heading="Recent">
          {visited.map((item) => (
            <CommandItem
              key={item.path}
              value={"recent " + item.label + " " + item.path}
              onSelect={() => navigate(item.path)}
            >
              <Clock /> {item.label}
              <small className="muted">{item.kind}</small>
            </CommandItem>
          ))}
        </CommandGroup>
      )}
      {(Object.keys(groups) as Group[])
        .filter((group) => group !== "apps")
        .map((group) => (
          <CommandGroup heading={groups[group]} key={group}>
            {tools
              .filter((item) => item.group === group && item.kind !== "app")
              .map(({ id, path, name, icon: Icon }) => (
                <CommandItem key={id} onSelect={() => navigate(path)}>
                  <Icon /> {name}
                </CommandItem>
              ))}
          </CommandGroup>
        ))}
      <CommandGroup heading="Apps">
        {tools
          .filter((item) => item.kind === "app")
          .map(({ id, path, name, icon: Icon }) => (
            <CommandItem key={id} onSelect={() => navigate(path)}>
              <Icon /> {name}
            </CommandItem>
          ))}
      </CommandGroup>
      <CommandGroup heading="Actions">
        <CommandItem onSelect={() => navigate("/notebooks?new")}>
          <Plus /> New notebook
        </CommandItem>
        <CommandItem onSelect={editSidebar}>
          <Pencil /> Edit sidebar
        </CommandItem>
        <CommandItem onSelect={() => navigate("/tools")}>
          <FolderOpen /> Show all tools
        </CommandItem>
        {toolbox.data?.apps
          .filter((item) => item.openable)
          .map((item) => (
            <CommandItem
              key={item.id}
              onSelect={() =>
                navigate(
                  "/toolbox?app=" +
                    item.id +
                    (chosen ? "&project=" + chosen.id : ""),
                )
              }
            >
              <SquareTerminal /> Open project in {tool(item.id)?.name}
            </CommandItem>
          ))}
      </CommandGroup>
      {projects.some((p) => p.notebooks.length) && (
        <CommandGroup heading="Notebooks">
          {notebookList(projects).map((item) => (
            <CommandItem
              key={item.project.id + item.file}
              value={`notebook ${notebookTitle(item.name)} ${item.project.name} ${item.name}`}
              onSelect={() =>
                navigate(
                  pinPath({
                    kind: "notebook",
                    key: item.file,
                    project: item.project.id,
                    label: item.name,
                  }),
                )
              }
            >
              <BookOpen /> {notebookTitle(item.name)}
              <small className="muted">{projectTitle(item.project)}</small>
            </CommandItem>
          ))}
        </CommandGroup>
      )}
      <CommandGroup heading="Prepare historical data">
        {Object.entries(preparation).map(([family, action]) => (
          <CommandItem
            key={family}
            keywords={[family]}
            onSelect={() =>
              navigate(
                "/workflows?family=" +
                  family +
                  (family === "pipeline" ? "&recipe=bybit_quickstart" : ""),
              )
            }
          >
            <Workflow />
            {action}
          </CommandItem>
        ))}
      </CommandGroup>
      {projects.length ? (
        <CommandGroup heading="Open project">
          {projects.map((p) => (
            <CommandItem
              key={p.id}
              value={"project " + p.name}
              onSelect={() => {
                openProject(p.id);
                navigate("/projects/" + p.id);
              }}
            >
              <FolderOpen />
              {p.name}
            </CommandItem>
          ))}
        </CommandGroup>
      ) : null}
    </CommandDialog>
  );
}
