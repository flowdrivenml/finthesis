import { useState } from "react";
import { PinButton } from "../PinButton";
import { BookOpen, Plus } from "lucide-react";
import type { Project, Workspace } from "../api";
import { Cover } from "../covers/Cover";
import { lookFor } from "../covers/look.ts";
import { useEnvironments } from "../Environments";
import { useLab } from "../lab";
import { NewNotebookDialog } from "../library/NewNotebookDialog";
import { editedOn, notebookTitle, projectTitle } from "../names";
import { NotebookActions } from "../NotebookActions";
import { editorFor, label, notebookList } from "../notebooks";
import { ProjectSettings } from "../ProjectCreator";
import { ImportTemplate } from "../ResearchTools";
import { ProjectRules } from "../SourceRules";
import { Imported } from "./Imported";
import { Others, OthersSetting } from "./Others";
import { Sessions, useMarimoSessions } from "./Sessions";
import { ShareResearch } from "./ShareResearch";

const tabs = {
  files: "Project files",
  overview: "Overview",
  notebooks: "Notebooks",
  environment: "Environment",
  settings: "Settings",
};
type Tab = keyof typeof tabs;

export function ProjectDashboard({
  project,
  workspace,
}: {
  project: Project;
  workspace: Workspace;
}) {
  const { navigate, projects } = workspace;
  const params = new URLSearchParams(location.search);
  const asked = params.get("tab") as Tab;
  const file = params.get("file") ?? "";
  const home: Tab = project.source ? "files" : "overview";
  const tab: Tab = asked in tabs ? asked : file ? "notebooks" : home;
  const [creating, create] = useState(params.has("new"));
  const [sharing, share] = useState(false);
  const [search, filter] = useState(file.split("/").pop() ?? "");
  const environments = useEnvironments();
  const lab = useLab(project.id);
  const marimo = useLab(project.id, "marimo");
  const sessions = useMarimoSessions(project.id);
  const entries = notebookList([project]);
  const recent = entries.slice(0, 5);
  const environment = environments.data?.find(
    (e) => e.id === project.environment,
  );
  const address = "/projects/" + project.id;
  const files = project.notebooks.filter((name) =>
    name.toLowerCase().includes(search.toLowerCase()),
  );
  const open = (name: string) =>
    (editorFor(name) === "marimo" ? marimo : lab).launch.mutate(name);
  const show = (name: string) =>
    navigate(address + "?file=" + encodeURIComponent(name));
  const overview = (
    <>
      <section className="stack">
        <h2>Research path</h2>
        {project.notebooks.length ? (
          <ol className="pj-path">
            {project.notebooks.map((name) => (
              <li key={name}>
                <button onClick={() => show(name)}>
                  <Cover
                    project={project.id}
                    look={lookFor(
                      name.slice("notebooks/".length),
                      project.covers?.[name.slice("notebooks/".length)],
                      project.cover_style,
                    )}
                  />
                  <span className="mono">
                    {name.slice("notebooks/".length)}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">
            No notebooks yet. Create one, or choose Use in Research in Datasets.
          </p>
        )}
      </section>
      <div className="pj-columns">
        <section>
          <h2>Recently edited</h2>
          <ul className="pj-lines">
            {recent.map((item) => (
              <li key={item.file}>
                <button className="pj-link" onClick={() => show(item.file)}>
                  {item.name}
                </button>
                <span className="muted">{editedOn(item.modified)}</span>
              </li>
            ))}
            {!recent.length && <li className="muted">Nothing yet.</li>}
          </ul>
        </section>
        <section>
          <h2>Shared by every notebook</h2>
          <ul className="pj-lines">
            <li>
              <button
                className="pj-link"
                onClick={() => navigate(address + "?tab=environment")}
              >
                Environment
              </button>
              <span className="muted">
                {environment
                  ? `${environment.name}, Python ${environment.python}`
                  : "Checking…"}
              </span>
            </li>
          </ul>
        </section>
      </div>
    </>
  );
  return (
    <div className="stack pj-dashboard">
      <div>
        <button className="pj-link" onClick={() => navigate("/projects")}>
          All projects
        </button>
        <div className="between">
          <div>
            <h1>{projectTitle(project, projects)}</h1>
            <p className="muted">{project.description}</p>
          </div>
          <div className="row">
            <PinButton
              target={{
                kind: "project",
                key: project.id,
                project: "",
                label: projectTitle(project, projects),
              }}
            />
            {!project.source && (
              <button onClick={() => navigate("/apps?project=" + project.id)}>
                Open project in
              </button>
            )}
            <button onClick={() => navigate("/datasets")}>
              Choose data for research
            </button>
            <button aria-expanded={sharing} onClick={() => share(!sharing)}>
              Share this research
            </button>
            <button className="primary" onClick={() => create(true)}>
              <Plus />
              New notebook
            </button>
          </div>
        </div>
      </div>
      <ProjectRules project={project.id} />
      {sharing && (
        <div className="cm-columns">
          <ShareResearch
            key={project.id}
            project={project}
            close={() => share(false)}
          />
          <Others key={project.id + "-others"} project={project} sharing />
        </div>
      )}
      <nav className="pj-tabs" aria-label="Project sections">
        {Object.entries(tabs)
          .filter(([id]) => id !== "files" || project.source)
          .map(([id, name]) => (
            <a
              key={id}
              href={address + "?tab=" + id}
              aria-current={id === tab ? "page" : undefined}
              onClick={(e) => {
                e.preventDefault();
                navigate(address + "?tab=" + id);
              }}
            >
              {name}
            </a>
          ))}
      </nav>
      {tab === "files" && project.source && (
        <Imported project={project} navigate={navigate} />
      )}
      {(marimo.error || lab.error) && tab !== "notebooks" && (
        <p role="alert">{(marimo.error ?? lab.error)?.message}</p>
      )}
      {tab === "overview" && overview}
      {tab === "notebooks" && (
        <>
          <div className="between">
            <h2>Notebooks</h2>
            <input
              type="search"
              aria-label="Search notebooks"
              placeholder="Search notebooks"
              value={search}
              onChange={(e) => filter(e.target.value)}
            />
          </div>
          {!files.length && (
            <p className="muted">
              {search
                ? "No matching notebooks."
                : "Create a notebook or bind a reviewed stream from Datasets."}
            </p>
          )}
          <ul className="pj-notebooks">
            {files.map((name) => {
              const short = name.slice("notebooks/".length);
              const editor = editorFor(name);
              return (
                <li key={name}>
                  <Cover
                    project={project.id}
                    look={lookFor(
                      short,
                      project.covers?.[short],
                      project.cover_style,
                    )}
                  />
                  <div>
                    <strong>{notebookTitle(short)}</strong>
                    <span className="mono muted">{name}</span>
                  </div>
                  <button
                    disabled={lab.busy || marimo.busy}
                    onClick={() => open(name)}
                  >
                    <BookOpen />
                    Open in {label[editor]}
                  </button>
                  <NotebookActions
                    status={
                      editor === "marimo"
                        ? sessions.data?.find((s) => s.notebook === name)
                        : lab.status
                    }
                    workspace={workspace}
                    project={project}
                    file={name}
                    home="/projects/"
                  />
                </li>
              );
            })}
          </ul>
          <Sessions
            project={project}
            lab={lab}
            marimo={marimo}
            sessions={sessions}
            navigate={navigate}
          />
        </>
      )}
      {tab === "environment" && (
        <section className="panel pad">
          <h2>Python environment</h2>
          <p className="muted">
            New notebooks in this project start with this environment.
          </p>
          <ProjectSettings project={project} open />
          <button onClick={() => navigate("/environments")}>
            Open environment management
          </button>
        </section>
      )}
      {tab === "settings" && (
        <>
          <section className="panel pad">
            <h2>Project details</h2>
            <dl className="facts">
              <div>
                <dt>Name</dt>
                <dd className="mono">{project.name}</dd>
              </div>
              <div>
                <dt>Description</dt>
                <dd>{project.description || "None"}</dd>
              </div>
              <div>
                <dt>Project ID</dt>
                <dd className="mono">{project.id}</dd>
              </div>
            </dl>
          </section>
          <ImportTemplate project={project} />
          <OthersSetting />
        </>
      )}
      {tab === home && !sharing && (
        <Others key={project.id} project={project} sharing={false} />
      )}
      {creating && (
        <NewNotebookDialog
          workspace={workspace}
          projects={projects}
          home="/projects/"
          initial={{
            project: project.id,
            editor: params.get("editor"),
            template: params.get("template"),
            environment: params.get("environment"),
          }}
          close={() => create(false)}
        />
      )}
    </div>
  );
}
