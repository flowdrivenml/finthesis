/** The datasets on this computer: from the new registry, then the old one. */
import { useState, type DragEvent } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { Handoff } from "./Handoff";
import { notebookTitle, projectTitle } from "./names";
import { notebookList } from "./notebooks";
import type { components } from "./schema";
import { day, size, utc } from "./time";
import "./DataSources.css";

type Schema = components["schemas"];
export type Item = Schema["MyItem"];
type Detail = Schema["MyDetail"];

const DRAG = "application/x-finthesis-dataset";

export function useMyData(filters: Record<string, string>) {
  return useInfiniteQuery({
    queryKey: ["my-data", filters],
    initialPageParam: "new:0",
    queryFn: ({ signal, pageParam }) =>
      api<Schema["MyPage"]>(
        "/my-data?" + new URLSearchParams({ ...filters, cursor: pageParam }),
        signal,
      ),
    getNextPageParam: (page) => page.cursor,
  });
}

const address = (item: Item) =>
  item.origin === "new"
    ? `/data-sources/mine/${item.kind}/${item.name}`
    : `/datasets/${item.stage}/${item.key}`;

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

/** Writing into an open notebook could be undone by its own next save. */
function useOpenNotebooks() {
  const sessions = useQuery({
    queryKey: ["sessions"],
    queryFn: ({ signal }) => api<Schema["Session"][]>("/sessions", signal),
  });
  return (project: string, file: string) =>
    !!sessions.data?.some(
      (s) => s.project_id === project && s.notebook === file,
    );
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
  const notebooks = notebookList(workspace.projects);
  const [chosen, choose] = useState("");
  const append = useAppend();
  const open = useOpenNotebooks();
  const target =
    notebooks.find((n) => n.project.id + "/" + n.file === chosen) ??
    notebooks[0];
  if (item.kind !== "canonical")
    return <p className="muted">Original files, as the source gave them.</p>;
  if (!target)
    return (
      <button type="button" onClick={() => workspace.navigate("/notebooks")}>
        Create a notebook first
      </button>
    );
  const busy = open(target.project.id, target.file);
  return (
    <div className="ds-add">
      <select
        aria-label={"Notebook for " + item.name}
        value={target.project.id + "/" + target.file}
        onChange={(e) => choose(e.target.value)}
      >
        {notebooks.map((n) => (
          <option
            key={n.project.id + n.file}
            value={n.project.id + "/" + n.file}
          >
            {projectTitle(n.project)} · {notebookTitle(n.name)}
          </option>
        ))}
      </select>
      <button
        type="button"
        disabled={busy || append.isPending}
        onClick={() =>
          append.mutate({
            kind: "canonical",
            name: item.name,
            project: target.project.id,
            notebook: target.file,
          })
        }
      >
        Add to notebook
      </button>
      {busy && <p className="muted">Close that notebook first.</p>}
      <Result state={append} />
    </div>
  );
}

function OldHandoff({ item, workspace }: { item: Item; workspace: Workspace }) {
  const detail = useQuery({
    queryKey: ["datasets", "detail", item.key],
    queryFn: ({ signal }) =>
      api<Schema["Detail"]>("/datasets/" + item.key, signal),
  });
  const stream = detail.data?.streams?.[0];
  if (detail.isPending) return <p role="status">Checking…</p>;
  if (!stream)
    return (
      <p className="muted">
        {detail.data?.reason ?? "Not ready for a notebook."}
      </p>
    );
  return (
    <Handoff
      workspace={workspace}
      label="Add to notebook"
      selection={{
        key: item.key!,
        stream: stream.key,
        time_field: "event_timestamp_ns",
        start: null,
        end: null,
      }}
      row={detail.data!.row}
      stream={stream}
      streams={detail.data!.streams!}
    />
  );
}

/** Who uses it, keeping it, and deleting downloaded files. */
function Use({ item }: { item: Item }) {
  const client = useQueryClient();
  const act = useMutation({
    mutationFn: (what: "keep" | "delete-files") =>
      post("/my-data/" + what, { kind: item.kind, name: item.name }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["my-data"] }),
  });
  const orphaned = !!item.gone?.length && !item.used_by?.length;
  function remove() {
    const users = item.used_by?.length
      ? `${item.used_by.join(", ")} uses it. `
      : "";
    if (
      confirm(
        `Delete the files of ${item.name} (${size(item.bytes)})? ${users}This cannot be undone.`,
      )
    )
      act.mutate("delete-files");
  }
  return (
    <div className="ds-use">
      {!!item.used_by?.length && <small>For {item.used_by.join(", ")}</small>}
      {orphaned && (
        <small>Project no longer exists: {item.gone!.join(", ")}</small>
      )}
      {item.keep === false && (
        <button type="button" onClick={() => act.mutate("keep")}>
          Keep
        </button>
      )}
      {item.downloaded && (
        <button type="button" onClick={remove}>
          {orphaned ? "Delete" : "Delete files"}
        </button>
      )}
      {act.error && <p role="alert">{act.error.message}</p>}
    </div>
  );
}

