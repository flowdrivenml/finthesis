/** Every Studio tool, once. The sidebar, the command palette and later views
 * all read this list, so a new page is registered here and nowhere else. */
import {
  BookMarked,
  BookOpen,
  Boxes,
  Compass,
  Database,
  FlaskConical,
  FolderOpen,
  Globe2,
  HardDrive,
  History,
  House,
  LayoutTemplate,
  Settings2,
  SlidersHorizontal,
  Stethoscope,
  SquareTerminal,
  CodeXml,
  Wrench,
  AppWindow,
  Workflow,
  type LucideIcon,
} from "lucide-react";

export const groups = {
  research: "Research",
  data: "Data",
  experiments: "Experiments",
  apps: "Apps",
  system: "System",
};
export type Group = keyof typeof groups;

export type Tool = {
  /** Stable: saved layouts refer to tools by this. */
  id: string;
  name: string;
  description: string;
  icon: LucideIcon;
  group: Group;
  /** A service page also starts its own local server on request. */
  /** An app is reached through the Toolbox. */
  kind: "page" | "service" | "app";
  path: string;
  /** Older URLs that still open this tool. */
  aliases?: string[];
  view: string;
  title?: string;
  defaultPinned: boolean;
};

function app(
  id: string,
  name: string,
  description: string,
  icon: LucideIcon,
): Tool {
  return {
    id,
    name,
    description,
    icon,
    group: "apps",
    kind: "app",
    path: "/toolbox?app=" + id,
    view: "Toolbox",
    defaultPinned: false,
  };
}

