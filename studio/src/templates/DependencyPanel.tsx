import { useQuery } from "@tanstack/react-query";
import { post } from "../api";
import { EnvironmentSelect } from "../Environments";
import { selection, type Compatibility, type Item } from "./model";

const states = {
  compatible: ["Compatible", "✓"],
  managed: ["Managed", "◆"],
  missing: ["Missing", "!"],
  incompatible: ["Incompatible", "✕"],
  unknown: ["Unknown", "?"],
} as const;
const origins = {
  declared: "Declared",
  detected: "Detected import",
  optional: "Optional import",
  local: "Local module",
};

export function useCompatibility(
  item: Item,
  project: string,
  environment: string,
) {
  return useQuery({
    queryKey: [
      "templates",
      "compatibility",
      project,
      item.editor,
      item.reference,
      item.fingerprint,
      environment,
    ],
    queryFn: ({ signal }) => {
      signal.throwIfAborted();
      return post<Compatibility>("/templates/compatibility", {
        ...selection(item, project),
        environment,
      });
    },
    retry: false,
  });
}

export function compatibilitySummary(data: Compatibility) {
  const count = (status: string) =>
    data.dependencies.filter((d) => d.status === status).length;
  const problems = [
    count("missing") && `${count("missing")} missing`,
    count("incompatible") && `${count("incompatible")} incompatible`,
    count("unknown") && `${count("unknown")} unresolved`,
  ].filter(Boolean);
  return problems.length
    ? problems.join(", ")
    : "No missing packages were found";
}

export function DependencyPanel({
  item,
  project,
  environment,
  choose,
  navigate,
}: {
  item: Item;
  project: string;
  environment: string;
  choose: (id: string) => void;
  navigate: (path: string) => void;
}) {
  const result = useCompatibility(item, project, environment);
  const data = result.data;
  const needs = data?.dependencies.some(
    (d) => d.status === "missing" || d.status === "incompatible",
  );
  return (
    <div className="tpl-environment stack">
      <div className="between">
        <EnvironmentSelect value={environment} onChange={choose} />
        <button type="button" onClick={() => navigate("/environments")}>
          {needs ? "Review missing packages" : "Open environment management"}
        </button>
      </div>
      {result.error && <p role="alert">{result.error.message}</p>}
      {result.isPending && <p role="status">Reading installed packages…</p>}
      {data && (
        <>
          <p>
            <strong>{data.name}</strong> · Python {data.python} ·{" "}
            {data.packages} installed packages · {compatibilitySummary(data)}
          </p>
          {data.dependencies.length ? (
            <div className="tpl-table" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    {[
                      "Package",
                      "Required",
                      "Installed",
                      "Status",
                      "Source",
                    ].map((name) => (
                      <th key={name} scope="col">
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.dependencies.map((d) => (
                    <tr key={d.name}>
                      <th scope="row">
                        <code>{d.name}</code>
                        {d.module && d.module !== d.name && (
                          <small> import {d.module}</small>
                        )}
                      </th>
                      <td>{d.required || "Any version"}</td>
                      <td>{d.installed || "—"}</td>
                      <td>
                        <span className={"tpl-status " + d.status}>
                          <span aria-hidden="true">{states[d.status][1]}</span>
                          {states[d.status][0]}
                        </span>
                        {d.note && <small>{d.note}</small>}
                      </td>
                      <td>{origins[d.origin]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>No third-party packages are declared or imported.</p>
          )}
          <p className="muted">
            Imports are read from the source without running it, so dynamically
            loaded packages can be missed. Managed packages belong to the
            FinThesis toolchain. Nothing is installed from this page.
          </p>
        </>
      )}
    </div>
  );
}
