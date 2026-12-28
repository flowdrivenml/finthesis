/** Add my own files: they are put on the list and stay where they are. */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "./api";
import FolderPicker from "./FolderPicker";
import type { components } from "./schema";

type Work = components["schemas"]["MyWork"];
type Own = components["schemas"]["MyOwn"];

const kinds: [Own["kind"], string][] = [
  ["trades", "Trades"],
  ["order-book", "Order book"],
  ["bars", "Bars"],
  ["quotes", "Best price"],
  ["funding", "Funding"],
  ["open-interest", "Open interest"],
  ["liquidations", "Liquidations"],
  ["other", "Something else"],
];

export default function AddOwn({
  added,
  cancel,
}: {
  added: (id: string) => void;
  cancel: () => void;
}) {
  const client = useQueryClient();
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<Own["kind"]>("trades");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [started, begin] = useState(false);
  const add = useMutation({
    mutationFn: () =>
      post<Work>("/my-data/own", {
        path,
        name,
        kind,
        first: first || null,
        last: last || null,
      }),
    onSuccess: () => begin(true),
  });
  const work = useQuery({
    queryKey: ["my-data-own"],
    queryFn: ({ signal }) => api<Work[]>("/my-data/work?id=own", signal),
    enabled: started,
    gcTime: 0,
    refetchInterval: 700,
  }).data?.[0];
  const done = work?.state === "done" ? work.message : "";
  useEffect(() => {
    if (!done) return;
    void client.invalidateQueries({ queryKey: ["my-data"] });
    added(done!);
  }, [done, client, added]);
  const running = started && (!work || work.state === "running");
  const failed = work?.state === "failed" ? work.message : "";

  return (
    <form
      className="md-form"
      onSubmit={(e) => {
        e.preventDefault();
        begin(false);
        client.removeQueries({ queryKey: ["my-data-own"] });
        add.mutate();
      }}
    >
      <h2>Add my own files</h2>
      <p className="muted">
        The files stay where they are. FinThesis remembers what is in them, so
        that it notices when one changes.
      </p>
      {path ? (
        <p>
          <code>{path}</code>{" "}
          <button type="button" onClick={() => setPath("")}>
            Choose another
          </button>
        </p>
      ) : (
        <FolderPicker label="Use this folder" files choose={setPath} />
      )}
      <label>
        Name
        <input
          required
          maxLength={80}
          value={name}
          placeholder="My recording"
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label>
        Kind
        <select
          aria-label="Kind"
          value={kind}
          onChange={(e) => setKind(e.target.value as Own["kind"])}
        >
          {kinds.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <div className="row">
        <label>
          First day, if you know it
          <input
            type="date"
            value={first}
            required={!!last}
            onChange={(e) => setFirst(e.target.value)}
          />
        </label>
        <label>
          Last day
          <input
            type="date"
            value={last}
            min={first}
            required={!!first}
            onChange={(e) => setLast(e.target.value)}
          />
        </label>
      </div>
      {(add.error || failed) && (
        <p role="alert">{add.error?.message ?? failed}</p>
      )}
      <div className="row">
        <button
          type="submit"
          className="primary"
          disabled={!path || !name.trim() || running || add.isPending}
        >
          {running ? "Reading the files…" : "Add"}
        </button>
        <button type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
