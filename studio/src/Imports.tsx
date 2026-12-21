import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FilePlus2, RefreshCw } from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./imports.css";
import { ErrorNotice } from "./OperationControls";

export type Sources = components["schemas"]["Sources"] & {
  folders: Record<string, string>;
};
type Review = components["schemas"]["Plan"];

function declaration(form: HTMLFormElement, family: string) {
  const values = new FormData(form);
  const fields: Record<string, unknown> = {
    family,
    files: values.getAll("files"),
  };
  const specs: Record<string, string> = {};
  for (const [key, value] of values) {
    if (typeof value !== "string" || !value.trim() || key === "files") continue;
    if (key.startsWith("spec.")) specs[key.slice(5)] = value.trim();
    else fields[key] = value.trim();
  }
  if (Object.keys(specs).length) fields.specifications = specs;
  return fields;
}

function Specification() {
  const [quantity, change] = useState("base");
  return (
    <>
      <label>
        Retrieval time (UTC)
        <input required name="spec.as_of" placeholder="2024-10-28T00:00:00Z" />
      </label>
      <label>
        Base asset
        <input required name="spec.base_asset" />
      </label>
      <label>
        Quote asset
        <input required name="spec.quote_asset" />
      </label>
      <label>
        Quantity in
        <select
          name="spec.quantity_type"
          value={quantity}
          onChange={(e) => change(e.target.value)}
        >
          <option value="base">Base units</option>
          <option value="quote">Quote units</option>
          <option value="contracts">Contracts</option>
        </select>
      </label>
      {quantity === "contracts" && (
        <>
          <label>
            Contract value
            <input required name="spec.contract_value" inputMode="decimal" />
          </label>
          <label>
            Contract denomination
            <input required name="spec.contract_value_asset" />
          </label>
        </>
      )}
    </>
  );
}

export function Directory({
  sources,
  folder,
  select,
}: {
  sources: Sources;
  folder: string;
  select: (key: string) => void;
}) {
  return (
    <label>
      Recording directory
      <select value={folder} onChange={(event) => select(event.target.value)}>
        {Object.entries(sources.folders).map(([key, name]) => (
          <option key={key} value={key}>
            {name} · {key.slice(0, 8)}
          </option>
        ))}
      </select>
    </label>
  );
}

