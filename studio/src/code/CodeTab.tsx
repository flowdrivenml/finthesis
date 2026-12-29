import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { Compare } from "./Compare";
import { Guide } from "./Guide";
import { Offers } from "./Offers";
import { ProgramPanel } from "./ProgramPanel";
import { languageName, outcomeName, type Schema } from "./types";
import "./Code.css";

export function usePrograms(project: string) {
  return useQuery({
    queryKey: ["programs", project, "list"],
    queryFn: ({ signal }) =>
      api<Schema["Programs"]>("/projects/" + project + "/programs", signal),
  });
}

export type Notebook = { file: string; name: string; row: ReactNode };

/**
 * Notebooks and programs together. Without programs, the notebooks are the
 * whole page, as they always were.
 */
export function CodeTab({
  project,
  notebooks,
  chosen,
  search,
  empty,
}: {
  project: string;
  notebooks: Notebook[];
  chosen: string;
  search: string;
  empty: string;
}) {
  const programs = usePrograms(project);
  const found = programs.data?.programs ?? [];
  const [at, setAt] = useState(chosen);
  const program = found.find((p) => p.id === at);
  const notebook = program
    ? undefined
    : (notebooks.find((n) => n.file === at) ?? notebooks[0]);
  const current = program ?? (notebook ? undefined : found[0]);
  const matching = found.filter((p) =>
    p.name.toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <div className="stack">
      {programs.error && <p role="alert">{programs.error.message}</p>}
      {programs.data?.untrusted && found.length > 0 && (
        <p role="alert">{programs.data.untrusted}</p>
      )}
      {!found.length ? (
        <>
          {!notebooks.length && <p className="muted">{empty}</p>}
          <ul className="pj-notebooks">
            {notebooks.map((item) => (
              <li key={item.file}>{item.row}</li>
            ))}
          </ul>
        </>
      ) : (
        <div className="code-split">
          <nav className="code-nav" aria-label="Code in this project">
            <ul className="panel code-index">
              {notebooks.map((item) => (
                <li key={item.file}>
                  <button
                    aria-current={item === notebook}
                    onClick={() => setAt(item.file)}
                  >
                    <span>
                      <strong>{item.name}</strong>
                      <small className="muted">Python notebook</small>
                    </span>
                  </button>
                </li>
              ))}
              {matching.map((item) => (
                <li key={item.id}>
                  <button
                    aria-current={item === current}
                    onClick={() => setAt(item.id)}
                  >
                    <span>
                      <strong>{item.name}</strong>
                      <small className="muted">
                        {languageName[item.language]}
                      </small>
                    </span>
                    <span className="muted">
                      {item.problem
                        ? "Check"
                        : item.last
                          ? outcomeName[item.last]
                          : "New"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          {current ? (
            <ProgramPanel
              key={current.id}
              project={project}
              program={current}
              untrusted={programs.data!.untrusted}
            />
          ) : (
            <ul className="pj-notebooks">
              {notebook && <li key={notebook.file}>{notebook.row}</li>}
            </ul>
          )}
        </div>
      )}
      {found.length > 0 && <Compare project={project} />}
      {found.length > 0 && <Guide project={project} />}
      {programs.data && (
        <Offers project={project} offers={programs.data.offers} made={setAt} />
      )}
    </div>
  );
}
