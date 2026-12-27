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
  Workflow,
  ChartNoAxesCombined,
} from "lucide-react";
import { api, type Workspace } from "./api";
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
  const datasets = useQuery({
    queryKey: ["datasets", scope, "home"],
    queryFn: ({ signal }) =>
      api<Schema["Page"]>("/datasets?stage=Merged", signal),
  });
  const operations = useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) =>
      api<{
        operations: {
          id: string;
          action: string;
          reference: string;
          state: string;
          active: boolean;
          error?: string;
        }[];
      }>("/operations", signal),
    refetchInterval: 5000,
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
    [
      "Acquire",
      "Exchange archives",
      Download,
      "/workflows?family=acquisition",
      "cyan",
    ],
    [
      "Register",
      "Local recordings",
      FileInput,
      "/workflows?family=registration",
      "violet",
    ],
    ["Prepare", "Historical workflows", Workflow, "/workflows", "gold"],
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
            : "Create a project to keep your notebooks, data selections and Python environment together."}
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
      {operations.data &&
        (operations.data.operations.some((op) => op.active) ||
          operations.data.operations.some((op) => op.error)) && (
          <div className="panel pad stack">
            <div className="between">
              <h2>Operations</h2>
              <button className="quiet" onClick={() => navigate("/runs")}>
                Run history <ArrowRight />
              </button>
            </div>
            {operations.data.operations
              .filter((op) => op.active || op.error)
              .slice(0, 4)
              .map((op) => (
                <button
                  key={op.id}
                  className="home-item"
                  onClick={() =>
                    navigate("/runs?operation=" + encodeURIComponent(op.id))
                  }
                >
                  <span>
                    <strong>
                      {op.action} · {op.reference}
                    </strong>
                    <small>{op.error ?? op.state}</small>
                  </span>
                  <ChevronRight />
                </button>
              ))}
          </div>
        )}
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
                Choose a blank page, a guided template or a stream from a
                registered publication.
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
              <Database /> Research datasets
            </h2>
            <button className="quiet" onClick={() => navigate("/datasets")}>
              All stages <ArrowRight />
            </button>
          </div>
          {datasets.error && <p role="alert">{datasets.error.message}</p>}
          {datasets.data?.rows.slice(0, 3).map((row) => (
            <button
              key={row.key}
              className="home-item"
              onClick={() =>
                navigate("/datasets/Merged/" + encodeURIComponent(row.key))
              }
            >
              <span>
                <strong>
                  {row.synthetic ? "Legacy sample · " : ""}Merged publication{" "}
                  {row.publication}
                </strong>
                <small>
                  {row.start ?? "Check coverage"} · {row.file_count} file
                  {row.file_count === "1" ? "" : "s"}
                </small>
              </span>
              <ChevronRight />
            </button>
          ))}
          {datasets.data && !datasets.data.rows.length && (
            <div className="home-empty">
              <h3>No merged publications yet</h3>
              <p>
                Use your own recordings or prepare a Bybit BTCUSDT timeline from
                trades and order book updates.
              </p>
              <button
                className="quiet"
                onClick={() =>
                  navigate("/workflows?family=pipeline&recipe=bybit_quickstart")
                }
              >
                Review the Bybit recipe <ArrowRight />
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
