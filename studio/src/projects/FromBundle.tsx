import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post } from "../api";
import { TemplateParameters } from "../NotebookFields";
import { parameters, type Template } from "../notebooks";
import type { components } from "../schema";

/** Create a project from a saved template, after reviewing its files. */
export function FromBundle({
  item,
  choose,
}: {
  item: Template;
  choose: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [params, change] = useState<Record<string, string>>({});
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (confirm?: string) =>
      post<components["schemas"]["ProjectPreview"]>("/research/bundles", {
        name,
        parameters: parameters(item, params),
        reference: item.reference,
        confirm,
      }),
    onSuccess: async (data) => {
      if (data.project_id) {
        await client.invalidateQueries({ queryKey: ["projects"] });
        choose(data.project_id);
      }
    },
  });
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(save.data?.digest);
      }}
    >
      <fieldset disabled={save.isPending} className="stack">
        <label>
          New project name
          <input
            required
            value={name}
            onChange={(e) => {
              save.reset();
              setName(e.target.value);
            }}
          />
        </label>
        <TemplateParameters
          template={item}
          params={params}
          change={(v) => {
            save.reset();
            change(v);
          }}
        />
        {save.data && (
          <div className="stack">
            <code>{save.data.fingerprint}</code>
            <ul>
              {save.data.files.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          </div>
        )}
        {save.error && <p role="alert">{save.error.message}</p>}
        <button>
          {save.data ? "Create reviewed project" : "Preview project"}
        </button>
      </fieldset>
    </form>
  );
}