export const tools: Tool[] = [
  {
    id: "home",
    name: "Home",
    description: "Continue where you stopped",
    icon: House,
    group: "research",
    kind: "page",
    path: "/home",
    aliases: ["/", "/overview"],
    view: "Overview",
    defaultPinned: true,
  },
  {
    id: "notebooks",
    name: "Notebooks",
    description: "All your notebooks",
    icon: BookOpen,
    group: "research",
    kind: "page",
    path: "/notebooks",
    view: "Notebooks",
    defaultPinned: true,
  },
  {
    id: "templates",
    name: "Templates",
    description: "Start from something ready",
    icon: LayoutTemplate,
    group: "research",
    kind: "page",
    path: "/templates",
    view: "Templates",
    defaultPinned: true,
  },
  {
    id: "projects",
    name: "Projects",
    description: "Organized research",
    icon: FolderOpen,
    group: "research",
    kind: "page",
    path: "/projects",
    view: "Projects",
    defaultPinned: true,
  },
  {
    id: "environments",
    name: "Environments",
    description: "Python versions and packages",
    icon: Boxes,
    group: "research",
    kind: "page",
    path: "/environments",
    view: "Environments",
    defaultPinned: true,
  },
  {
    id: "discover",
    name: "Discover",
    description: "Libraries and repositories for research",
    icon: Compass,
    group: "research",
    kind: "page",
    path: "/discover",
    view: "Discover",
    defaultPinned: true,
  },
  {
    id: "datasets",
    name: "Datasets",
    description: "Browse prepared data",
    icon: Database,
    group: "data",
    kind: "page",
    path: "/datasets",
    view: "Datasets",
    defaultPinned: true,
  },
  {
    id: "markets",
    name: "Markets",
    description: "Exchanges and instruments",
    icon: Globe2,
    group: "data",
    kind: "page",
    path: "/markets",
    aliases: ["/catalogue"],
    view: "Inventory",
    defaultPinned: true,
  },
  {
    id: "schemas",
    name: "Schemas",
    description: "Data formats",
    icon: BookMarked,
    group: "data",
    kind: "page",
    path: "/schemas",
    view: "CanonicalSchemas",
    title: "Canonical schemas",
    defaultPinned: false,
  },
  {
    id: "workflows",
    name: "Workflows",
    description: "Download and prepare data",
    icon: Workflow,
    group: "data",
    kind: "page",
    path: "/workflows",
    view: "Operations",
    defaultPinned: true,
  },
  {
    id: "mlflow",
    name: "MLflow",
    description: "Track experiments",
    icon: FlaskConical,
    group: "experiments",
    kind: "service",
    path: "/mlflow",
    view: "Tracking",
    defaultPinned: false,
  },
  {
    id: "optuna",
    name: "Optuna",
    description: "Search for better parameters",
    icon: SlidersHorizontal,
    group: "experiments",
    kind: "service",
    path: "/optuna",
    view: "Tracking",
    defaultPinned: false,
  },
  {
    id: "toolbox",
    name: "Toolbox",
    description: "Editors, terminals and other apps",
    icon: Wrench,
    group: "research",
    kind: "page",
    path: "/toolbox",
    view: "Toolbox",
    defaultPinned: false,
  },
  app("marimo", "marimo", "Interactive notebooks", BookOpen),
  app("jupyterlab", "JupyterLab", "Classic notebooks", BookOpen),
  app("vscode", "VS Code", "General code editor", CodeXml),
  app("cursor", "Cursor", "Editor with AI help", CodeXml),
  app("neovim", "Neovim", "Editor in the terminal", CodeXml),
  app(
    "terminal",
    "Default terminal",
    "Your shell in a project",
    SquareTerminal,
  ),
  app("ghostty", "Ghostty", "Fast terminal", SquareTerminal),
  app("konsole", "Konsole", "KDE terminal", SquareTerminal),
  app("tmux", "tmux", "Keep terminals running", AppWindow),
  app("lazygit", "Lazygit", "See and manage changes", AppWindow),
  app("duckdb", "DuckDB", "Query data with SQL", AppWindow),
  app("quarto", "Quarto", "Write research reports", AppWindow),
  app("typst", "Typst", "Write scientific papers", AppWindow),
  {
    id: "storage",
    name: "Storage",
    description: "Files on this computer",
    icon: HardDrive,
    group: "system",
    kind: "page",
    path: "/storage",
    view: "System",
    defaultPinned: false,
  },
  {
    id: "configuration",
    name: "Configuration",
    description: "Settings",
    icon: Settings2,
    group: "system",
    kind: "page",
    path: "/configuration",
    view: "System",
    defaultPinned: true,
  },
  {
    id: "diagnostics",
    name: "Diagnostics",
    description: "Check that everything works",
    icon: Stethoscope,
    group: "system",
    kind: "page",
    path: "/diagnostics",
    view: "System",
    defaultPinned: false,
  },
  {
    id: "runs",
    name: "Run history",
    description: "Past runs and reports",
    icon: History,
    group: "system",
    kind: "page",
    path: "/runs",
    view: "Operations",
    defaultPinned: false,
  },
];

/** Routes that belong to a tool but are not tools of their own. */
export const subpages: Record<
  string,
  { view: string; title: string; parent: string }
> = {
  studies: { view: "History", title: "Studies", parent: "projects" },
  results: { view: "History", title: "Results", parent: "projects" },
  tracking: { view: "Tracking", title: "Tracking", parent: "mlflow" },
  tools: { view: "AllTools", title: "All tools", parent: "tools" },
};

export const tool = (id: string) => tools.find((item) => item.id === id);

/** What the first segment of a URL shows, or undefined for an unknown page. */
export function resolvePage(pathname: string) {
  const segment = "/" + (pathname.split("/")[1] ?? "");
  const found = tools.find(
    (item) => item.path === segment || item.aliases?.includes(segment),
  );
  if (found)
    return {
      page: found.id,
      view: found.view,
      title: found.title ?? found.name,
      active: found.id,
    };
  const sub = subpages[segment.slice(1)];
  return sub
    ? {
        page: segment.slice(1),
        view: sub.view,
        title: sub.title,
        active: sub.parent,
      }
    : undefined;
}
