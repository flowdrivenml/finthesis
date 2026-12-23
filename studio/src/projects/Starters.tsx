import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { Mosaic } from "../covers/Mosaic";
import { displayName } from "../names";
import type { components } from "../schema";
import type { Template } from "../notebooks";
import "./Starters.css";

export type Starter = components["schemas"]["Starter"];

export const useStarters = () =>
  useQuery({
    queryKey: ["templates", "starters"],
    queryFn: ({ signal }) => api<Starter[]>("/research/starters", signal),
  });

export const useBundles = () =>
  useQuery({
    queryKey: ["templates", "bundles"],
    queryFn: ({ signal }) => api<Template[]>("/research/bundles", signal),
  });

export function StarterCards({
  items,
  navigate,
}: {
  items: Starter[];
  navigate: (path: string) => void;
}) {
  return (
    <ul className="starter-grid">
      {items.map((item) => (
        <li key={item.key} className="starter">
          <Mosaic names={item.notebooks} />
          <h3>{item.title}</h3>
          <p>{item.description}</p>
          <ul className="mono">
            {item.notebooks.map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
          <button
            aria-label={"Use " + item.title}
            onClick={() => navigate("/projects?new=1&starter=" + item.key)}
          >
            Use template
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Whole-project templates: built in first, then those saved in this workspace. */
export function WholeProjects({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  const starters = useStarters();
  const bundles = useBundles();
  return (
    <section aria-labelledby="whole-projects" className="stack">
      <h2 id="whole-projects">Whole projects</h2>
      {(starters.error || bundles.error) && (
        <p role="alert">{(starters.error || bundles.error)!.message}</p>
      )}
      <StarterCards items={starters.data ?? []} navigate={navigate} />
      {!!bundles.data?.length && (
        <ul className="starter-saved">
          {bundles.data.map((item) => (
            <li key={item.reference}>
              <span>
                {displayName(item.reference)}{" "}
                <span className="muted">saved in this workspace</span>
              </span>
              <button
                onClick={() =>
                  navigate(
                    "/projects?new=1&bundle=" +
                      encodeURIComponent(item.reference),
                  )
                }
              >
                Use template
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
