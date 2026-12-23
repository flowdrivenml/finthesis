import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Copy, Layers, Pencil, Pin, Plus, Trash2 } from "lucide-react";
import { post } from "../api";
import {
  chips,
  describeError,
  emptyFilters,
  precise,
  toParams,
  type Schema,
} from "./model";
import { useDiscovery } from "./context";

export type Collection = Schema["CollectionSummary"];

export function CollectionActions({
  item,
  removed,
}: {
  item: Collection;
  removed?: () => void;
}) {
  const { changed, go } = useDiscovery();
  const [name, setName] = useState<string>();
  const [confirm, setConfirm] = useState(false);
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      post(`/discover/collections/${item.id}${path}`, body),
    onSuccess: async (_, { path }) => {
      setName(undefined);
      await changed();
      if (path === "/delete") removed?.();
    },
  });
  if (name !== undefined)
    return (
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          action.mutate({ path: "", body: { name } });
        }}
      >
        <input
          autoFocus
          required
          maxLength={80}
          aria-label="Collection name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <button>Rename</button>
        <button type="button" onClick={() => setName(undefined)}>
          Cancel
        </button>
      </form>
    );
  return (
    <span className="row dc-collection-actions">
      <button
        type="button"
        className="icon"
        aria-pressed={item.pinned}
        aria-label={(item.pinned ? "Unpin " : "Pin ") + item.name}
        onClick={() =>
          action.mutate({ path: "", body: { pinned: !item.pinned } })
        }
      >
        <Pin />
      </button>
      {item.kind === "smart" && item.filters && (
        <button
          type="button"
          onClick={() =>
            go(
              "/discover" +
                toParams({ ...emptyFilters(), ...item.filters }) +
                (toParams({ ...emptyFilters(), ...item.filters }) ? "&" : "?") +
                "editing=" +
                item.id,
            )
          }
        >
          Edit filters
        </button>
      )}
      <button
        type="button"
        className="icon"
        aria-label={"Rename " + item.name}
        onClick={() => setName(item.name)}
      >
        <Pencil />
      </button>
      <button
        type="button"
        className="icon"
        aria-label={"Duplicate " + item.name}
        onClick={() =>
          action.mutate({
            path: "/duplicate",
            body: { name: (item.name + " copy").slice(0, 80) },
          })
        }
      >
        <Copy />
      </button>
      <button
        type="button"
        className="icon"
        aria-label={"Delete " + item.name}
        onClick={() =>
          confirm
            ? action.mutate({ path: "/delete", body: {} })
            : setConfirm(true)
        }
      >
        <Trash2 />
        {confirm && "Confirm delete"}
      </button>
      {action.error && <span role="alert">{describeError(action.error)}</span>}
    </span>
  );
}

export function Collections() {
  const { overview, categories, changed, go } = useDiscovery();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => post("/discover/collections", { name, kind: "static" }),
    onSuccess: async () => {
      setName("");
      await changed();
    },
  });
  return (
    <div className="stack">
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <input
          required
          maxLength={80}
          aria-label="New collection name"
          placeholder="Libraries to investigate"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <button className="primary" disabled={create.isPending}>
          <Plus />
          New collection
        </button>
        <span className="muted">
          Static collections hold what you add. Save a search on Explore to make
          a smart one that keeps itself current.
        </span>
      </form>
      {create.error && <p role="alert">{describeError(create.error)}</p>}
      {overview && !overview.collections.length && (
        <div className="dc-empty">
          <Layers />
          <h2>No collections yet</h2>
          <p>
            Group repositories you want to investigate, or save filters such as
            “active Rust microstructure libraries”.
          </p>
          <button type="button" onClick={() => go("/discover")}>
            Explore the catalogue
          </button>
        </div>
      )}
      <div className="dc-categories">
        {overview?.collections.map((item) => (
          <article className="dc-category-card dc-gold" key={item.id}>
            <button
              type="button"
              className="dc-category-name"
              onClick={() => go("/discover/collections/" + item.id)}
            >
              <strong>{item.name}</strong>
              <small>
                {item.kind === "smart" ? "Smart" : "Static"} ·{" "}
                {precise(item.count)} repositories
                {item.pinned ? " · pinned" : ""}
              </small>
            </button>
            {item.filters && (
              <div className="dc-chips dc-wrap">
                {chips({ ...emptyFilters(), ...item.filters }, categories).map(
                  (chip) => (
                    <span className="dc-chip" key={chip.key}>
                      {chip.label}
                    </span>
                  ),
                )}
              </div>
            )}
            {item.problem && <p role="alert">{item.problem}</p>}
            <CollectionActions item={item} />
          </article>
        ))}
      </div>
    </div>
  );
}
