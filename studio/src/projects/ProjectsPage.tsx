import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { api, post, type Project, type Workspace } from "../api";
import { ChangeCover } from "../covers/ChangeCover";
import { Cover } from "../covers/Cover";
import { lookFor, projectLook } from "../covers/look.ts";
import { useEnvironments } from "../Environments";
import { editedOn, notebookCount, notebookTitle, projectTitle } from "../names";
import { NewNotebookDialog, SCRATCH } from "../library/NewNotebookDialog";
import { ProjectCreator } from "../ProjectCreator";
import { ResearchTools } from "../ResearchTools";
import type { components } from "../schema";
import { ImportBox } from "./ImportBox";
import { StarterCards, useStarters } from "./Starters";

const short = (file: string) => file.slice("notebooks/".length);
const edited = (p: Project) => Math.max(0, ...Object.values(p.modified));
const coverOf = (p: Project, name: string) =>
  lookFor(name, p.covers?.[name], p.cover_style);
const count = (p: Project) =>
  `${notebookCount(p)} ${notebookCount(p) === 1 ? "notebook" : "notebooks"}`;

/** Up to three covers, the order book first because it reads best large. */
function Preview({
  project,
  projects,
  open,
}: {
  project: Project;
  projects: Project[];
  open: () => void;
}) {
  const environments = useEnvironments();
  const names = project.notebooks.map(short);
  const [big, enlarge] = useState(
    () => names.find((n) => coverOf(project, n).art === "depth") ?? names[0],
  );
  const shown = names.includes(big) ? big : names[0];
  const [covering, cover] = useState(false);
  return (
    <section className="pj-selected" aria-label="Selected project">
      <div className="pj-selected-text">
        <h2>{projectTitle(project, projects)}</h2>
        <p>{project.description}</p>
        <dl className="nb-facts">
          <dt>Environment</dt>
          <dd>
            {environments.data?.find((e) => e.id === project.environment)
              ?.name ?? (environments.data ? "Unavailable" : "Checking…")}
          </dd>
          <dt>Notebooks</dt>
          <dd>{notebookCount(project)}</dd>
          <dt>Last edited</dt>
          <dd>{edited(project) ? editedOn(edited(project)) : "Not yet"}</dd>
        </dl>
        <div className="row pj-selected-actions">
          <button className="primary" onClick={open}>
            Open project
          </button>
          <button onClick={() => cover(true)}>Change cover</button>
        </div>
      </div>
      {shown ? (
        <div className="pj-gallery">
          <span className="pj-file mono">{shown}</span>
          <Cover
            project={project.id}
            look={coverOf(project, shown)}
            title={notebookTitle(shown)}
            size="large"
          />
          <div className="pj-strip" role="group" aria-label="Notebooks">
            {names.map((name) => (
              <button
                key={name}
                aria-pressed={name === shown}
                aria-label={name}
                title={name}
                onClick={() => enlarge(name)}
              >
                <Cover project={project.id} look={coverOf(project, name)} />
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="pj-gallery">
          <span className="pj-file">
            {project.source
              ? "Imported. Open the project to read its files."
              : "This project has no notebooks yet."}
          </span>
          <Cover
            project={project.id}
            look={projectLook(project.name, project.cover)}
            title={projectTitle(project, projects)}
            size="large"
          />
        </div>
      )}
      {covering && (
        <ChangeCover
          project={project}
          title={projectTitle(project, projects)}
          close={() => cover(false)}
        />
      )}
    </section>
  );
}

function ScratchRow({
  pad,
  file,
  workspace,
}: {
  pad: Project;
  file: string;
  workspace: Workspace;
}) {
  const client = useQueryClient();
  const name = short(file);
  const destinations = workspace.projects.filter((p) => p.id !== pad.id);
  const move = useMutation({
    mutationFn: async (target: string) => {
      const endpoint = "/projects/" + pad.id + "/notebook";
      const saved = await api<components["schemas"]["Inspection"]>(
        endpoint + "?file=" + encodeURIComponent(name),
      );
      await post(endpoint, {
        action: "move",
        file: name,
        version: saved.version,
        name: name.slice(0, name.lastIndexOf(".")),
        target,
      });
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
  return (
    <li>
      <Cover project={pad.id} look={coverOf(pad, name)} />
      <button
        className="pj-link mono"
        onClick={() =>
          workspace.navigate(
            "/notebooks/" + pad.id + "?file=" + encodeURIComponent(file),
          )
        }
      >
        {name}
      </button>
      <select
        aria-label={"Move " + name + " to project"}
        value=""
        disabled={move.isPending || !destinations.length}
        onChange={(e) => move.mutate(e.target.value)}
      >
        <option value="">
          {destinations.length ? "Move to project" : "Create a project first"}
        </option>
        {destinations.map((p) => (
          <option key={p.id} value={p.id}>
            {projectTitle(p, workspace.projects)}
          </option>
        ))}
      </select>
      {move.error && <p role="alert">{move.error.message}</p>}
    </li>
  );
}

function Scratchpad({
  pad,
  workspace,
}: {
  pad?: Project;
  workspace: Workspace;
}) {
  const [creating, create] = useState(false);
  return (
    <section className="pj-scratch" aria-label="Scratchpad">
      <div className="between">
        <div>
          <h2>Scratchpad</h2>
          <p className="muted">
            Quick notebooks that don&apos;t belong to a project yet.
          </p>
        </div>
        <button onClick={() => create(true)}>New scratch notebook</button>
      </div>
      {pad && (
        <ul>
          {pad.notebooks.map((file) => (
            <ScratchRow
              key={file}
              pad={pad}
              file={file}
              workspace={workspace}
            />
          ))}
        </ul>
      )}
      {creating && (
        <NewNotebookDialog
          workspace={workspace}
          projects={workspace.projects}
          initial={{ project: pad?.id ?? SCRATCH }}
          close={() => create(false)}
        />
      )}
    </section>
  );
}

export function ProjectsPage({ workspace }: { workspace: Workspace }) {
  const { projects, project, context, navigate, select } = workspace;
  const params = new URLSearchParams(location.search);
  const inventory = useQuery({
    queryKey: ["projects", context.environment + ":" + context.registry],
    queryFn: ({ signal }) => api<Project[]>("/projects", signal),
  });
  const starters = useStarters();
  const [query, search] = useState("");
  const [chosen, choose] = useState(params.has("all") ? "" : project);
  const filter = query.trim().toLowerCase();
  const pad = projects.find((p) => p.kind === "scratchpad");
  const research = projects.filter((p) => p !== pad);
  const ordered = [...research].sort(
    (a, b) => edited(b) - edited(a) || a.name.localeCompare(b.name),
  );
  const shown = ordered.filter((p) =>
    [p.name, projectTitle(p), p.description].some((v) =>
      v.toLowerCase().includes(filter),
    ),
  );
  const selected = shown.find((p) => p.id === chosen) ?? shown[0];
  const open = (id: string) => {
    select(id);
    navigate("/projects/" + id);
  };
  const card = (p: Project) => (
    <li key={p.id} className="pj-card">
      <button
        className="pj-pick"
        aria-pressed={p === selected}
        onClick={() => choose(p.id)}
      >
        <span className="pj-cover" aria-hidden="true">
          <Cover
            project={p.id}
            look={projectLook(p.name, p.cover)}
            title={projectTitle(p, projects)}
          />
        </span>
        <strong>{projectTitle(p, projects)}</strong>
        <span className="muted pj-about" title={p.description}>
          {p.description}
        </span>
        <span className="muted">
          {count(p)}
          {edited(p) ? ", edited " + editedOn(edited(p)) : ""}
        </span>
      </button>
      <button
        aria-label={"Open " + projectTitle(p, projects)}
        onClick={() => open(p.id)}
      >
        Open
      </button>
    </li>
  );
  return (
    <div className="stack pj-page">
      <div className="between">
        <h1>Projects</h1>
        <div className="row">
          <label className="nb-search">
            <Search aria-hidden="true" />
            <input
              type="search"
              aria-label="Search projects"
              placeholder="Search projects"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <button
            className="primary"
            onClick={() => navigate("/projects?new=1")}
          >
            <Plus />
            New project
          </button>
        </div>
      </div>
      <ImportBox navigate={navigate} />
      {inventory.error && (
        <div className="row" role="alert">
          <p>{inventory.error.message}</p>
          <button onClick={() => inventory.refetch()}>Try again</button>
        </div>
      )}
      {inventory.isPending && <p role="status">Loading projects…</p>}
      {selected && (
        <Preview
          key={selected.id}
          project={selected}
          projects={projects}
          open={() => open(selected.id)}
        />
      )}
      {inventory.data && !shown.length && (
        <div className="nb-none">
          <p>
            {filter
              ? "No projects match this search."
              : "No projects yet. A project keeps related notebooks and their environment together."}
          </p>
          {filter && <button onClick={() => search("")}>Clear search</button>}
        </div>
      )}
      <ul className="pj-grid">{shown.slice(0, 3).map(card)}</ul>
      {!filter && !!starters.data?.length && (
        <section aria-label="Start from a template">
          <div className="between">
            <h2>Start from a template</h2>
            <button onClick={() => navigate("/templates")}>
              See all templates
            </button>
          </div>
          <StarterCards items={starters.data} navigate={navigate} />
        </section>
      )}
      {shown.length > 3 && (
        <ul className="pj-grid">{shown.slice(3).map(card)}</ul>
      )}
      <Scratchpad pad={pad} workspace={workspace} />
      <ResearchTools project={selected} navigate={navigate} />
      {params.has("new") && (
        <Dialog.Root open>
          <Dialog.Portal>
            <Dialog.Overlay className="overlay" />
            <Dialog.Content
              className="nb-dialog pj-new"
              aria-describedby={undefined}
              onEscapeKeyDown={(e) => e.preventDefault()}
              onInteractOutside={(e) => e.preventDefault()}
            >
              <Dialog.Title className="sr-only">New project</Dialog.Title>
              <ProjectCreator key={location.search} workspace={workspace} />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      )}
    </div>
  );
}
