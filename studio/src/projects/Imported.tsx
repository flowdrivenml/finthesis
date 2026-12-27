/** The files of an imported project, readable at once. Nothing here runs. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Project } from "../api";
import type { components } from "../schema";
import { CodeBlock } from "../templates/highlight";
import { Markdown } from "../templates/markdown";
import { NotebookView } from "../templates/NotebookView";
import { DeleteImported } from "./DeleteImported";
import { readable } from "./importing.ts";
import { job } from "./job.ts";
import { MakeItRun } from "./MakeItRun";
import { OpenNotebook } from "./OpenNotebook";
import { OwnData } from "./OwnData";
import { UpdateImported } from "./UpdateImported";
import "../Templates.css";
import "./Import.css";

type Schema = components["schemas"];
type Entry = Schema["ImportEntry"];

const GROUPS = [
  ["notebook", "Notebooks"],
  ["script", "Scripts"],
  ["data", "Data files"],
  ["packages", "Package files"],
  ["document", "Documents"],
  ["other", "Other files"],
] as const;
const SHOWN = 200;

export const fileSize = (bytes: number | null | undefined) =>
  bytes == null
    ? "size unknown"
    : bytes < 1024
      ? bytes + " B"
      : bytes < 1024 ** 2
        ? (bytes / 1024).toFixed(0) + " KB"
        : (bytes / 1024 ** 2).toFixed(1) + " MB";

export function Imported({
  project,
  navigate,
}: {
  project: Project;
  navigate: (path: string) => void;
}) {
  const client = useQueryClient();
  const base = "/projects/" + project.id + "/import";
  const overview = useQuery({
    queryKey: ["import", project.id],
    queryFn: ({ signal }) => api<Schema["ImportOverview"]>(base, signal),
  });
  const [chosen, choose] = useState<string>();
  const [step, progress] = useState("");
  const fetching = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) =>
      job(base + path, body ?? {}, progress),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["import", project.id] }),
  });
  const data = overview.data;
  // A link to one notebook opens it straight away.
  const focus = data?.files.find((f) => f.path === data.record.focus)?.path;
  const path = chosen ?? focus ?? "";
  const file = useQuery({
    queryKey: ["import", project.id, path],
    queryFn: ({ signal }) =>
      api<Schema["ImportFile"]>(
        base + "/file?path=" + encodeURIComponent(path),
        signal,
      ),
    enabled: !!path,
  });
  if (overview.error) return <p role="alert">{overview.error.message}</p>;
  if (!data) return <p role="status">Reading the files…</p>;
  const { record } = data;
  const inFocus = (entry: Entry) =>
    !record.focus || focus || entry.path.startsWith(record.focus + "/");
  return (
    <div className="stack">
      <dl className="nb-facts">
        <dt>From</dt>
        <dd className="import-wrap">{record.source}</dd>
        {record.ref && (
          <>
            <dt>Version</dt>
            <dd>
              {record.ref} · {record.commit?.slice(0, 7)}
            </dd>
          </>
        )}
        <dt>Files</dt>
        <dd>{data.total}</dd>
        <dt>License</dt>
        <dd>{data.license || "None was found"}</dd>
        <dt>Code</dt>
        <dd>Not checked by FinThesis</dd>
      </dl>
      {data.warnings.map((warning) => (
        <p key={warning} className="tpl-notice" role="note">
          {warning}
        </p>
      ))}
      <MakeItRun
        project={project}
        environment={record.environment ?? ""}
        trusted={!!record.trusted}
        notebooks={data.files
          .filter((f) => f.kind === "notebook")
          .map((f) => f.path)}
        leftOut={record.left_out ?? {}}
      />
      {data.packages_changed && (
        <p className="tpl-notice" role="note">
          The packages the project asks for changed. Review them again.
        </p>
      )}
      {record.kind === "link" && (
        <UpdateImported
          project={project.id}
          source={record.source}
          navigate={navigate}
        />
      )}
      {record.kind === "link" && (
        <div className="row">
          <button
            disabled={fetching.isPending}
            onClick={() => fetching.mutate({ path: "/history" })}
          >
            Get the older history
          </button>
        </div>
      )}
      {!!record.large?.length && (
        <section aria-label="Large files">
          <h2>Large files not downloaded</h2>
          <ul className="pj-lines">
            {record.large.map((item) => (
              <li key={item.path}>
                <span className="mono import-wrap">{item.path}</span>
                <span className="muted">{fileSize(item.size)}</span>
                <button
                  disabled={fetching.isPending}
                  onClick={() =>
                    fetching.mutate({
                      path: "/download",
                      body: { path: item.path },
                    })
                  }
                >
                  Download
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {fetching.isPending && <p role="status">{step || "Starting"}…</p>}
      {fetching.isSuccess && <p role="status">Done.</p>}
      {fetching.error && <p role="alert">{fetching.error.message}</p>}
      <div className="import-browse">
        <nav aria-label="Project files">
          {data.readme_path && (
            <button
              className="import-file"
              aria-current={!path || undefined}
              onClick={() => choose("")}
            >
              README
            </button>
          )}
          {GROUPS.map(([kind, title]) => {
            const files = data.files.filter(
              (f) => f.kind === kind && inFocus(f),
            );
            if (!files.length) return null;
            return (
              <details
                key={kind}
                open={kind === "notebook" || kind === "script"}
              >
                <summary>
                  {title} <span className="muted">{files.length}</span>
                </summary>
                <ul>
                  {files.slice(0, SHOWN).map((entry) => (
                    <li key={entry.path}>
                      <button
                        className="import-file mono"
                        aria-current={entry.path === path || undefined}
                        title={entry.path + " · " + fileSize(entry.size)}
                        onClick={() => choose(entry.path)}
                      >
                        {entry.path}
                      </button>
                    </li>
                  ))}
                  {files.length > SHOWN && (
                    <li className="muted">
                      and {files.length - SHOWN} more in the folder
                    </li>
                  )}
                </ul>
              </details>
            );
          })}
          <p className="muted import-wrap">{data.root}</p>
        </nav>
        <article aria-label={path || "README"}>
          {!path ? (
            data.readme ? (
              <Markdown text={readable(data.readme)} anchor="readme" />
            ) : (
              <p className="muted">No README. Choose a file to read it.</p>
            )
          ) : (
            <>
              <h2 className="mono import-wrap">{path}</h2>
              {file.error && <p role="alert">{file.error.message}</p>}
              {file.isPending && <p role="status">Opening…</p>}
              {record.trusted && file.data?.notebook && (
                <OpenNotebook key={path} project={project} path={path} />
              )}
              {file.data?.notebook && (
                <OwnData
                  key={"data " + path}
                  project={project.id}
                  path={path}
                  folder={record.folder ?? ""}
                  open={choose}
                />
              )}
              {file.data?.notebook ? (
                <NotebookView preview={file.data.notebook} />
              ) : file.data?.text != null ? (
                <>
                  <CodeBlock
                    code={file.data.text}
                    language={path.endsWith(".py") ? "python" : "text"}
                    label={path}
                  />
                  {file.data.truncated && (
                    <p className="muted">Shortened. The file is longer.</p>
                  )}
                </>
              ) : (
                file.data && (
                  <p className="muted">
                    This file is not text ({fileSize(file.data.size)}).
                  </p>
                )
              )}
            </>
          )}
        </article>
      </div>
      <DeleteImported
        project={project}
        folder={record.folder ?? ""}
        environment={record.environment ?? ""}
        deleted={() => navigate("/projects")}
      />
    </div>
  );
}
