/** Step 1: the file, what it holds and where it came from. */
import { useState } from "react";
import { Upload } from "lucide-react";
import { formatSize, type Folders, type FileRef } from "./addData";

export type Origin = {
  who: "Databento" | "My own recording" | "Another provider" | "";
  provider: string;
  product: string;
};

export function Choice<T extends string>(props: {
  label: string;
  value: T | "";
  options: [T, string][];
  change: (value: T) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset className="add-choice">
      <legend>{props.label}</legend>
      {props.options.map(([value, label]) => (
        <button
          key={value}
          type="button"
          aria-pressed={props.value === value}
          disabled={props.disabled}
          onClick={() => props.change(value)}
        >
          {label}
        </button>
      ))}
    </fieldset>
  );
}

type Props = {
  fileName: string;
  found: string;
  busy: boolean;
  share: number | null;
  folders?: Folders;
  folder: string;
  setFolder: (folder: string) => void;
  choose: (file: File) => void;
  pick: (file: FileRef, name: string) => void;
};

export default function DropFile(props: Props) {
  const [over, setOver] = useState(false);
  const blocked = props.busy || props.share !== null;
  const names = Object.entries(props.folders?.folders ?? {});
  return (
    <>
      <div
        className="add-drop"
        data-over={over}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          const dropped = e.dataTransfer.files[0];
          if (dropped && !blocked) props.choose(dropped);
        }}
      >
        <Upload />
        <span>
          <strong>Drop a file here</strong> or{" "}
          <label className="add-link">
            choose from your computer
            <input
              type="file"
              className="sr-only"
              disabled={blocked}
              onChange={(e) => {
                const picked = e.target.files?.[0];
                if (picked) props.choose(picked);
                e.target.value = "";
              }}
            />
          </label>
        </span>
        {props.share !== null && (
          <progress aria-label="Upload" value={props.share} max={1} />
        )}
      </div>
      {!!props.folders?.files.length && (
        <div className="add-grid">
          {names.length > 1 && (
            <label>
              Allowed folder
              <select
                value={props.folder}
                onChange={(e) => props.setFolder(e.target.value)}
              >
                {names.map(([key, name]) => (
                  <option key={key} value={key}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Or pick a file in an allowed folder
            <select
              value=""
              disabled={blocked}
              onChange={(e) =>
                e.target.value &&
                props.pick(
                  { folder: props.folder, name: e.target.value },
                  e.target.value,
                )
              }
            >
              <option value="">Choose</option>
              {props.folders.files.map((entry) => (
                <option key={entry.name} value={entry.name}>
                  {entry.name} · {formatSize(Number(entry.size))}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {props.fileName && (
        <div className="add-card" aria-live="polite">
          <code>{props.fileName}</code>
          <span className="muted">{props.found || "Reading the file…"}</span>
        </div>
      )}
    </>
  );
}
