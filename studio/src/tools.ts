/** Every Studio tool, once. The sidebar, the command palette and later views
 * all read this list, so a new page is registered here and nowhere else. */
import {
  ListTree,
  AppWindow,
  BookOpen,
  Bot,
  Boxes,
  Cable,
  ChartCandlestick,
  Compass,
  Database,
  FlaskConical,
  FolderOpen,
  Globe2,
  HardDrive,
  History,
  House,
  Layers,
  LayoutTemplate,
  Settings2,
  SlidersHorizontal,
  Stethoscope,
  Upload,
  SquareTerminal,
  CodeXml,
  Cpu,
  Gauge,
  LayoutGrid,
  Newspaper,
  PenLine,
  Brain,
  GraduationCap,
  ScrollText,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import catalogue from "../../forge/studio/apps/catalogue.json" with { type: "json" };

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
  /** An app is reached through the Apps page. */
  kind: "page" | "service" | "app" | "container";
  path: string;
  /** Older URLs that still open this tool. */
  aliases?: string[];
  view: string;
  title?: string;
  defaultPinned: boolean;
  /** Still works; Data sources will take its place. */
  replaced?: true;
};

// Tools with their own Studio page are listed above the apps.
const pages = new Set(["mlflow", "optuna"]);

const goalIcons: Record<string, LucideIcon> = {
  code: CodeXml,
  ai: Bot,
  notebooks: BookOpen,
  ml: FlaskConical,
  data: Database,
  speed: Gauge,
  fpga: Cpu,
  terminal: SquareTerminal,
  writing: PenLine,
  trading: ChartCandlestick,
};

export const goalIcon = (goal: string | null | undefined): LucideIcon =>
  (goal && goalIcons[goal]) || AppWindow;

const apps: Tool[] = catalogue.tools
  .filter((item) => !pages.has(item.id))
  .map((item) => ({
    id: item.id,
    name: ("pin_name" in item && item.pin_name) || item.name,
    title: item.name,
    description: item.sentence,
    icon: goalIcon(item.goal),
    group: "apps",
    kind: item.kind === "container" ? "container" : "app",
    path: "/apps?app=" + item.id,
    view: "Apps",
    defaultPinned: false,
  }));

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
    id: "papers",
    name: "Papers",
    description: "New trading and finance research",
    icon: ScrollText,
    group: "research",
    kind: "page",
    path: "/papers",
    view: "Papers",
    defaultPinned: true,
  },
  {
    id: "study",
    name: "Study",
    description: "People and books worth studying",
    icon: GraduationCap,
    group: "research",
    kind: "page",
    path: "/study",
    view: "Study",
    defaultPinned: true,
  },
  {
    id: "practice",
    name: "Practice",
    description: "Five minutes of questions a day",
    icon: Brain,
    group: "research",
    kind: "page",
    path: "/practice",
    view: "Practice",
    defaultPinned: true,
  },
  {
    id: "news",
    name: "News",
    description: "Exchange and central bank announcements",
    icon: Newspaper,
    group: "research",
    kind: "page",
    path: "/news",
    view: "News",
    defaultPinned: true,
  },
  {
    id: "data-sources",
    name: "Get data",
    description: "Download market data from exchanges",
    icon: Cable,
    group: "data",
    kind: "page",
    path: "/get-data",
    aliases: ["/data-sources"],
    view: "GetData",
    defaultPinned: true,
  },
  {
    id: "my-data",
    name: "My data",
    description: "What you have, for which days",
    icon: Layers,
    group: "data",
    kind: "page",
    path: "/my-data",
    view: "MyData",
    defaultPinned: true,
  },
  {
    id: "instruments",
    name: "Instruments",
    description: "Everything that can be traded, and its details",
    icon: ListTree,
    group: "data",
    kind: "page",
    path: "/instruments",
    view: "Instruments",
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
    aliases: ["/schemas"],
    view: "Datasets",
    defaultPinned: true,
    replaced: true,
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
    replaced: true,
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
    replaced: true,
  },
  {
    id: "add-data",
    name: "Add data",
    description: "Bring a file you already have",
    icon: Upload,
    group: "data",
    kind: "page",
    path: "/add-data",
    view: "AddData",
    defaultPinned: true,
    replaced: true,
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
    // The id stays, so sidebars saved with the old Toolbox keep working.
    id: "toolbox",
    name: "Apps",
    description: "Editors, terminals and other tools",
    icon: LayoutGrid,
    group: "research",
    kind: "page",
    path: "/apps",
    aliases: ["/toolbox", "/tools"],
    view: "Apps",
    defaultPinned: false,
  },
  ...apps,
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
  connect: { view: "Connect", title: "Connect", parent: "data-sources" },
};

export const tool = (id: string) => tools.find((item) => item.id === id);

const MOVED = "/data-sources/mine";

/** My data was a page under the sources. Its old addresses open the new one. */
export function movedAddress(pathname: string) {
  if (pathname !== MOVED && !pathname.startsWith(MOVED + "/")) return undefined;
  const [kind, ...name] = pathname
    .slice(MOVED.length + 1)
    .split("/")
    .filter(Boolean)
    .map(decodeURIComponent);
  return (kind === "raw" || kind === "canonical") && name.length
    ? myDataPath({ open: [kind, ...name].join("/") })
    : "/my-data";
}

/** My data with something chosen, such as one source or one dataset. */
export function myDataPath(chosen: Record<string, string> = {}) {
  const query = new URLSearchParams(chosen).toString().replaceAll("%2F", "/");
  return "/my-data" + (query && "?" + query);
}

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
