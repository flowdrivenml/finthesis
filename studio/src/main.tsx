import {
  StrictMode,
  Suspense,
  lazy,
  useState,
  useEffect,
  type ComponentType,
} from "react";
import { createRoot } from "react-dom/client";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import {
  BookOpen,
  BookText,
  ChartNoAxesCombined,
  CircleHelp,
  Database,
  FileChartColumn,
  FolderOpen,
  Globe2,
  HardDrive,
  History,
  LayoutDashboard,
  Moon,
  PanelLeft,
  Search,
  Settings2,
  Stethoscope,
  Sun,
  Workflow,
  X,
} from "lucide-react";
import mark from "../../docs/content/assets/branding/mark.svg";
import { api, type Context, type Project, type Workspace } from "./api";
import "./theme.css";
import Overview from "./Overview";

const groups = {
  Workspace: { Overview: LayoutDashboard, Datasets: Database, Runs: History },
  Prepare: { Markets: Globe2, Catalogue: BookText, Workflows: Workflow },
  Research: {
    Projects: FolderOpen,
    Notebooks: BookOpen,
    Studies: ChartNoAxesCombined,
    Results: FileChartColumn,
  },
  System: {
    Storage: HardDrive,
    Configuration: Settings2,
    Diagnostics: Stethoscope,
  },
};
const navigation = Object.entries(groups).map(([group, items]) => ({
  group,
  items: Object.entries(items).map(([label, Icon]) => ({
    label,
    Icon,
    path: "/" + label.toLowerCase(),
  })),
}));
const links = navigation.flatMap((g) => g.items);
const routes: Record<string, string> = {
  datasets: "Datasets",
  projects: "Projects",
  notebooks: "Projects",
  runs: "Operations",
  workflows: "Operations",
  studies: "History",
  results: "History",
  storage: "System",
  configuration: "System",
  diagnostics: "System",
};
const modules = import.meta.glob<{ default: ComponentType<Workspace> }>(
  "./{Datasets,Projects,Inventory,Operations,System,History}.tsx",
);
const views = Object.fromEntries(
  Object.entries(modules).map(([key, load]) => [key, lazy(load)]),
);
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 15000 } },
});
function current() {
  return location.pathname + location.search;
}
function Studio({ context }: { context: Context }) {
  const scope = context.environment + ":" + context.registry;
  const [path, setPath] = useState(current);
  const [project, setProject] = useState(
    () => sessionStorage.getItem("project:" + scope) ?? "",
  );
  const projects = useQuery({
    queryKey: ["projects", scope],
    queryFn: ({ signal }) => api<Project[]>("/projects", signal),
  });
  const [palette, setPalette] = useState(false);
  const [light, setLight] = useState(() => localStorage.theme === "light");
  const [compact, collapse] = useState(() => localStorage.compact === "true");
  const [drawer, openDrawer] = useState(false);
  const page = location.pathname.split("/")[1] || "overview";
  const active = links.find((item) => item.path === "/" + page);
  const View =
    page === "overview"
      ? Overview
      : views["./" + (routes[page] ?? "Inventory") + ".tsx"];
  function navigate(next: string) {
    if (next !== current()) history.pushState(null, "", next);
    setPath(current());
    openDrawer(false);
    setPalette(false);
  }
  useEffect(() => {
    document.title = (active?.label ?? "Workspace") + " · FinThesis Studio";
  }, [active]);
  useEffect(() => {
    document.documentElement.dataset.theme = light ? "light" : "dark";
    localStorage.theme = document.documentElement.dataset.theme;
  }, [light]);
  useEffect(() => {
    sessionStorage.setItem("project:" + scope, project);
  }, [project, scope]);
  useEffect(() => {
    function pop() {
      setPath(current());
      openDrawer(false);
      setPalette(false);
    }
    function shortcut(e: KeyboardEvent) {
      if (e.key === "Escape") openDrawer(false);
      if (
        e.target instanceof HTMLElement &&
        e.target.closest("input,select,textarea,[contenteditable=true]")
      )
        return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette(true);
      }
    }
    addEventListener("popstate", pop);
    addEventListener("keydown", shortcut);
    return () => {
      removeEventListener("popstate", pop);
      removeEventListener("keydown", shortcut);
    };
  }, []);
  function select(next: string) {
    if (next === project) return;
    // The handoff can choose a destination project without losing its source.
    if (page !== "datasets") clearSelection();
    setProject(next);
  }
  function clearSelection() {
    const prefix = "explorer:" + scope + ":";
    for (const key of Object.keys(sessionStorage)) {
      if (
        key.startsWith(prefix) &&
        (key.endsWith("stream") || key.endsWith("bounds"))
      )
        sessionStorage.removeItem(key);
    }
  }
  function switchProject(next: string) {
    if (page === "datasets") clearSelection();
    select(next);
    if (page === "datasets") navigate("/datasets");
    if (page === "projects" || page === "notebooks")
      navigate("/" + page + (next ? "/" + next : ""));
  }
  return (
    <div
      className={
        "shell " + (compact ? "compact " : "") + (drawer ? "drawer" : "")
      }
    >
      <header>
        <button
          className="icon"
          aria-label="Toggle navigation"
          onClick={() => {
            if (matchMedia("(max-width: 840px)").matches) openDrawer(!drawer);
            else {
              collapse(!compact);
              localStorage.compact = String(!compact);
            }
          }}
        >
          <PanelLeft />
        </button>
        <a
          href="/"
          className="brand"
          onClick={(e) => {
            e.preventDefault();
            navigate("/");
          }}
        >
          <img src={mark} alt="" />
          FinThesis <span>Studio</span>
        </a>
        <button
          className="search"
          aria-label="Search commands"
          onClick={() => setPalette(true)}
        >
          <Search />
          <span>Find a workspace</span>
          <kbd>Ctrl K</kbd>
        </button>
        <div
          className="registry"
          title={
            "Production and Testing use separate local registries. " +
            (context.registry ?? "No registry")
          }
        >
          <Database />
          {context.environment}
        </div>
        <label className="project">
          <FolderOpen />
          <select
            aria-label="Research project"
            value={project}
            onChange={(e) => switchProject(e.target.value)}
          >
            <option value="">No project</option>
            {projects.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <button
          aria-label={"Switch to " + (light ? "dark" : "light") + " theme"}
          className="icon"
          onClick={() => setLight(!light)}
        >
          {light ? <Moon /> : <Sun />}
        </button>
      </header>
      {drawer && (
        <button
          className="scrim"
          aria-label="Close navigation"
          onClick={() => openDrawer(false)}
        />
      )}
      <nav aria-label="Workspace">
        {navigation.map(({ group, items }) => (
          <section key={group}>
            <div className="eyebrow">{group}</div>
            {items.map(({ label, path: href, Icon }) => (
              <a
                href={href}
                key={href}
                aria-label={label}
                title={label}
                aria-current={active?.label === label ? "page" : undefined}
                onClick={(e) => {
                  if (!e.metaKey && !e.ctrlKey) {
                    e.preventDefault();
                    navigate(href);
                  }
                }}
              >
                <Icon />
                <span>{label}</span>
              </a>
            ))}
          </section>
        ))}
        <a
          className="manual"
          href="https://flowdrivenml.github.io/finthesis/"
          target="_blank"
          rel="noreferrer"
        >
          <CircleHelp />
          <span>Documentation</span>
        </a>
      </nav>
      <main>
        {projects.error && <p role="alert">{projects.error.message}</p>}
        <Suspense fallback={<p role="status">Opening workspace…</p>}>
          {active && View ? (
            <View
              key={page === "datasets" ? page : path}
              context={context}
              page={page}
              navigate={navigate}
              project={project}
              select={select}
              projects={projects.data ?? []}
            />
          ) : (
            <h1>Workspace unavailable</h1>
          )}
        </Suspense>
      </main>
      <Dialog.Root open={palette} onOpenChange={setPalette}>
        <Dialog.Portal>
          <Dialog.Overlay className="overlay" />
          <Dialog.Content className="palette panel">
            <Dialog.Title className="sr-only">Command palette</Dialog.Title>
            <Dialog.Description className="sr-only">
              Find and open a workspace.
            </Dialog.Description>
            <Command loop>
              <div className="row pad">
                <Search />
                <Command.Input
                  className="flex-1"
                  placeholder="Find a workspace…"
                />
                <Dialog.Close aria-label="Close palette">
                  <X />
                </Dialog.Close>
              </div>
              <Command.List>
                <Command.Empty className="pad">
                  No matching workspaces
                </Command.Empty>
                {navigation.map(({ group, items }) => (
                  <Command.Group heading={group} key={group}>
                    {items.map(({ path, label, Icon }) => (
                      <Command.Item key={path} onSelect={() => navigate(path)}>
                        <Icon />
                        {label}
                      </Command.Item>
                    ))}
                  </Command.Group>
                ))}
              </Command.List>
            </Command>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
function App() {
  const { data, error, refetch } = useQuery({
    queryKey: ["context"],
    queryFn: ({ signal }) => api<Context>("/context", signal),
  });
  if (error)
    return (
      <main role="alert">
        <h1>Cannot open Studio</h1>
        <p>{error.message}</p>
        <button onClick={() => refetch()}>Retry</button>
      </main>
    );
  return data ? (
    <Studio context={data} key={data.environment + data.registry} />
  ) : (
    <main role="status">Opening FinThesis Studio…</main>
  );
}
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
