/** Choose a folder, or one file in it, on the computer Studio runs on. */
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";

type Folder = components["schemas"]["MyFolder"];
const last = (path: string) => path.split("/").filter(Boolean).at(-1) ?? path;

export default function FolderPicker({
  label,
  files = false,
  choose,
  cancel,
}: {
  label: string;
  /** Whether one file can be chosen too. */
  files?: boolean;
  choose: (path: string) => void;
  cancel?: () => void;
}) {
  const [path, open] = useState("");
  const folder = useQuery({
    queryKey: ["folder", path],
    queryFn: ({ signal }) =>
      api<Folder>(
        "/my-data/folder?" + new URLSearchParams({ path }).toString(),
        signal,
      ),
    placeholderData: keepPreviousData,
  });
  const f = folder.data;
  return (
    <div className="md-folder" role="group" aria-label="Choose a folder">
      {folder.error && <p role="alert">{folder.error.message}</p>}
      {f && (
        <>
          <div className="row">
            {f.places.map((place) => (
              <button key={place} type="button" onClick={() => open(place)}>
                {last(place)}
              </button>
            ))}
          </div>
          <code>{f.path}</code>
          <ul>
            {f.parent && (
              <li>
                <button type="button" onClick={() => open(f.parent!)}>
                  One folder up
                </button>
              </li>
            )}
            {f.folders.map((name) => (
              <li key={name}>
                <button
                  type="button"
                  onClick={() => open(f.path.replace(/\/$/, "") + "/" + name)}
                >
                  {name}/
                </button>
              </li>
            ))}
            {files
              ? f.files.map((name) => (
                  <li key={name}>
                    <button
                      type="button"
                      onClick={() =>
                        choose(f.path.replace(/\/$/, "") + "/" + name)
                      }
                    >
                      {name}
                    </button>
                  </li>
                ))
              : f.files.length > 0 && (
                  <li className="muted">
                    {f.files.length} {f.files.length === 1 ? "file" : "files"}
                  </li>
                )}
          </ul>
          <div className="row">
            <button
              type="button"
              className="primary"
              // Until the next folder is open, this is still the one before.
              disabled={folder.isPlaceholderData}
              onClick={() => choose(f.path)}
            >
              {label}
            </button>
            {cancel && (
              <button type="button" onClick={cancel}>
                Cancel
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