export function SampleRecording() {
  const [open, toggle] = useState(false);
  const [folder, choose] = useState("inbox");
  const [recording, pick] = useState("");
  const [header, setHeader] = useState("");
  const [member, setMember] = useState("");
  const files = useQuery({
    queryKey: ["recordings", folder],
    queryFn: ({ signal }) =>
      api<Sources>("/imports/sources?folder=" + folder, signal),
    enabled: open,
    refetchOnWindowFocus: false,
  });
  const sample = useMutation({
    mutationFn: () =>
      post("/imports/sample", {
        file: recording,
        folder,
        member: member || null,
        header: header ? header === "present" : null,
      }),
  });
  return (
    <details onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>Inspect a recording sample</summary>
      {files.data && (
        <fieldset
          className="op-fields"
          disabled={sample.isPending}
          onChange={() => sample.reset()}
        >
          <Directory
            sources={files.data}
            folder={folder}
            select={(key) => {
              choose(key);
              pick("");
            }}
          />
          <label>
            Sample file
            <select value={recording} onChange={(e) => pick(e.target.value)}>
              <option value="">Select a file</option>
              {files.data.recordings.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Archive member
            <input value={member} onChange={(e) => setMember(e.target.value)} />
          </label>
          <label>
            Header
            <select value={header} onChange={(e) => setHeader(e.target.value)}>
              <option value="">Detect</option>
              <option value="present">Present</option>
              <option value="absent">Absent</option>
            </select>
          </label>
          <button
            type="button"
            disabled={!recording}
            onClick={() => sample.mutate()}
          >
            Read sample
          </button>
        </fieldset>
      )}
      <ErrorNotice error={files.error || sample.error} />
      {sample.isSuccess && <pre>{JSON.stringify(sample.data, null, 2)}</pre>}
    </details>
  );
}

export default function Imports({ navigate, context }: Workspace) {
  const url = new URLSearchParams(location.search);
  const family =
    (url.get("family") || url.get("operation")) === "registration"
      ? "registration"
      : "import";
  const registration = family === "registration";
  const [open, expand] = useState(false);
  const [folder, setFolder] = useState("inbox");
  const [specs, declare] = useState(false);
  const client = useQueryClient();
  const sources = useQuery({
    queryKey: ["recordings", folder],
    queryFn: ({ signal }) =>
      api<Sources>("/imports/sources?folder=" + folder, signal),
    enabled: open,
    refetchOnWindowFocus: false,
  });
  const preview = useMutation({
    mutationFn: (draft: Record<string, unknown>) =>
      post<Review>("/imports/review", draft),
  });
  const save = useMutation({
    mutationFn: () =>
      post<{ name: string }>("/imports/save", {
        ...preview.variables,
        digest: preview.data?.digest,
      }),
    async onSuccess({ name }) {
      await client.invalidateQueries({ queryKey: ["workflows"] });
      expand(false);
      navigate("/workflows?family=" + family + "&recipe=" + name);
    },
  });
  const result = preview.data;
  const error = sources.error ?? preview.error ?? save.error;
  const pending = preview.isPending || save.isPending;
  function reset() {
    preview.reset();
    save.reset();
  }

  return (
    <section className="panel pad local-import">
      <div className="between">
        <div>
          <h2>
            {registration ? "Register a recording" : "Preserve raw recordings"}
          </h2>
          <p className="muted">
            {registration
              ? "Verify the catalogue identity, historical specification and installed profile."
              : "Keep original bytes when their interpretation is still incomplete."}
          </p>
        </div>
        <button aria-expanded={open} onClick={() => expand(!open)}>
          <FilePlus2 aria-hidden />
          Bind local recordings
        </button>
      </div>
      <div hidden={!open}>
        <SampleRecording />
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            reset();
            preview.mutate(declaration(event.currentTarget, family));
          }}
          onChange={reset}
        >
          <div className="between">
            <p>
              Place files directly in <code>.recordings/</code> in your
              checkout. To authorize other directories, set{" "}
              <code>FINTHESIS_RECORDING_ROOTS</code> to a colon-separated list
              of absolute paths before launching Studio.
            </p>
            <button
              type="button"
              disabled={pending || sources.isFetching}
              onClick={() => {
                reset();
                void sources.refetch();
              }}
            >
              <RefreshCw aria-hidden />
              Refresh files
            </button>
          </div>
          {sources.data && (
            <Directory
              sources={sources.data}
              folder={folder}
              select={(key) => {
                setFolder(key);
                reset();
              }}
            />
          )}
          <input type="hidden" name="folder" value={folder} />
          {sources.data && !sources.data.recordings.length && (
            <p role="status">
              No supported regular files found. Linked files are excluded.
            </p>
          )}
          {sources.data && sources.data.recordings.length > 0 && (
            <div className="binding-columns">
              <fieldset className="stack" disabled={pending}>
                <div className="recording-list">
                  <h3>One instrument and event type · up to 32 files</h3>
                  {sources.data.recordings.map(({ key, name, size }) => (
                    <label key={key} className="row">
                      <input type="checkbox" name="files" value={key} />
                      {name}
                      <span className="muted">{size} bytes</span>
                    </label>
                  ))}
                </div>
                <div className="binding-fields">
                  <label>
                    Recipe and source key
                    <input
                      required
                      name="name"
                      maxLength={96}
                      pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]*"
                      placeholder="morning_session"
                    />
                  </label>
                  <label>
                    Origin
                    <select required name="kind" defaultValue="">
                      <option disabled value="">
                        Choose origin
                      </option>
                      <option value="recording">Recording</option>
                      <option value="purchased">Purchased</option>
                      <option value="other">Other</option>
                    </select>
                  </label>
                  <label>
                    Instrument
                    <input
                      required
                      name="instrument"
                      list="catalogue-identities"
                      placeholder="venue.type.market.symbol"
                    />
                  </label>
                  <datalist id="catalogue-identities">
                    {sources.data.instruments.map((i) => (
                      <option key={i} value={i} />
                    ))}
                  </datalist>
                  <label>
                    Events
                    <select required name="content" defaultValue="">
                      <option disabled value="">
                        Choose events
                      </option>
                      <option value="trades">Trades</option>
                      <option value="depth">Level 2 depth</option>
                    </select>
                  </label>
                  {registration && (
                    <>
                      <label>
                        Provider
                        <input required name="provider" />
                      </label>
                      <label>
                        Product
                        <input required name="product" />
                      </label>
                      <label>
                        Provenance
                        <input required name="provenance" maxLength={180} />
                      </label>
                    </>
                  )}
                  <label>
                    Start · inclusive {registration ? "" : "(optional)"}
                    <input
                      name="start"
                      required={registration}
                      placeholder="2024-10-28T00:00:00Z"
                    />
                  </label>
                  <label>
                    End · exclusive {registration ? "" : "(optional)"}
                    <input
                      name="end"
                      required={registration}
                      placeholder="2024-10-29T00:00:00Z"
                    />
                  </label>
                  {!registration && (
                    <>
                      <label className="row">
                        <input
                          type="checkbox"
                          checked={specs}
                          onChange={(e) => declare(e.target.checked)}
                        />
                        Supply specifications for an uncatalogued instrument
                      </label>
                      {specs && <Specification />}
                    </>
                  )}
                </div>
                <button type="submit">
                  {preview.isPending ? "Checking…" : "Check and review"}
                </button>
              </fieldset>
              <div className="stack">
                <h3>Managed TOML · {context.environment}</h3>
                {result ? (
                  <>
                    <pre>{result.text}</pre>
                    <p>
                      {result.total_bytes} source bytes · registry{" "}
                      <code>{result.registry}</code>
                    </p>
                    {result.profile_fingerprint && (
                      <>
                        <p>
                          Profile <code>{result.profile_fingerprint}</code>
                        </p>
                        <p>
                          Specification{" "}
                          <code>{result.specification_fingerprint}</code>
                        </p>
                        <p>
                          Only a bounded sample was checked. Normalization
                          validates the complete recording.
                        </p>
                      </>
                    )}
                    <p>
                      Saving creates a new recipe. Review Plan and Run
                      separately to copy data into managed storage.
                    </p>
                    <button
                      type="button"
                      className="primary"
                      disabled={pending}
                      onClick={() => save.mutate()}
                    >
                      Save reviewed recipe
                    </button>
                  </>
                ) : (
                  <p className="muted">
                    Check the selected files and declaration to review the exact
                    recipe before saving. The instrument uses the format{" "}
                    <code>exchange.instrument_type.market_category.symbol</code>
                    .
                  </p>
                )}
                <a
                  target="_blank"
                  rel="noreferrer"
                  href="https://flowdrivenml.github.io/finthesis/workflows/acquisition/external-data/"
                >
                  Bring external data ↗
                </a>
              </div>
            </div>
          )}
          {error && <p role="alert">{error.message}</p>}
        </form>
      </div>
    </section>
  );
}
