import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ExternalLink, RefreshCw } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { Tile } from "./AllTools";
import { projectTitle } from "./names";
import type { components } from "./schema";
import { openService } from "./services";
import { tool } from "./tools";
import { statusLabel, useToolbox, type Found } from "./useToolbox";
import "./AllTools.css";

type Plan = components["schemas"]["ToolboxPlan"];

const kinds: [Found["kind"], string][] = [
  ["editor", "Editors"],
  ["terminal", "Terminals"],
  ["service", "Research apps"],
  ["program", "Other tools"],
];

export default function Toolbox({ navigate, project, projects }: Workspace) {
  const params = new URLSearchParams(location.search);
  const toolbox = useToolbox();
  const [app, setApp] = useState(params.get("app") ?? "");
  const [target, setTarget] = useState(params.get("project") || project);
  const apps = toolbox.data?.apps ?? [];
  const openable = apps.filter((item) => item.openable);
  const chosen = openable.find((item) => item.id === app);
  const holder = projects.find((p) => p.id === target);
  const name = chosen ? tool(chosen.id)!.name : "";
  const plan = useQuery({
    queryKey: ["toolbox", "plan", app, target],
    queryFn: ({ signal }) =>
      api<Plan>(`/toolbox/${chosen!.id}/plan/${holder!.id}`, signal),
    enabled: !!chosen && !!holder,
    staleTime: 0,
  });
  const launch = useMutation({
    mutationFn: () =>
      post<Plan>("/toolbox/open", { tool: chosen!.id, project: holder!.id }),
  });
  const choose = (next: string) => {
    launch.reset();
    setApp(next);
  };
  const action = (item: Found) => {
    const { id } = item;
    if (item.openable)
      return (
        <button aria-pressed={id === app} onClick={() => choose(id)}>
          Open project in
        </button>
      );
    if (item.status === "installed")
      return (
        <button
          onClick={() => {
            if (id === "mlflow" || id === "optuna")
              openService(id, target, () => navigate("/" + id));
            else navigate("/notebooks");
          }}
        >
          {id === "mlflow" || id === "optuna" ? "Open" : "Notebooks"}
        </button>
      );
    return (
      item.site && (
        <a href={item.site} target="_blank" rel="noreferrer">
          Official site <ExternalLink size={14} />
        </a>
      )
    );
  };
  return (
    <div className="stack toolbox">
      <div className="between">
        <h1>Toolbox</h1>
        <button onClick={() => void toolbox.refetch()}>
          <RefreshCw />
          Check again
        </button>
      </div>
      <p className="muted">
        Studio finds apps already on this computer and opens projects in them.
        It does not install anything.
      </p>
      {toolbox.error && <p role="alert">{toolbox.error.message}</p>}
      {toolbox.isPending && <p role="status">Looking for apps…</p>}
      {toolbox.data?.reason && <p role="status">{toolbox.data.reason}</p>}
      {!!openable.length && (
        <section className="panel pad stack" aria-label="Open project in">
          <h2>Open a project in an app</h2>
          {projects.length ? (
            <div className="row">
              <label>
                Project
                <select
                  aria-label="Project"
                  value={holder?.id ?? ""}
                  onChange={(e) => {
                    launch.reset();
                    setTarget(e.target.value);
                  }}
                >
                  <option value="">Choose a project</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {projectTitle(p, projects)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                App
                <select
                  aria-label="App"
                  value={chosen?.id ?? ""}
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="">Choose an app</option>
                  {openable.map((item) => (
                    <option key={item.id} value={item.id}>
                      {tool(item.id)!.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          ) : (
            <p className="muted">Create a project first.</p>
          )}
          {plan.error && <p role="alert">{plan.error.message}</p>}
          {plan.data && chosen && holder && (
            <>
              <dl className="tool-plan">
                <dt>Program</dt>
                <dd>{plan.data.program}</dd>
                <dt>Folder</dt>
                <dd>{plan.data.folder}</dd>
                {plan.data.settings.map((setting) => (
                  <div key={setting.name}>
                    <dt>{setting.name}</dt>
                    <dd>{setting.value}</dd>
                  </div>
                ))}
              </dl>
              {plan.data.notes.map((note) => (
                <p className="muted" key={note}>
                  {note}
                </p>
              ))}
              <div className="row">
                <button
                  className="primary"
                  disabled={launch.isPending}
                  onClick={() => launch.mutate()}
                >
                  Open in {name}
                </button>
                {launch.isSuccess && (
                  <p role="status">Asked {name} to open the project.</p>
                )}
              </div>
              {launch.error && <p role="alert">{launch.error.message}</p>}
            </>
          )}
        </section>
      )}
      {kinds.map(([kind, title]) => (
        <section key={kind} aria-label={title}>
          <h2>{title}</h2>
          <ul className="tool-list">
            {apps
              .filter((item) => item.kind === kind && tool(item.id))
              .map((item) => (
                <li key={item.id}>
                  <Tile name={tool(item.id)!.name} />
                  <div>
                    <strong>{tool(item.id)!.name}</strong>
                    <p className="muted">{tool(item.id)!.description}</p>
                  </div>
                  <small className="muted">
                    {statusLabel[item.status]}
                    {item.version ? " · " + item.version : ""}
                  </small>
                  {action(item)}
                </li>
              ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
