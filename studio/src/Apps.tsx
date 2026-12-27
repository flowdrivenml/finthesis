import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { AppIcon } from "./AppIcon";
import { AppMenu } from "./AppMenu";
import {
  ContainerButton,
  ContainerDetails,
  ContainerMenu,
  ContainerNotice,
  useContainerChanges,
} from "./ContainerApp";
import {
  labels,
  openApp,
  useApps,
  withProject,
  type AppItem,
  type AppList,
  type Suggestion,
} from "./apps";
import { FlathubSearch } from "./FlathubSearch";
import { InstallDialog, type Wanted } from "./InstallDialog";
import { InstallProgress } from "./InstallProgress";
import { projectTitle } from "./names";
import { useLayout } from "./useLayout";
import "./Apps.css";

export default function Apps({ navigate, project, projects }: Workspace) {
  const params = new URLSearchParams(location.search);
  // A link from a project opens apps there, whatever the header shows.
  const target = params.get("project") || project;
  const holder = projects.find((p) => p.id === target);
  const opened = holder?.id ?? "";
  const client = useQueryClient();
  const layout = useLayout();
  const list = useApps(opened);
  const suggestions = useQuery({
    queryKey: ["apps", "suggestions", opened],
    queryFn: ({ signal }) =>
      api<Suggestion[]>("/apps/suggestions/" + opened, signal),
    enabled: !!opened,
  });
  const [query, search] = useState("");
  const [goal, setGoal] = useState("code");
  const [wanted, setWanted] = useState<Wanted>();
  const [asking, ask] = useState("");
  useContainerChanges();
  const open = useMutation({
    mutationFn: (app: AppItem) => openApp(app, opened, navigate),
  });
  const hide = useMutation({
    mutationFn: (tool: string) => post("/apps/suggestions/hide", { tool }),
    onSuccess: () => suggestions.refetch(),
  });
  const refresh = useMutation({
    mutationFn: () => post<AppList>(withProject("/apps/refresh", opened)),
    onSuccess: (data) => {
      client.setQueryData(["apps", opened], data);
      void suggestions.refetch();
    },
  });
  const apps = list.data?.apps ?? [];
  const byId = new Map(apps.map((app) => [app.id, app]));
  const installed = apps.filter(
    (app) => app.action === "open" || (app.container && app.installed),
  );
  const words = query.trim().toLowerCase();
  const matches = apps.filter((app) =>
    (app.name + " " + app.sentence).toLowerCase().includes(words),
  );
  const chosen = byId.get(params.get("app") ?? "");
  // Sent here by the sidebar, before the app's first opening.
  const introduce = byId.get(
    asking || (params.get("notice") ? (params.get("app") ?? "") : ""),
  );
  const seen = () => {
    ask("");
    if (params.get("notice")) navigate("/apps?app=" + params.get("app"));
  };

  const main = (app: AppItem, action = app.action) => {
    if (app.container)
      return (
        <ContainerButton
          app={app}
          state={app.container}
          install={() => setWanted(app)}
          open={() =>
            app.container!.notice_seen ? open.mutate(app) : ask(app.id)
          }
        />
      );
    if (action === "open")
      return (
        <button
          aria-label={"Open " + app.name}
          disabled={open.isPending}
          onClick={() => open.mutate(app)}
        >
          Open
        </button>
      );
    if (action === "install" || action === "add") {
      const text = action === "add" ? "Add to project" : "Install";
      return (
        <button
          className="primary"
          aria-label={text + ": " + app.name}
          onClick={() => setWanted(app)}
        >
          {text}
        </button>
      );
    }
    if (action === "website")
      return (
        <a
          className="app-link"
          href={app.website}
          target="_blank"
          rel="noreferrer"
          aria-label={"Website: " + app.name}
        >
          Website
        </a>
      );
    return <span className="muted">Installed</span>;
  };
  const menu = (app: AppItem) => (
    <AppMenu
      app={app}
      project={opened}
      layout={layout}
      add={() => setWanted({ ...app, choose: true })}
    >
      {app.container && <ContainerMenu app={app} />}
    </AppMenu>
  );
  const label = (app: AppItem) =>
    app.label ? (
      <small className={app.label === "open_source" ? "open" : app.label}>
        {labels[app.label]}
      </small>
    ) : null;
  const rows = (items: AppItem[], name: string) => (
    <ul className="app-rows" aria-label={name}>
      {items.map((app) => (
        <li key={app.id}>
          <AppIcon id={app.id} goal={app.goal} />
          <div className="app-text">
            <strong>{app.name}</strong>
            <p className="muted">{app.sentence || "Installed app"}</p>
            {app.container && <ContainerDetails app={app} />}
          </div>
          {menu(app)}
          <div className="app-foot">
            {label(app) ?? <span />}
            {main(app)}
          </div>
        </li>
      ))}
    </ul>
  );
  const tiles = (items: AppItem[], name: string) => (
    <ul className="app-grid" aria-label={name}>
      {items.map((app) => (
        <li key={app.id}>
          <button
            className="app-launch"
            aria-label={"Open " + app.name}
            title={app.sentence || app.name}
            onClick={() => open.mutate(app)}
          >
            <AppIcon id={app.id} goal={app.goal} />
            <span className="app-name">{app.name}</span>
          </button>
          {menu(app)}
        </li>
      ))}
    </ul>
  );
  const listed = installed.filter((app) => app.goal);
  const others = installed.filter((app) => !app.goal);
  return (
    <div className="apps">
      <div className="apps-head">
        <h1>Apps</h1>
        <div className="row">
          <input
            type="search"
            aria-label="Search apps"
            placeholder="Search apps"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
          <button disabled={refresh.isPending} onClick={() => refresh.mutate()}>
            <RefreshCw />
            Check again
          </button>
        </div>
      </div>
      {params.get("project") && holder && (
        <p className="muted">Apps open in {projectTitle(holder, projects)}.</p>
      )}
      {[list.error, open.error, refresh.error, hide.error, layout.error]
        .filter((error) => !!error)
        .map((error) => (
          <p role="alert" key={error!.message}>
            {error!.message}
          </p>
        ))}
      {list.isPending && <p role="status">Looking for apps…</p>}
      {list.data?.reason && <p role="status">{list.data.reason}</p>}
      {open.data && <p role="status">{open.data}</p>}
      <InstallProgress />

      {words ? (
        <section aria-labelledby="results">
          <h2 id="results">Results</h2>
          {rows(matches, "Results")}
          {!matches.length && (
            <p className="muted">
              No app matches “{query}”. Try Search Flathub below.
            </p>
          )}
        </section>
      ) : (
        <>
          {chosen && (
            <section aria-label="Chosen app">
              {rows([chosen], "Chosen")}
            </section>
          )}
          {holder && !!suggestions.data?.length && (
            <section aria-labelledby="suggested">
              <h2 id="suggested">
                Suggested for {projectTitle(holder, projects)}
              </h2>
              <ul className="app-cards">
                {suggestions.data.map((item) => {
                  const app = byId.get(item.id);
                  if (!app) return null;
                  return (
                    <li key={item.id}>
                      <div className="row">
                        <AppIcon id={app.id} goal={app.goal} />
                        <div>
                          <strong>{app.name}</strong>
                          <p className="muted">{app.sentence}</p>
                        </div>
                      </div>
                      <p>{item.reason}</p>
                      <div className="between">
                        {label(app)}
                        <div className="row">
                          <button
                            className="quiet"
                            aria-label={"Do not suggest " + app.name}
                            onClick={() => hide.mutate(app.id)}
                          >
                            Hide
                          </button>
                          {main(app, item.action)}
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          <section aria-labelledby="here">
            <h2 id="here">On your computer</h2>
            {tiles(listed, "Recommended tools")}
            {!!others.length && (
              <>
                <h3>Other developer apps</h3>
                {tiles(others, "Other developer apps")}
              </>
            )}
            {list.data && !installed.length && (
              <p className="muted">
                Studio found no app it can open here. Choose one below.
              </p>
            )}
          </section>
          <section aria-labelledby="goals">
            <h2 id="goals">Browse by goal</h2>
            <div className="app-goals" role="group" aria-label="Goal">
              {list.data?.goals.map((item) => (
                <button
                  key={item.id}
                  aria-pressed={goal === item.id}
                  onClick={() => setGoal(item.id)}
                >
                  {item.name}
                </button>
              ))}
            </div>
            {rows(
              apps.filter((app) => app.goal === goal && app.recommended),
              "Tools for this goal",
            )}
          </section>
        </>
      )}
      <FlathubSearch install={setWanted} />
      {introduce?.container?.installed && (
        <ContainerNotice
          app={introduce}
          close={seen}
          fallback={() => navigate("/apps?app=" + introduce.id)}
        />
      )}
      {wanted && (
        <InstallDialog
          key={wanted.id}
          wanted={wanted}
          project={opened}
          projectName={holder ? projectTitle(holder, projects) : ""}
          close={() => setWanted(undefined)}
        />
      )}
    </div>
  );
}
