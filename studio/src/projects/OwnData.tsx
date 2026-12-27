/** The data files a notebook reads, and which of your datasets could stand in. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { components } from "../schema";

type Schema = components["schemas"];

export function OwnData({
  project,
  path,
  folder,
  open,
}: {
  project: string;
  path: string;
  /** Set when the folder is used where it is, so the copy lands in it. */
  folder: string;
  open: (path: string) => void;
}) {
  const client = useQueryClient();
  const base = "/projects/" + project + "/import/data";
  const data = useQuery({
    queryKey: ["import", project, "data", path],
    queryFn: ({ signal }) =>
      api<Schema["ImportData"]>(
        base + "?path=" + encodeURIComponent(path),
        signal,
      ),
  });
  const add = useMutation({
    mutationFn: (name: string) => post<string>(base, { path, name }),
    onSuccess: async (copy) => {
      await client.invalidateQueries({ queryKey: ["import", project] });
      open(copy);
    },
  });
  if (data.error) return <p role="alert">{data.error.message}</p>;
  if (!data.data) return null;
  const { reads, suggestions } = data.data;
  if (!reads.files.length && !reads.downloads.length) return null;
  return (
    <section className="panel pad stack" aria-label="Data this notebook reads">
      <h3>Data this notebook reads</h3>
      {!!reads.downloads.length && (
        <p className="muted">
          It also downloads data itself, using {reads.downloads.join(", ")}.
        </p>
      )}
      <ul className="import-reads">
        {reads.files.map((file) => (
          <li key={file.path}>
            <span className="mono import-wrap">{file.path}</span>{" "}
            <span className="muted">
              {file.found ? "is in the project" : "is missing"}
            </span>
            {!file.found && !suggestions[file.path]?.length && (
              <p className="muted">Nothing in My data matches it.</p>
            )}
            {suggestions[file.path]?.map((item) => (
              <div key={item.name} className="import-suggestion">
                <strong className="import-wrap">{item.name}</strong>
                <span className="muted">
                  {item.type}
                  {item.start && ` · ${item.start} to ${item.end}`}
                </span>
                <span>{item.why.join(" ")}</span>
                {!!item.differs.length && (
                  <span className="muted">
                    Different: {item.differs.join(" ")}
                  </span>
                )}
                <button
                  disabled={add.isPending}
                  onClick={() => add.mutate(item.name)}
                >
                  Add to a copy of the notebook
                </button>
              </div>
            ))}
          </li>
        ))}
      </ul>
      {add.error && <p role="alert">{add.error.message}</p>}
      {!!reads.files.some((f) => !f.found) && (
        <p className="muted">
          The original is not changed. The copy gets one more cell that loads
          your dataset; you point the code at it. Results will not be the same
          unless the data is.
          {folder && ` The copy is written into ${folder}.`}
        </p>
      )}
    </section>
  );
}
