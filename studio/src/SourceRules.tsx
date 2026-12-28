/** The rules of a source's data: read and accepted before anything is asked,
 * and shown beside the data afterwards. */
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";
import "./MoreSource.css";

type Rules = components["schemas"]["Rules"];

export function RulesText({ rules }: { rules: Rules }) {
  return (
    <>
      <h2 className="ms-rules-title">{rules.title}</h2>
      {rules.lines?.length === 1 && <p>{rules.lines[0]}</p>}
      {(rules.lines?.length ?? 0) > 1 && (
        <ol>
          {rules.lines!.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ol>
      )}
      <p>
        {Object.entries(rules.links).map(([name, url], i) => (
          <span key={url}>
            {i > 0 && " · "}
            <a href={url} target="_blank" rel="noreferrer">
              {name}
            </a>
          </span>
        ))}
      </p>
    </>
  );
}

/** On a project that uses such data. */
export function ProjectRules({ project }: { project: string }) {
  const rules = useQuery({
    queryKey: ["project-rules", project],
    queryFn: ({ signal }) =>
      api<Rules[]>(`/get-data/more/project/${project}/rules`, signal),
  });
  return (
    <>
      {(rules.data ?? []).map((found) => (
        <section
          key={found.source}
          className="panel pad ms-rules"
          aria-label={"Rules for this project's data: " + found.source}
        >
          <RulesText rules={found} />
        </section>
      ))}
    </>
  );
}
