import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  ArrowRight,
  BookOpen,
  Boxes,
  ChevronRight,
  Database,
  Download,
  FolderPlus,
  FolderOpen,
  LayoutTemplate,
  Plus,
  FileInput,
  ListTree,
  ChartNoAxesCombined,
} from "lucide-react";
import { api, type Workspace } from "./api";
import { myDataPath } from "./tools";
import type { components } from "./schema";
import { label } from "./notebooks";
import { useEnvironments } from "./Environments";
import { ImportBox } from "./projects/ImportBox";
import { notebookCount } from "./names";
import { editorTab, notebookList } from "./notebooks";
import { useMutation } from "@tanstack/react-query";
import { post } from "./api";
import portrait from "../../docs/content/assets/branding/portrait-small.webp";

type Schema = components["schemas"];
export default function Overview({
  context,
  project,
  projects,
  select,
  navigate,
}: Workspace) {
  const envs = useEnvironments();
  const scope = context.environment + ":" + context.registry;
  const sessions = useQuery({
    queryKey: ["sessions", scope],
    queryFn: ({ signal }) =>
      api<Schema["SessionInfo"][]>("/editor/sessions", signal),
    refetchInterval: 5000,
  });
  const mine = useQuery({
    queryKey: ["my-data", "home"],
    queryFn: ({ signal }) => api<Schema["MyPage"]>("/my-data", signal),
  });
  const files = notebookList(projects);
  const latest = projects.toSorted(
    (a, b) =>
      Number(b.id === project) - Number(a.id === project) ||
      Math.max(0, ...Object.values(b.modified)) -
        Math.max(0, ...Object.values(a.modified)),
  );
  const current = latest[0];
  const create = () =>
    navigate(
      current
        ? "/notebooks/" + current.id + "?new=1"
        : "/projects?new=notebook",
    );
  const launch = useMutation({
    mutationFn: async ({
      item,
      tab,
    }: {
      item: (typeof files)[number];
      tab: Window | null;
    }) => {
      const status = await post<Schema["Status"]>(
        "/projects/" +
          item.project.id +
          (item.editor === "marimo" ? "/marimo/" : "/lab/") +
          "open",
        { notebook: item.file },
      );
      if (!status.url) throw new Error(status.message);
      if (tab) tab.location.replace(status.url);
      return status;
    },
    onError: (_, args) => args.tab?.close(),
    onSuccess: (_, args) => {
      select(args.item.project.id);
      void sessions.refetch();
    },
  });
  const targets = [
    ["Get data", "Download from exchanges", Download, "/get-data", "cyan"],
    ["Add files", "Data you have", FileInput, "/my-data?add=own", "violet"],
    ["Instruments", "What can be traded", ListTree, "/instruments", "gold"],
    [
      "Investigate",
      "Research studies",
      ChartNoAxesCombined,
      "/studies",
      "green",
    ],
  ] as const;
  return (
    <div className="research-home stack">
      <section className="home-lead">
        <img src={portrait} alt="" />
        <h1>
          {files.length
            ? "Continue researching"
            : "Every thesis begins with data."}
        </h1>
        <p>
          {files.length
            ? "Open a notebook or start a new investigation."
            : "Create a project to keep your notebooks, data and Python environment together."}
        </p>
        <div className="row">
          <button className="primary" onClick={create}>
            <Plus />
            New notebook
          </button>
          <button onClick={() => navigate("/projects?new=1")}>
            <FolderPlus />
            New project
          </button>
          <button onClick={() => navigate("/templates")}>
            <LayoutTemplate />
            Browse templates
          </button>
        </div>
        <ImportBox navigate={navigate} />
      </section>
      {!!sessions.data?.length && (
        <div className="panel pad row">
          <span className="active-dot" />
          Active sessions
          {sessions.data.map((s) => (
            <button
              key={s.instance ?? s.project_id + s.notebook}
              onClick={() => navigate("/notebooks/" + s.project_id)}
            >
              {label[s.editor]} ·{" "}
              {s.notebook?.split("/").pop() ??
                projects.find((p) => p.id === s.project_id)?.name}{" "}
              · {s.state}
              <ArrowUpRight />
            </button>
          ))}
        </div>
      )}
      <div className="home-sheets">
        <section className="panel">
          <div className="between pad">
            <h2>
              <BookOpen /> Recent notebooks
            </h2>
            <button
              className="quiet"
              onClick={() => navigate("/notebooks?all=1")}
            >
              View all <ArrowRight />
            </button>
          </div>
          {launch.error && (
            <p role="alert" className="pad">
              {launch.error.message}
            </p>
          )}
          {launch.data?.url && (
            <a
              className="quiet pad"
              target="_blank"
              rel="noreferrer"
              href={launch.data.url}
            >
              Return to editor ↗
            </a>
          )}
          {files.slice(0, 5).map((item) => (
            <button
              className="home-item"
              key={item.project.id + item.file}
              disabled={launch.isPending}
              onClick={() => launch.mutate({ item, tab: editorTab() })}
            >
              <span className="file-format" data-editor={item.editor}>
                {item.editor === "marimo" ? "PY" : "NB"}
              </span>
              <span>
                <strong>{item.name}</strong>
                <small>
                  {item.project.name} · {label[item.editor]} ·{" "}
                  {envs.data?.find((x) => x.id === item.environment)?.name ??
                    "Check Python environment"}
                </small>
              </span>
              <time dateTime={new Date(item.modified * 1000).toISOString()}>
                {new Date(item.modified * 1000).toLocaleDateString(undefined, {
                  month: "short",
                  day: "numeric",
                })}
              </time>
              <ArrowUpRight />
            </button>
          ))}
          {!files.length && (
            <div className="home-empty">
              <h3>Start with a notebook</h3>
              <p>
                Choose a blank page or a guided template, then add data to it
                from My data.
              </p>
              <button className="quiet" onClick={create}>
                Create a notebook <ArrowRight />
              </button>
            </div>
          )}
        </section>
        <section className="panel">
          <div className="between pad">
            <h2>
              <FolderOpen /> Projects
            </h2>
            <button className="quiet" onClick={() => navigate("/projects")}>
              Browse <ArrowRight />
            </button>
          </div>
          {latest.slice(0, 4).map((p) => (
            <button
              className="home-item"
              key={p.id}
              onClick={() => {
                select(p.id);
                navigate("/projects/" + p.id);
              }}
            >
              <span>
                <strong>{p.name}</strong>
                <small>
                  {notebookCount(p)} notebook
                  {notebookCount(p) === 1 ? "" : "s"} ·{" "}
                  {envs.data?.find((e) => e.id === p.environment)?.name ??
                    "Check Python environment"}
                </small>
              </span>
              <ChevronRight />
            </button>
          ))}
          {!current && (
            <div className="home-empty">
              <h3>Your project library</h3>
              <p>Projects in this checkout appear here.</p>
              <button
                className="quiet"
                onClick={() => navigate("/projects?new=1")}
              >
                Create a project <ArrowRight />
              </button>
            </div>
          )}
        </section>
        <section className="panel">
          <div className="between pad">
            <h2>
              <Database /> My data
            </h2>
            <button className="quiet" onClick={() => navigate("/my-data")}>
              All data <ArrowRight />
            </button>
          </div>
          {mine.error && <p role="alert">{mine.error.message}</p>}
          {mine.data?.items.slice(0, 3).map((item) => (
            <button
              key={item.kind + "/" + item.name}
              className="home-item"
              onClick={() =>
                navigate(myDataPath({ open: item.kind + "/" + item.name }))
              }
            >
              <span>
                <strong>{item.name}</strong>
                <small>
                  {item.type} · {item.source}
                  {item.start ? " · from " + item.start.slice(0, 10) : ""}
                </small>
              </span>
              <ChevronRight />
            </button>
          ))}
          {mine.data && !mine.data.items.length && (
            <div className="home-empty">
              <h3>No data yet</h3>
              <p>Download it from an exchange, or add files you have.</p>
              <button className="quiet" onClick={() => navigate("/get-data")}>
                Get data <ArrowRight />
              </button>
            </div>
          )}
        </section>
        <section className="panel">
          <div className="between pad">
            <h2>
              <Boxes /> Python environments
            </h2>
            <button className="quiet" onClick={() => navigate("/environments")}>
              Manage <ArrowRight />
            </button>
          </div>
          {envs.error && <p role="alert">{envs.error.message}</p>}
          {envs.data?.slice(0, 3).map((env) => (
            <button
              key={env.id}
              className="home-item"
              onClick={() => navigate("/environments")}
            >
              <span>
                <strong>{env.name}</strong>
                <small>
                  Python {env.python} ·{" "}
                  {env.available ? env.count + " packages" : "Unavailable"}
                </small>
              </span>
              <ChevronRight />
            </button>
          ))}
        </section>
      </div>
      <div className="home-start">
        {targets.map(([title, text, Icon, path, color]) => (
          <button key={path} onClick={() => navigate(path)}>
            <Icon style={{ color: "var(--" + color + ")" }} />
            <span>
              <strong>{title}</strong>
              <small>{text}</small>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
