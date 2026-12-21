import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { BookOpen, FilePlus2, Trash2 } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { Confirm, Facts, useReview } from "./InventoryReview";

type Navigate = Workspace["navigate"];
type Library = { names: string[]; presets: string[]; template: string };
type Source = { text: string; version: string };
type Row = Record<string, string>;

function Editor({
  source,
  selected,
  presets,
  navigate,
  saved,
}: {
  source: Source;
  selected: string;
  presets: string[];
  navigate: Navigate;
  saved: (name: string) => void;
}) {
  const [name, rename] = useState(selected);
  const [text, edit] = useState(source.text);
  const body = { name, text, version: source.version };
  const validate = useMutation({
    mutationFn: () => post<Row>("/inventory/policy/validate", body),
  });
  const { step, close, review, busy, error } = useReview();
  if (step)
    return (
      <Confirm
        step={step}
        back={close}
        done={(result) => (result.operation ? navigate("/runs") : saved(name))}
      />
    );
  return (
    <section className="panel pad stack">
      <div className="between">
        <h2>{selected ? "Policy · " + selected : "New ranking policy"}</h2>
        {!selected && (
          <label>
            Policy name
            <input
              required
              value={name}
              onChange={(e) => rename(e.target.value)}
              maxLength={160}
              placeholder="research_universe"
            />
          </label>
        )}
      </div>
      <p className="muted">
        Build a snapshot from stored observations. Updating a preset requests
        fresh observations from every market.
      </p>
      <textarea
        className="mono"
        aria-label="Policy TOML"
        value={text}
        rows={13}
        spellCheck={false}
        onChange={(e) => {
          edit(e.target.value);
          validate.reset();
        }}
      />
      <div className="row">
        <button
          disabled={busy || !name || validate.isPending}
          onClick={() => validate.mutate()}
        >
          Validate policy
        </button>
        <button
          disabled={busy || !name || (!!selected && text === source.text)}
          onClick={() => review(body, "Save policy")}
        >
          Review policy
        </button>
        {selected && (
          <button
            className="primary"
            disabled={busy || text !== source.text}
            onClick={() =>
              review(
                { action: "build", name, version: source.version },
                "Publish snapshot",
              )
            }
          >
            Build snapshot
          </button>
        )}
        {presets.includes(selected) && (
          <button
            disabled={busy || text !== source.text}
            onClick={() =>
              review(
                { action: "update", name, version: source.version },
                "Update ranking",
              )
            }
          >
            Refresh and publish {name}
          </button>
        )}
      </div>
      {(error || validate.error) && (
        <p role="alert">{(error ?? validate.error)?.message}</p>
      )}
      {validate.data && (
        <>
          <h3 role="status">Policy validated</h3>
          <Facts data={validate.data} />
        </>
      )}
    </section>
  );
}

function SelectedPolicy({
  name,
  library,
  navigate,
  saved,
}: {
  name: string;
  library: Library;
  navigate: Navigate;
  saved: (name: string) => void;
}) {
  const source = useQuery({
    queryKey: ["policies", name],
    enabled: !!name,
    queryFn: ({ signal }) =>
      api<Source>(
        "/inventory/policy/source?name=" + encodeURIComponent(name),
        signal,
      ),
    refetchOnWindowFocus: false,
  });
  const content = name ? source.data : { version: "", text: library.template };
  if (source.error) return <p role="alert">{source.error.message}</p>;
  return content ? (
    <Editor
      source={content}
      key={content.version}
      selected={name}
      presets={library.presets}
      navigate={navigate}
      saved={saved}
    />
  ) : (
    <p>Loading policy…</p>
  );
}

export function Policies({ navigate }: { navigate: Navigate }) {
  const [choice, choose] = useState<string>();
  const [message, set] = useState("");
  const { step, close, review, busy, error } = useReview();
  const library = useQuery({
    queryKey: ["policies"],
    queryFn: ({ signal }) => api<Library>("/inventory/policies", signal),
  });
  if (library.error) return <p role="alert">{library.error.message}</p>;
  if (!library.data) return <p>Loading policies…</p>;
  const { names, presets } = library.data;
  const name =
    choice ?? (names.includes("turnover") ? "turnover" : (names[0] ?? ""));
  if (step)
    return <Confirm step={step} back={close} done={() => navigate("/runs")} />;
  return (
    <>
      <div className="row">
        <BookOpen />
        <select
          aria-label="Policy"
          value={name}
          onChange={(e) => {
            choose(e.target.value);
            set("");
          }}
        >
          <option value="">New policy</option>
          {names.map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
        <button
          onClick={() => {
            choose("");
            set("");
          }}
        >
          <FilePlus2 /> New policy
        </button>
        {presets.every((p) => names.includes(p)) && (
          <button
            disabled={busy}
            onClick={() => review({ action: "update" }, "Update rankings")}
          >
            Update both presets
          </button>
        )}
      </div>
      {error && <p role="alert">{error.message}</p>}
      {message && <p role="status">{message}</p>}
      <SelectedPolicy
        key={name}
        name={name}
        library={library.data}
        navigate={navigate}
        saved={(n) => {
          choose(n);
          set("Saved policy · " + n);
        }}
      />
    </>
  );
}

export function Maintenance({
  snapshot,
  navigate,
}: {
  snapshot: string;
  navigate: Navigate;
}) {
  const [selector, select] = useState(snapshot);
  const [all, toggle] = useState(false);
  const { step, close, review, busy, error } = useReview();
  const header = useQuery({
    queryKey: ["inventory", "snapshot", snapshot],
    enabled: !!snapshot,
    queryFn: ({ signal }) =>
      api<Row>("/inventory/snapshot?snapshot=" + snapshot, signal),
  });
  if (step)
    return <Confirm step={step} back={close} done={() => navigate("/runs")} />;
  return (
    <>
      {header.error && <p role="alert">{header.error.message}</p>}
      {header.data && (
        <details className="panel pad">
          <summary>
            Publication details · {header.data.policy_name} · {snapshot}
          </summary>
          <Facts data={header.data} />
        </details>
      )}
      <details className="panel pad">
        <summary>Snapshot maintenance</summary>
        <div className="stack">
          <p className="muted">
            Inspect dependencies before removing a publication. Referenced
            snapshots remain protected.
          </p>
          <div className="row">
            <label>
              Policy or snapshot ID
              <input
                value={selector}
                disabled={all}
                onChange={(e) => select(e.target.value)}
              />
            </label>
            <label className="inventory-check">
              <input
                type="checkbox"
                checked={all}
                onChange={(e) => toggle(e.target.checked)}
              />
              All snapshots
            </label>
            <button
              disabled={busy || (!all && !selector)}
              onClick={() =>
                review(
                  {
                    action: "delete",
                    all_snapshots: all,
                    selector: all ? undefined : selector.trim(),
                  },
                  "Delete eligible snapshots",
                )
              }
            >
              <Trash2 />
              Preview deletion
            </button>
          </div>
          {error && <p role="alert">{error.message}</p>}
        </div>
      </details>
    </>
  );
}
