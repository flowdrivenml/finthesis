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
import Palette from "./Palette";
import { remember } from "./pins";
import { notebookTitle, projectTitle } from "./names";
import { FolderOpen, Moon, PanelLeft, Search, Sun } from "lucide-react";
import logoDark from "../../docs/content/assets/branding/finthesis-on-dark.svg";
import logoLight from "../../docs/content/assets/branding/finthesis-on-light.svg";
import { api, type Context, type Project, type Workspace } from "./api";
import Sidebar from "./Sidebar";
import { movedAddress, resolvePage } from "./tools";
import { useLayout } from "./useLayout";
import "./theme.css";
import Overview from "./Overview";
import "./Research.css";
import { GitHubLogin } from "./discover/GitHubLogin";
import { HelpMenu } from "./HelpMenu";
import { Report } from "./Report";

const modules = import.meta.glob<{ default: ComponentType<Workspace> }>(
  "./{Projects,Notebooks,RunHistory,System,History,Templates,Environments,Tracking,Discover,Apps,Papers,News,DataSources,GetData,MyData,Instruments,Study,Practice,Connect}.tsx",
);
const views = Object.fromEntries(
  Object.entries(modules).map(([key, load]) => [key, lazy(load)]),
);
const SelectionMenu = lazy(() => import("./practice/SelectionMenu"));
// Where a selected piece can be explained, kept or learnt.
const SELECTABLE = [
  "papers",
  "news",
  "study",
  "practice",
  "discover",
  "templates",
  "apps",
];
// These keep files of their own and work without the registry.
// Every cover drawing on one page, to look them over. Not in any menu.
const CoverGallery = lazy(() => import("./covers/Gallery"));
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 15000 } },
});
function current() {
  const moved = movedAddress(location.pathname);
  if (moved) history.replaceState(null, "", moved);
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
  const [editing, edit] = useState(false);
  const layout = useLayout();
  const [shortcuts, setShortcuts] = useState(false);
  const rawPage = location.pathname.split("/")[1];
  const resolved = resolvePage(location.pathname);
  const page = resolved?.page ?? rawPage;
  const View =
    rawPage === "covers-check"
      ? CoverGallery
      : page === "home"
        ? Overview
        : resolved
          ? views["./" + resolved.view + ".tsx"]
          : undefined;
  function navigate(next: string) {
    if (next !== current()) history.pushState(null, "", next);
    setPath(current());
    openDrawer(false);
    setPalette(false);
  }
  // Projects and notebooks the user visits are offered first in Ctrl K.
  useEffect(() => {
    const [, section, id] = location.pathname.split("/");
    const found = projects.data?.find((p) => p.id === id);
    if (!found) return;
    const params = new URLSearchParams(location.search);
    const file = params.get("show") ?? params.get("file");
    if (section === "notebooks" && file)
      remember(scope, {
        kind: "Notebook",
        label: notebookTitle(file),
        path: path,
      });
    else if (section === "projects")
      remember(scope, {
        kind: "Project",
        label: projectTitle(found),
        path: "/projects/" + found.id,
      });
  }, [path, projects.data, scope]);
  useEffect(() => {
    document.title = (resolved?.title ?? "Workspace") + " · FinThesis Studio";
  }, [resolved?.title]);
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
    if (next !== project) setProject(next);
  }
  const openProject = select;
  function switchProject(next: string) {
    select(next);
    if (page === "projects" || page === "notebooks")
      navigate("/" + page + (next ? "/" + next : ""));
  }
  return (
    <div
      className={
        "shell " +
        (editing ? "editing " : compact ? "compact " : "") +
        (drawer ? "drawer" : "")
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
          <img className="on-dark" src={logoDark} alt="FinThesis" />
          <img className="on-light" src={logoLight} alt="FinThesis" />
          <span>Studio</span>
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
        <HelpMenu />
        <GitHubLogin
          onStars={() => navigate("/discover/github?stars=" + Date.now())}
        />
      </header>
      {drawer && (
        <button
          className="scrim"
          aria-label="Close navigation"
          onClick={() => openDrawer(false)}
        />
      )}
      <Sidebar
        layout={layout}
        active={resolved?.active}
        project={project}
        navigate={navigate}
        editing={editing}
        edit={edit}
        projects={projects.data}
        openProject={openProject}
        scope={scope}
      />
      <main>
        {projects.error && <p role="alert">{projects.error.message}</p>}
        <Suspense fallback={<p role="status">Opening workspace…</p>}>
          <div>
            {View ? (
              <View
                key={
                  [
                    "discover",
                    "papers",
                    "news",
                    "instruments",
                    "study",
                    "practice",
                    "my-data",
                    "connect",
                  ].includes(page)
                    ? page
                    : // Get data keeps its choices in the address. Rebuilding
                      // the page for each one would lose the keyboard's place.
                      path.split("?")[0] === "/get-data"
                      ? "get-data"
                      : path
                }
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
          </div>
        </Suspense>
      </main>
      {SELECTABLE.includes(page) && (
        <Suspense fallback={null}>
          <SelectionMenu page={page} navigate={navigate} />
        </Suspense>
      )}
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
      <Palette
        open={palette}
        setOpen={setPalette}
        scope={scope}
        project={project}
        projects={projects.data ?? []}
        navigate={navigate}
        openProject={openProject}
        editSidebar={() => {
          setPalette(false);
          edit(true);
          openDrawer(true);
        }}
      />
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
      <Report />
    </QueryClientProvider>
  </StrictMode>,
);