export function DatasetCard({
  item,
  workspace,
}: {
  item: Item;
  workspace: Workspace;
}) {
  const fresh = item.origin === "new";
  const [asked, ask] = useState(false);
  const gone = item.state === "missing" || item.state === "changed";
  return (
    <li
      className="ds-card"
      aria-label={item.name}
      draggable={fresh && item.kind === "canonical"}
      onDragStart={(e: DragEvent) =>
        e.dataTransfer.setData(
          DRAG,
          JSON.stringify({ kind: item.kind, name: item.name }),
        )
      }
    >
      <a
        href={address(item)}
        onClick={(e) => {
          e.preventDefault();
          workspace.navigate(address(item));
        }}
      >
        <code>{item.name}</code>
      </a>
      {!fresh && <small className="ds-old">Old format</small>}
      <small className="muted">
        {dates(item)} · {size(item.bytes)} · {fresh ? item.kind : item.stage} ·{" "}
        {item.state}
      </small>
      {fresh && <Use item={item} />}
      {gone && (
        <p role="alert">
          {item.state === "missing"
            ? "A file of this dataset is not where it was."
            : "A file of this dataset has changed."}
        </p>
      )}
      {fresh ? (
        <AddLine item={item} workspace={workspace} />
      ) : item.stage === "Raw" ? null : asked ? (
        // Reading an old dataset's streams is worth doing only when asked.
        <OldHandoff item={item} workspace={workspace} />
      ) : (
        <button type="button" onClick={() => ask(true)}>
          Add to notebook
        </button>
      )}
    </li>
  );
}

function DropTargets({ workspace }: { workspace: Workspace }) {
  const append = useAppend();
  const open = useOpenNotebooks();
  const notebooks = notebookList(workspace.projects).slice(0, 12);
  if (!notebooks.length) return null;
  return (
    <aside className="panel pad stack" aria-label="Notebooks">
      <h2>Notebooks</h2>
      <p className="muted">Drag a canonical dataset onto a name.</p>
      {notebooks.map((n) => (
        <div
          key={n.project.id + n.file}
          className="ds-drop"
          onDragOver={(e) => {
            if (e.dataTransfer.types.includes(DRAG)) e.preventDefault();
          }}
          onDrop={(e) => {
            e.preventDefault();
            const dropped = e.dataTransfer.getData(DRAG);
            if (!dropped || open(n.project.id, n.file)) return;
            append.mutate({
              ...(JSON.parse(dropped) as { kind: "canonical"; name: string }),
              project: n.project.id,
              notebook: n.file,
            });
          }}
        >
          {notebookTitle(n.name)}
          <small className="muted">
            {projectTitle(n.project)}
            {open(n.project.id, n.file) && " · open"}
          </small>
        </div>
      ))}
      <Result state={append} />
    </aside>
  );
}

function List({ workspace }: { workspace: Workspace }) {
  const [filters, set] = useState({
    search: "",
    source: "",
    type: "",
    state: "",
  });
  const data = useMyData(filters);
  const first = data.data?.pages[0];
  const items = data.data?.pages.flatMap((p) => p.items) ?? [];
  const select = (key: "source" | "type" | "state", options: string[]) => (
    <select
      aria-label={"Filter by " + key}
      value={filters[key]}
      onChange={(e) => set({ ...filters, [key]: e.target.value })}
    >
      <option value="">Any {key}</option>
      {options.map((o) => (
        <option key={o}>{o}</option>
      ))}
    </select>
  );
  return (
    <div className="stack ds-page">
      <h1>My data</h1>
      <div className="row">
        <input
          type="search"
          aria-label="Search my data"
          placeholder="Search by name"
          value={filters.search}
          onChange={(e) => set({ ...filters, search: e.target.value })}
        />
        {select("source", first?.sources ?? [])}
        {select("type", first?.types ?? [])}
        {select("state", ["ready", "complete", "missing", "changed"])}
      </div>
      <div className="ds-columns">
        <section className="panel" aria-label="Datasets">
          {data.isPending && <p role="status">Reading your datasets…</p>}
          {data.error && (
            <>
              <p role="alert">{data.error.message}</p>
              <button type="button" onClick={() => void data.refetch()}>
                Retry
              </button>
            </>
          )}
          {data.isSuccess && !items.length && (
            <p className="muted">
              {Object.values(filters).some(Boolean)
                ? "Nothing matches these filters."
                : "No datasets yet. Get data from a source, or run ft data add."}
            </p>
          )}
          <ul>
            {items.map((item) => (
              <DatasetCard
                key={item.origin + item.kind + item.name + item.key}
                item={item}
                workspace={workspace}
              />
            ))}
          </ul>
          {data.hasNextPage && (
            <button
              type="button"
              disabled={data.isFetchingNextPage}
              onClick={() => void data.fetchNextPage()}
            >
              Show more
            </button>
          )}
        </section>
        <DropTargets workspace={workspace} />
      </div>
    </div>
  );
}

function Opened({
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
      workspace.navigate("/data-sources/mine");
    },
  });
  if (detail.isPending) return <p role="status">Opening the dataset…</p>;
  if (detail.error) return <p role="alert">{detail.error.message}</p>;
  const d = detail.data;
  return (
    <div className="stack ds-page">
      <div>
        <h1>{d.item.name}</h1>
        <p className="muted">
          {d.format} · {dates(d.item)} · {size(d.item.bytes)} · {d.item.kind} ·{" "}
          {d.item.state}
          {d.terms && /^https?:/.test(d.terms) && (
            <>
              {" · "}
              <a href={d.terms} target="_blank" rel="noreferrer">
                Terms
              </a>
            </>
          )}
        </p>
        {d.terms && !/^https?:/.test(d.terms) && (
          <p className="muted">{d.terms}</p>
        )}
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

/** `/data-sources/mine`, and `/data-sources/mine/<kind>/<name>`. */
export default function MyData(workspace: Workspace) {
  const [, , , kind, ...name] = location.pathname.split("/");
  if ((kind === "raw" || kind === "canonical") && name.length)
    return <Opened kind={kind} name={name.join("/")} workspace={workspace} />;
  return <List workspace={workspace} />;
}
