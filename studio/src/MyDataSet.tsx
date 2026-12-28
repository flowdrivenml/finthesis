/** One dataset of My data, in the panel beside the list. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { displayName, notebookTitle } from "./names";
import type { components } from "./schema";
import { day, size, utc } from "./time";

type Schema = components["schemas"];
type Item = Schema["MyItem"];
type Detail = Schema["MyDetail"];

const dates = (item: Item) => {
  const from = day(item.start);
  const to = day(item.end);
  return !from ? "dates unknown" : from === to ? from : `${from} to ${to}`;
};

function useAppend() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schema["MyAppend"]) =>
      post<Schema["MyAppended"]>("/my-data/notebook", body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
}

function Result({ state }: { state: ReturnType<typeof useAppend> }) {
  if (state.error) return <p role="alert">{state.error.message}</p>;
  if (!state.data) return null;
  return (
    <p role="status">
      {state.data.added
        ? `Added as ${state.data.variable} to ${state.data.notebook}.`
        : `${state.data.notebook} already loads this dataset.`}
    </p>
  );
}

function AddLine({ item, workspace }: { item: Item; workspace: Workspace }) {
  const notebooks = useQuery({
    queryKey: ["my-data", "notebooks"],
    queryFn: ({ signal }) =>
      api<Schema["MyNotebook"][]>("/my-data/notebooks", signal),
  });
  const [chosen, choose] = useState("");
  const append = useAppend();
  if (item.kind !== "canonical" || !notebooks.data) return null;
  const target =
    notebooks.data.find((n) => n.project + "/" + n.file === chosen) ??
    notebooks.data[0];
  if (!target)
    return (
      <button type="button" onClick={() => workspace.navigate("/notebooks")}>
        Create a notebook first
      </button>
    );
  return (
    <div className="ds-add">
      <select
        aria-label={"Notebook for " + item.name}
        value={target.project + "/" + target.file}
        onChange={(e) => choose(e.target.value)}
      >
        {notebooks.data.map((n) => (
          <option key={n.project + n.file} value={n.project + "/" + n.file}>
            {displayName(n.project_name)} · {notebookTitle(n.file)}
          </option>
        ))}
      </select>
      <button
        type="button"
        disabled={target.open || append.isPending}
        onClick={() =>
          append.mutate({
            kind: "canonical",
            name: item.name,
            project: target.project,
            notebook: target.file,
          })
        }
      >
        Add to notebook
      </button>
      {target.open && <p className="muted">Close that notebook first.</p>}
      <Result state={append} />
    </div>
  );
}

export default function MyDataSet({
  kind,
  name,
  workspace,
}: {
  kind: "raw" | "canonical";
  name: string;
  workspace: Workspace;
}) {
  const client = useQueryClient();
  const key = ["my-data", "dataset", kind, name];
  const [removing, confirm] = useState(false);
  const detail = useQuery({
    queryKey: key,
    queryFn: ({ signal }) =>
      api<Detail>(
        "/my-data/dataset?" + new URLSearchParams({ kind, name }),
        signal,
      ),
  });
  const check = useMutation({
    mutationFn: () => post<Detail>("/my-data/check", { kind, name }),
    onSuccess: (value) => client.setQueryData(key, value),
  });
  const remove = useMutation({
    mutationFn: () => post("/my-data/remove", { kind, name }),
    onSuccess: () => {
      client.removeQueries({ queryKey: ["my-data"] });
      workspace.navigate("/my-data");
    },
  });
  if (detail.isPending) return <p role="status">Opening the dataset…</p>;
  if (detail.error) return <p role="alert">{detail.error.message}</p>;
  const d = detail.data;
  return (
    <div className="stack ds-page">
      <div>
        <h2>{d.item.name}</h2>
        <p className="muted">
          {d.format} · {dates(d.item)} · {size(d.item.bytes)} ·{" "}
          {d.item.kind === "raw" ? "Original" : "Standard format"} ·{" "}
          {d.item.state}
          {d.terms && (
            <>
              {" · "}
              <a href={d.terms} target="_blank" rel="noreferrer">
                Terms
              </a>
            </>
          )}
        </p>
      </div>
      {d.item.state !== "ready" && (
        <p role="alert">
          {d.item.state === "missing"
            ? "A file of this dataset is not where it was. Put it back, then check again."
            : "A file of this dataset has changed. Add it again to make a new version, or check again."}
        </p>
      )}
      <div className="row">
        <button
          type="button"
          disabled={check.isPending}
          onClick={() => check.mutate()}
        >
          Check again
        </button>
        {removing ? (
          <>
            <span>
              Remove it from the list? Your files stay on your computer.
            </span>
            <button type="button" onClick={() => remove.mutate()}>
              Remove
            </button>
            <button type="button" onClick={() => confirm(false)}>
              Keep
            </button>
          </>
        ) : (
          <button type="button" onClick={() => confirm(true)}>
            Remove…
          </button>
        )}
      </div>
      {(check.error || remove.error) && (
        <p role="alert">{(check.error ?? remove.error)!.message}</p>
      )}
      <AddLine item={d.item} workspace={workspace} />
      <section className="panel pad" aria-label="First rows">
        <h2>First rows</h2>
        {!d.columns.length ? (
          <p className="muted">These files cannot be previewed here.</p>
        ) : (
          <div className="ds-table">
            <table>
              <thead>
                <tr>
                  {d.columns.map((c) => (
                    <th key={c.name} scope="col">
                      {c.name}
                      <small className="muted">{c.type}</small>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((value, j) => (
                      <td key={j}>
                        {d.columns[j].type.startsWith("timestamp")
                          ? utc(value || null, true)
                          : value}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel pad stack" aria-label="Versions">
        <h2>Versions</h2>
        {d.versions.map((v) => (
          <p key={v.version}>
            Version {v.version} · {v.files} files · {v.state} · added{" "}
            {v.created_at.slice(0, 10)}
            {v.adapter && ` · made by ${v.adapter}`}
            {v.made_from.length > 0 && ` from ${v.made_from.join(", ")}`}
          </p>
        ))}
      </section>
      <section className="panel pad stack" aria-label="Files">
        <h2>Files</h2>
        {d.files.map((f) => (
          <p key={f.path} className="ds-file">
            <code>{f.path}</code>
            <small className="muted">
              {size(f.bytes)}
              {f.rows && ` · ${f.rows} rows`}
            </small>
          </p>
        ))}
      </section>
    </div>
  );
}
