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
import { CommandDialog, CommandGroup, CommandItem } from "./ui/command";
import {
  BookMarked,
  BookOpen,
  CircleHelp,
  Compass,
  Database,
  FlaskConical,
  FolderOpen,
  Globe2,
  HardDrive,
  History,
  House,
  Boxes,
  LayoutTemplate,
  Moon,
  PanelLeft,
  Search,
  Settings2,
  SlidersHorizontal,
  Stethoscope,
  Sun,
  Workflow,
} from "lucide-react";
import mark from "../../docs/content/assets/branding/mark.svg";
import { api, post, type Context, type Project, type Workspace } from "./api";
import { editorTab } from "./notebooks";
import "./theme.css";
import Overview from "./Overview";
import ActivityPanel from "./ActivityPanel";
import "./Research.css";

const groups = {
  Research: {
    Home: House,
    Notebooks: BookOpen,
    Templates: LayoutTemplate,
    Projects: FolderOpen,
    Environments: Boxes,
    Discover: Compass,
  },
  Data: {
    Datasets: Database,
    Markets: Globe2,
    Schemas: BookMarked,
    Workflows: Workflow,
  },
  Experiments: {
    MLflow: FlaskConical,
    Optuna: SlidersHorizontal,
  },
  System: {
    Storage: HardDrive,
    Configuration: Settings2,
    Diagnostics: Stethoscope,
    "Run history": History,
  },
};
const navigation = Object.entries(groups).map(([group, items]) => ({
  group,
  items: Object.entries(items).map(([label, Icon]) => ({
    label,
    Icon,
    path: label === "Run history" ? "/runs" : "/" + label.toLowerCase(),
  })),
}));
const links = navigation.flatMap((g) => g.items);
const routes: Record<string, string> = {
  datasets: "Datasets",
  markets: "Inventory",
  catalogue: "Inventory",
  schemas: "CanonicalSchemas",
  projects: "Projects",
  templates: "Templates",
  environments: "Environments",
  discover: "Discover",
  notebooks: "Notebooks",
  runs: "Operations",
  workflows: "Operations",
  studies: "History",
  results: "History",
  tracking: "Tracking",
  mlflow: "Tracking",
  optuna: "Tracking",
  storage: "System",
  configuration: "System",
  diagnostics: "System",
};
const routeTitles: Record<string, string> = {
  home: "Home",
  datasets: "Datasets",
  markets: "Markets",
  schemas: "Canonical schemas",
  projects: "Projects",
  notebooks: "Notebooks",
  templates: "Templates",
  environments: "Environments",
  discover: "Discover",
  workflows: "Workflows",
  runs: "Run history",
  studies: "Studies",
  results: "Results",
  tracking: "Tracking",
  mlflow: "MLflow",
  optuna: "Optuna",
  storage: "Storage",
  configuration: "Configuration",
  diagnostics: "Diagnostics",
};
const routeParents: Record<string, string> = {
  studies: "projects",
  results: "projects",
  tracking: "mlflow",
};
const modules = import.meta.glob<{ default: ComponentType<Workspace> }>(
  "./{CanonicalSchemas,Datasets,Projects,Notebooks,Inventory,Operations,System,History,Templates,Environments,Tracking,Discover}.tsx",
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
  const [shortcuts, setShortcuts] = useState(false);
  const route = location.pathname.split("/")[1];
  const rawPage = !route || route === "overview" ? "home" : route;
  // Preserve compatibility with legacy /catalogue URLs and deep links.
  const page = rawPage === "catalogue" ? "markets" : rawPage;
  const active = links.find(
    (item) => item.path === "/" + (routeParents[page] ?? page),
  );
  const component = routes[page];
  const View =
    page === "home"
      ? Overview
      : component
        ? views["./" + component + ".tsx"]
        : undefined;
  useEffect(() => {
    if (rawPage === "catalogue") {
      history.replaceState(null, "", "/markets" + location.search);
      setPath("/markets" + location.search);
    }
  }, [rawPage]);
  function navigate(next: string) {
    if (next !== current()) history.pushState(null, "", next);
    setPath(current());
    openDrawer(false);
    setPalette(false);
  }
  useEffect(() => {
    document.title =
      (routeTitles[page] ?? active?.label ?? "Workspace") +
      " · FinThesis Studio";
  }, [active, page]);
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
      if (e.key === "/" && !e.ctrlKey && !e.metaKey) {
        const target = document.querySelector<HTMLElement>(
          'input[aria-label*="Search" i], input[aria-label*="Filter" i]',
        );
        if (target) {
          e.preventDefault();
          target.focus();
          if (target instanceof HTMLInputElement) target.select();
        }
      }
      if (e.key === "?" && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        setShortcuts(true);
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
          <span>Search Studio</span>
          <kbd>Ctrl K</kbd>
        </button>
        <ActivityPanel navigate={navigate} />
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
                {p.kind === "scratchpad" ? "Scratchpad" : p.name}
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
                    if (href === "/mlflow") {
                      const tab = editorTab();
                      void post<{ state: string; url: string | null }>(
                        "/tracking/mlflow/open",
                        {},
                      )
                        .then((res) => {
                          if (
                            res.state === "ready" &&
                            res.url &&
                            tab &&
                            !tab.closed
                          ) {
                            tab.location.replace(res.url);
                          } else {
                            tab?.close();
                            navigate(href);
                          }
                        })
                        .catch(() => {
                          tab?.close();
                          navigate(href);
                        });
                      return;
                    }
                    if (href === "/optuna") {
                      const tab = editorTab();
                      const query = project
                        ? "?project_id=" + encodeURIComponent(project)
                        : "";
                      void api<
                        Array<{
                          study_id: string;
                          project_id: string;
                          has_storage: boolean;
                        }>
                      >("/tracking/studies" + query)
                        .then((studies) => {
                          const ready = studies.filter((s) => s.has_storage);
                          if (ready.length === 1) {
                            return post<{ state: string; url: string | null }>(
                              "/tracking/optuna/open",
                              {
                                project_id: ready[0].project_id,
                                study_id: ready[0].study_id,
                              },
                            ).then((res) => {
                              if (
                                res.state === "ready" &&
                                res.url &&
                                tab &&
                                !tab.closed
                              ) {
                                tab.location.replace(res.url);
                              } else {
                                tab?.close();
                                navigate(href);
                              }
                            });
                          }
                          tab?.close();
                          navigate(href);
                        })
                        .catch(() => {
                          tab?.close();
                          navigate(href);
                        });
                      return;
                    }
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
          {View ? (
            <View
              key={page === "datasets" || page === "discover" ? page : path}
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
      {shortcuts && (
        <div
          className="overlay"
          role="dialog"
          aria-modal="true"
          aria-label="Keyboard shortcuts"
        >
          <div className="panel pad stack">
            <div className="between">
              <h2>Keyboard shortcuts</h2>
              <button
                aria-label="Close shortcuts"
                onClick={() => setShortcuts(false)}
              >
                ×
              </button>
            </div>
            <p>
              <kbd>Ctrl K</kbd> — Command palette
            </p>
            <p>
              <kbd>/</kbd> — Focus current search
            </p>
            <p>
              <kbd>?</kbd> — This help
            </p>
            <p>
              <kbd>Enter</kbd> — Confirm an active inline edit
            </p>
            <p>
              <kbd>Escape</kbd> — Cancel an edit or close a temporary
              interaction
            </p>
            <p>
              <kbd>Shift+Click</kbd> — Select a range of instruments
            </p>
          </div>
        </div>
      )}
      <CommandDialog open={palette} onOpenChange={setPalette}>
        {navigation.map(({ group, items }) => (
          <CommandGroup heading={group} key={group}>
            {items.map(({ path, label, Icon }) => (
              <CommandItem key={path} onSelect={() => navigate(path)}>
                <Icon /> {label}
              </CommandItem>
            ))}
          </CommandGroup>
        ))}
        <CommandGroup heading="Prepare historical data">
          {Object.entries({
            pipeline: "Review the Bybit quick start",
            acquisition: "Plan an archive download",
            import: "Import a local recording",
            registration: "Register a recording",
            normalize: "Normalize archives and manage profiles",
            merge: "Merge event streams",
            convert: "Configure optional conversion",
          }).map(([family, action]) => (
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
        {projects.data?.length ? (
          <CommandGroup heading="Open project">
            {projects.data.map((p) => (
              <CommandItem
                key={p.id}
                value={"project " + p.name}
                onSelect={() => {
                  if (project !== p.id) clearSelection();
                  select(p.id);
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
