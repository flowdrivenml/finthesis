import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, post } from "./api";
import { Directory, type Sources } from "./Imports";
import { ErrorNotice } from "./OperationControls";
import { Picker } from "./WorkflowPicker";
import type { Form } from "./WorkflowComposer";
import type { Saved } from "./WorkflowLibrary";

type Change = {
  keys: string[];
  folder?: string;
  append?: boolean;
  replace_interval?: boolean;
  group?: number;
};
type Source = { text: string; version: string };
type Preview = Source & { digest: string };

function Recordings({
  groups,
  review,
}: {
  groups: string[];
  review: (change: Change) => void;
}) {
  const [folder, choose] = useState("inbox");
  const [keys, select] = useState<string[]>([]);
  const [group, target] = useState(0);
  const files = useQuery({
    queryKey: ["recordings", folder],
    queryFn: ({ signal }) =>
      api<Sources>("/imports/sources?folder=" + folder, signal),
    refetchOnWindowFocus: false,
  });
  const usable =
    keys.length > 0 &&
    keys.every((key) =>
      files.data?.recordings.some((item) => item.key === key),
    );
  return (
    <div className="stack">
      <div className="row">
        {groups.length > 0 && (
          <label>
            Input group
            <select
              value={group}
              onChange={(e) => target(Number(e.target.value))}
            >
              {groups.map((item, index) => (
                <option key={index} value={index}>
                  {index + 1} · {item}
                </option>
              ))}
            </select>
          </label>
        )}
        {files.data && (
          <Directory
            sources={files.data}
            folder={folder}
            select={(value) => {
              choose(value);
              select([]);
            }}
          />
        )}
        <button
          disabled={files.isFetching}
          onClick={() => {
            select([]);
            void files.refetch();
          }}
        >
          Refresh recording list
        </button>
      </div>
      <ErrorNotice error={files.error} />
      {files.data && (
        <div className="wf-items">
          {!files.data.recordings.length && (
            <p>No supported regular files found in this directory.</p>
          )}
          {files.data.recordings.map(({ key, name, size }) => (
            <label key={key}>
              <input
                type="checkbox"
                checked={keys.includes(key)}
                disabled={keys.length >= 32 && !keys.includes(key)}
                onChange={(event) =>
                  select(
                    event.target.checked
                      ? [...keys, key]
                      : keys.filter((item) => item !== key),
                  )
                }
              />
              {name} <span className="muted">{size} bytes</span>
            </label>
          ))}
        </div>
      )}
      <p className="muted">
        Select up to 32 files. Appending keeps existing files and patterns in
        the same directory. Replacing clears this group’s previous selection.
      </p>
      <div className="row">
        <button
          disabled={!usable}
          onClick={() => review({ keys, folder, group, append: true })}
        >
          Preview additions
        </button>
        <button
          disabled={!usable}
          onClick={() => review({ keys, folder, group })}
        >
          Preview replacement
        </button>
      </div>
    </div>
  );
}

export function Bindings({
  scope,
  form,
  saved,
  busy,
  pending,
  updated,
}: {
  scope: string;
  form: Form;
  saved: Saved;
  busy: boolean;
  pending: (value: boolean) => void;
  updated: (source: Source) => void;
}) {
  const [open, toggle] = useState(false);
  const [replace, setReplace] = useState(false);
  const submit = useMutation({
    mutationFn: (change: Change & { digest?: string }) =>
      post<Preview>("/composer/rebind", { ...saved, ...change }),
    onSuccess: ({ text, version }, request) => {
      if (request.digest) updated({ text, version });
    },
    onSettled: () => pending(false),
  });
  const review = (change: Change & { digest?: string }) => {
    pending(true);
    submit.mutate(change);
  };
  const publication = saved.family === "convert" && form.sourcePublication;
  if (!publication && !["registration", "import"].includes(saved.family))
    return null;
  return (
    <details
      className="panel pad wf-tools"
      onToggle={(event) => toggle(event.currentTarget.open)}
    >
      <summary>
        {publication
          ? "Replace source publication " + publication
          : "Edit recording selection"}
      </summary>
      {open && (
        <fieldset className="stack" disabled={busy}>
          {submit.data ? (
            <>
              <h3>Proposed source · {saved.name}.toml</h3>
              <pre>{submit.data.text}</pre>
              <p>
                Saving replaces the recipe. It does not process data or rewrite
                retained runs.
              </p>
              <div className="row">
                <button
                  disabled={saved.version === submit.data.version}
                  onClick={() =>
                    review({ ...submit.variables, digest: submit.data.digest })
                  }
                >
                  Save reviewed selection
                </button>
                <button onClick={() => submit.reset()}>
                  Back to selection
                </button>
              </div>
            </>
          ) : publication ? (
            <>
              <p className="muted">
                Use the complete committed interval and fingerprints of another
                merged publication. Check reference trades before preparing the
                conversion.
              </p>
              <label className="row">
                <input
                  type="checkbox"
                  checked={replace}
                  onChange={(event) => setReplace(event.target.checked)}
                />
                Replace the saved interval if the committed bounds differ
              </label>
              <Picker
                single
                view="Merged"
                scope={scope + "/replacement"}
                onApply={([, key]) =>
                  review({ keys: [key], replace_interval: replace })
                }
              />
            </>
          ) : (
            <Recordings groups={form.registeredGroups} review={review} />
          )}
          <ErrorNotice error={submit.error} />
        </fieldset>
      )}
    </details>
  );
}
