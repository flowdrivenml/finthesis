import { useState } from "react";
import type { Workspace } from "./api";
import { PinButton } from "./PinButton";
import { projectTitle } from "./names";
import { pinnedTools, pinTool, presets, unpinTool } from "./layout";
import { openService } from "./services";
import { groups, tools, type Group, type Tool } from "./tools";
import { useLayout } from "./useLayout";
import { statusLabel, useToolbox } from "./useToolbox";
import "./AllTools.css";

export const Tile = ({ name }: { name: string }) => (
  <span className="tool-tile" aria-hidden="true">
    {name.slice(0, 2)}
  </span>
);

export default function AllTools({ navigate, project, projects }: Workspace) {
  const layout = useLayout();
  const toolbox = useToolbox();
  const status = (item: Tool) => {
    const found = toolbox.data?.apps.find((a) => a.id === item.id);
    if (found) return statusLabel[found.status];
    return item.kind === "page" ? "Built in" : "Checking";
  };
  const [query, search] = useState("");
  const [asked, ask] = useState("");
  const pinned = pinnedTools(layout.sections);
  const wanted = query.trim().toLowerCase();
  const matches = tools.filter((item) =>
    (item.name + " " + item.description).toLowerCase().includes(wanted),
  );
  const current = JSON.stringify(layout.sections);
  const open = (item: Tool) => {
    if (item.kind === "service")
      openService(item.id, project, () => navigate(item.path));
    else navigate(item.path);
  };
  const apply = (id: string) => {
    layout.arrange(presets.find((p) => p.id === id)!.sections());
    ask("");
  };
  return (
    <div className="stack all-tools">
      <div className="between">
        <h1>All tools</h1>
        <input
          type="search"
          aria-label="Search tools"
          placeholder="Search tools"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
      </div>
      {layout.error && <p role="alert">{layout.error.message}</p>}
      <section className="stack" aria-labelledby="layouts">
        <h2 id="layouts">Sidebar layout</h2>
        <div className="tool-presets">
          {presets.map((preset) => (
            <button
              key={preset.id}
              aria-pressed={JSON.stringify(preset.sections()) === current}
              onClick={() =>
                // Ask only before replacing an arrangement the user made.
                layout.customised &&
                !presets.some((p) => JSON.stringify(p.sections()) === current)
                  ? ask(preset.id)
                  : apply(preset.id)
              }
            >
              <strong>{preset.name}</strong>
              <span className="muted">{preset.about}</span>
            </button>
          ))}
        </div>
        {asked && (
          <div className="panel pad row" role="alert">
            <p>
              Replace your own sidebar layout with{" "}
              {presets.find((p) => p.id === asked)!.name}?
            </p>
            <button className="primary" onClick={() => apply(asked)}>
              Replace layout
            </button>
            <button onClick={() => ask("")}>Keep mine</button>
          </div>
        )}
      </section>
      {!wanted && !!projects.length && (
        <section aria-labelledby="work">
          <h2 id="work">Your projects</h2>
          <ul className="tool-list">
            {projects.map((item) => (
              <li key={item.id}>
                <div>
                  <button
                    className="tool-name"
                    onClick={() => navigate("/projects/" + item.id)}
                  >
                    {projectTitle(item, projects)}
                  </button>
                </div>
                <PinButton
                  target={{
                    kind: "project",
                    key: item.id,
                    project: "",
                    label: projectTitle(item, projects),
                  }}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
      {(Object.keys(groups) as Group[]).map((group) => {
        const items = matches.filter((item) => item.group === group);
        return items.length ? (
          <section key={group} aria-label={groups[group]}>
            <h2>{groups[group]}</h2>
            <ul className="tool-list">
              {items.map((item) => (
                <li key={item.id}>
                  <Tile name={item.name} />
                  <div>
                    <button className="tool-name" onClick={() => open(item)}>
                      {item.name}
                    </button>
                    <p className="muted">{item.description}</p>
                  </div>
                  <small className="muted">{status(item)}</small>
                  <button
                    aria-pressed={pinned.has(item.id)}
                    aria-label={
                      (pinned.has(item.id) ? "Unpin " : "Pin ") + item.name
                    }
                    onClick={() =>
                      layout.arrange(
                        pinned.has(item.id)
                          ? unpinTool(layout.sections, item.id)
                          : pinTool(layout.sections, item.id),
                      )
                    }
                  >
                    {pinned.has(item.id) ? "Pinned" : "Pin"}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ) : null;
      })}
      {!matches.length && <p className="muted">No tool matches “{query}”.</p>}
    </div>
  );
}
