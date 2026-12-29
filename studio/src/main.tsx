import {
  StrictMode,
  Suspense,
  lazy,
  useState,
  useEffect,
  useRef,
  type ComponentType,
} from "react";
import { createRoot } from "react-dom/client";
import {
  QueryClient,
  QueryClientProvider,
  useMutation,
  useQuery,
} from "@tanstack/react-query";
import Palette from "./Palette";
import { remember } from "./pins";
import { notebookTitle, projectTitle } from "./names";
import { FolderOpen, Moon, PanelLeft, Search, Sun } from "lucide-react";
import logoDark from "../../docs/content/assets/branding/finthesis-on-dark.svg";
import logoLight from "../../docs/content/assets/branding/finthesis-on-light.svg";
import {
  api,
  CONFLICT,
  post,
  type Context,
  type Project,
  type Workspace,
} from "./api";
import type { Health, SetupAction } from "./Recovery";
import Sidebar from "./Sidebar";
import { movedAddress, resolvePage, tool } from "./tools";
import ReplacedNote from "./ReplacedNote";
import { useLayout } from "./useLayout";
import "./theme.css";
import Overview from "./Overview";
import ActivityPanel from "./ActivityPanel";
import "./Research.css";
import { GitHubLogin } from "./discover/GitHubLogin";
import { HelpMenu } from "./HelpMenu";
import { Report } from "./Report";

const modules = import.meta.glob<{ default: ComponentType<Workspace> }>(
  "./{AddData,Datasets,Projects,Notebooks,Inventory,Operations,System,History,Templates,Environments,Tracking,Discover,Apps,Papers,News,DataSources,GetData,MyData,Instruments,Study,Practice,Connect}.tsx",
);
const views = Object.fromEntries(
  Object.entries(modules).map(([key, load]) => [key, lazy(load)]),
);
const Recovery = lazy(() => import("./Recovery"));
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
const WITHOUT_REGISTRY = ["instruments", "my-data"];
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
// Studio restarts by itself only if nothing has been typed in this tab. Kept
// outside React: rendering during a box's own input event loses the keystroke.
let typed = false;
addEventListener("input", () => (typed = true), true);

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
  const health = useQuery({
    queryKey: ["recovery"],
    queryFn: ({ signal }) => api<Health>("/recovery", signal),
  });
  const recheck = health.refetch;
  useEffect(() => {
    const ask = () => void recheck({ cancelRefetch: false });
    addEventListener(CONFLICT, ask);
    return () => removeEventListener(CONFLICT, ask);
  }, [recheck]);
  // Only a named problem blocks a page.
  const unusable = !!health.data?.state && health.data.state !== "ok";
  // Once it works again, drop the failures collected while it did not.
  const wasUnusable = useRef(false);
  useEffect(() => {
    if (wasUnusable.current && !unusable)
      void client.resetQueries({
        predicate: (query) => query.state.status === "error",
      });
    wasUnusable.current = unusable;
  }, [unusable]);
  // Set up or update without asking, when the server says that is safe.
  const setup = useMutation({
    mutationFn: (action: SetupAction) =>
      post<Health>("/recovery/setup", { action }),
    onSuccess: (found) => client.setQueryData(["recovery"], found),
  });
  const { mutate: setUp, isIdle: notAsked } = setup;
  const automatic = !!health.data?.automatic;
  useEffect(() => {
    if (automatic && notAsked) setUp("automatic");
  }, [automatic, notAsked, setUp]);
  // A page that was in use stays as it was behind the panel, typing included.
  const [usable, setUsable] = useState(false);
  if (health.data?.state === "ok" && !usable) setUsable(true);
  const [dismissed, dismiss] = useState(
    () => sessionStorage.getItem("database-notice") ?? "",
  );
  const notice = health.data?.notice;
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
  const blocked =
    !WITHOUT_REGISTRY.includes(page) && rawPage !== "covers-check" && unusable;
  const checking =
    !context.registry && health.isPending && !WITHOUT_REGISTRY.includes(page);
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
  function openProject(id: string) {
    if (id === project) return;
    clearSelection();
    select(id);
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
        <ActivityPanel navigate={navigate} />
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
        {projects.error && !unusable && !checking && (
          <p role="alert">{projects.error.message}</p>
        )}
        {tool(resolved?.page ?? "")?.replaced && <ReplacedNote />}
        <Suspense fallback={<p role="status">Opening workspace…</p>}>
          {notice && notice !== dismissed && (
            <p className="database-notice" role="status">
              {notice}{" "}
              <button
                onClick={() => {
                  sessionStorage.setItem("database-notice", notice);
                  dismiss(notice);
                }}
              >
                Dismiss
              </button>
            </p>
          )}
          {checking && <p role="status">Checking your database…</p>}
          {!checking && blocked && health.data && (
            <Recovery
              health={health.data}
              instance={context.instance}
              restartByItself={!context.restarted && !typed}
              checking={health.isFetching}
              working={setup.isPending}
              check={() => {
                setup.reset();
                void health.refetch();
              }}
              setUp={setUp}
            />
          )}
          {!checking && (!blocked || usable) && (
            <div hidden={blocked}>
              {View ? (
                <View
                  key={
                    [
                      "datasets",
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
          )}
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
