import { SampleRecording } from "./Imports";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  CopyPlus,
  FilePlus2,
  RefreshCw,
  Save,
  ShieldCheck,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import { ErrorNotice, Status } from "./OperationControls";

type Profile = { name: string; draft: boolean; text: string; version: string };
type Catalog = { installed: string[]; drafts: string[]; supported: boolean };
type Field = {
  key: string;
  group: string;
  label: string;
  help: string;
  choices: string[];
  url: string;
  value: string;
  required: boolean;
};
type Form = { text: string; fields: Field[] };
type Validation = {
  version: string;
  validation: string;
  fingerprint: string;
  saved: boolean;
};
type Scope = Pick<Workspace, "context">;
const keyFor = (profile: Profile) => ["profile", profile.name, profile.draft];
const drafts = new Map<string, Profile>();

function ProfileEditor({
  source,
  choose,
  supported,
  context,
}: {
  source: Profile;
  supported: boolean;
  choose: (key: string) => void;
} & Scope) {
  const query = useQueryClient();
  const key = context.environment + ":" + context.registry + ":" + source.name;
  const [candidate, edit] = useState(
    (source.draft && drafts.get(key)) || source,
  );
  const [editing, setEditing] = useState(false);
  const [group, selectGroup] = useState("");
  const [review, showReview] = useState(false);
  const [cloneName, setClone] = useState(source.name);
  const dirty = candidate.text !== source.text;
  const stale = candidate.version !== source.version;
  const path = "/profiles/" + source.name;
  useEffect(() => {
    if (!dirty) return;
    const stop = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", stop);
    return () => window.removeEventListener("beforeunload", stop);
  }, [dirty]);
  function open(next: Profile) {
    query.setQueryData(keyFor(next), next);
    void query.invalidateQueries({ queryKey: ["profiles"] });
  }
  const form = useQuery({
    queryKey: ["profile-fields", source.name, candidate.text],
    queryFn: () =>
      post<Form>(path + "/form", { text: candidate.text, changes: {} }),
    enabled: !editing,
    gcTime: 0,
    retry: false,
  });
  const patch = useMutation({
    mutationFn: (changes: Record<string, string>) =>
      post<Form>(path + "/form", { text: candidate.text, changes }),
    onSuccess: (form) => {
      query.setQueryData(["profile-fields", source.name, form.text], form);
      change(form.text);
    },
  });
  const validate = useMutation({
    mutationFn: (save: boolean) =>
      post<Validation>(path + (save ? "/save" : "/validate"), {
        text: candidate.text,
        version: candidate.version,
        draft: source.draft,
      }),
    onSuccess: (result) => {
      if (result.saved) {
        const next = { ...candidate, version: result.version };
        drafts.delete(key);
        open(next);
        edit(next);
      }
    },
  });
  const install = useMutation({
    mutationFn: () =>
      post<{ publication: string }>(path + "/install", {
        registry: context.registry,
        version: source.version,
      }),
    onSuccess: () => {
      showReview(false);
      void query.invalidateQueries({ queryKey: ["profiles"] });
    },
  });
  const create = useMutation({
    mutationFn: () =>
      post<Profile>("/profiles/" + encodeURIComponent(cloneName) + "/draft", {
        original: source.name,
        version: source.version,
      }),
    onSuccess: (next) => {
      open(next);
      choose("draft:" + next.name);
    },
  });
  function change(text: string) {
    const next = { ...candidate, text };
    if (source.draft && text !== source.text) drafts.set(key, next);
    else drafts.delete(key);
    edit(next);
    validate.reset();
    install.reset();
    showReview(false);
  }
  const fields = form.data?.fields ?? [];
  const groups = [...new Set(fields.map((field) => field.group))];
  const selected = groups.includes(group) ? group : groups[0];
  const busy =
    patch.isPending ||
    validate.isPending ||
    create.isPending ||
    install.isPending;
  const readonly = !source.draft || busy || stale || !supported;
  const result = validate.data;
  return (
    <div className="stack">
      <div className="between">
        <div>
          <h3>{source.name}</h3>
          <span className="mono muted">
            {source.draft ? "Draft" : "Installed"} ·{" "}
            {source.version.slice(0, 16)} {dirty && "· Unsaved changes"}
          </span>
        </div>
        {!source.draft && (
          <div className="row">
            <input
              aria-label="Destination profile ID"
              value={cloneName}
              onChange={(event) => setClone(event.target.value)}
              disabled={busy}
            />
            <button
              disabled={busy || !supported || stale || !cloneName}
              onClick={() => create.mutate()}
            >
              <CopyPlus />
              {source.name === cloneName
                ? "Create editable draft"
                : "Clone profile"}
            </button>
          </div>
        )}
        {(dirty || stale) && (
          <button
            disabled={busy}
            onClick={() => {
              if (
                window.confirm(
                  "Discard your changes and reload the current profile?",
                )
              ) {
                drafts.delete(key);
                edit(source);
                setEditing(false);
                validate.reset();
                patch.reset();
                showReview(false);
              }
            }}
          >
            Discard and reload
          </button>
        )}
      </div>
      {stale && (
        <p className="op-warning">
          This file changed since you opened it. Copy any unsaved edits before
          reloading.
        </p>
      )}
      <ErrorNotice
        error={
          create.error ||
          form.error ||
          patch.error ||
          validate.error ||
          install.error
        }
      />
      <div className="op-editor panel">
        <section className="stack pad">
          <div className="between">
            <h3>Profile fields</h3>
            <a
              className="op-link"
              target="_blank"
              rel="noreferrer"
              href="https://flowdrivenml.github.io/finthesis/workflows/normalization/author-profile/"
            >
              Authoring guide ↗
            </a>
          </div>
          {editing ? (
            <p className="muted">
              Finish editing TOML to refresh the profile fields. Preserve the
              declared ID and use the exact source layout.
            </p>
          ) : (
            <>
              <select
                aria-label="Profile field group"
                value={selected ?? ""}
                onChange={(event) => selectGroup(event.target.value)}
              >
                {groups.map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
              <div className="op-profile-fields">
                {fields
                  .filter((field) => field.group === selected)
                  .map((field) => (
                    <div key={field.key + field.value}>
                      <label>
                        {field.label} {field.required ? " · required" : ""}
                        {field.choices.length ? (
                          <select
                            value={field.value}
                            disabled={readonly}
                            onChange={(event) =>
                              patch.mutate({ [field.key]: event.target.value })
                            }
                          >
                            <option value="">Unset</option>
                            {field.choices.map((option) => (
                              <option key={option}>{option}</option>
                            ))}
                          </select>
                        ) : (
                          <textarea
                            className="mono"
                            defaultValue={field.value}
                            rows={field.value.includes("\n") ? 6 : 2}
                            readOnly={readonly}
                            onBlur={(event) => {
                              if (
                                !readonly &&
                                event.target.value !== field.value
                              )
                                patch.mutate({
                                  [field.key]: event.target.value,
                                });
                            }}
                          />
                        )}
                      </label>
                      <details>
                        <summary>{field.key.replaceAll("--", ".")}</summary>
                        <p>{field.help}</p>
                        <a
                          className="op-link"
                          target="_blank"
                          rel="noreferrer"
                          href={field.url}
                        >
                          Field reference ↗
                        </a>
                      </details>
                    </div>
                  ))}
              </div>
              <p className="muted">
                Use TOML values including quotes around strings. Move focus out
                of a field to update the preview.
              </p>
            </>
          )}
        </section>
        <section className="op-source stack pad">
          <div className="between">
            <h3>Profile TOML</h3>
            {source.draft && (
              <button
                disabled={readonly}
                onClick={() => {
                  patch.reset();
                  setEditing(!editing);
                }}
              >
                {editing ? "Refresh fields" : "Edit TOML"}
              </button>
            )}
          </div>
          <textarea
            className="mono"
            aria-label="Profile TOML"
            spellCheck={false}
            readOnly={!editing || readonly}
            wrap="off"
            value={candidate.text}
            onChange={(event) => change(event.target.value)}
          />
        </section>
      </div>
      <div className="row">
        <button
          disabled={busy || !supported || stale || editing || patch.isError}
          onClick={() => validate.mutate(false)}
        >
          <ShieldCheck />
          Validate in Rust
        </button>
        {source.draft && (
          <button
            className="primary"
            disabled={readonly || editing || patch.isError || !dirty || !result}
            onClick={() => validate.mutate(true)}
          >
            <Save />
            Save validated draft
          </button>
        )}
        {validate.isPending && (
          <span role="status">Compiling against the profile catalogue…</span>
        )}
      </div>
      {result && !stale && (
        <section className="stack">
          <div>
            <Status state="verified" /> · {result.validation}
            <p className="mono muted">Fingerprint · {result.fingerprint}</p>
          </div>
          {source.draft &&
            !dirty &&
            source.version === result.version &&
            !install.data &&
            (review ? (
              <div className="op-review stack">
                <h3>Install {source.name}</h3>
                <p>
                  Workspace profiles are shared across registries. Forge checks
                  the exchange in {context.environment} ({context.registry}),
                  reuses an identical interpretation and rejects conflicting
                  definitions. Check source compatibility separately.
                </p>
                <code>Draft SHA-256 · {source.version}</code>
                <div className="row">
                  <button
                    className="primary"
                    disabled={busy}
                    onClick={() => install.mutate()}
                  >
                    <Check />
                    Confirm installation
                  </button>
                  <button disabled={busy} onClick={() => showReview(false)}>
                    Back
                  </button>
                </div>
              </div>
            ) : (
              <div>
                <button
                  disabled={busy || !context.registry}
                  onClick={() => showReview(true)}
                >
                  Review installation
                </button>
              </div>
            ))}
          {install.data && (
            <p role="status">Profile {install.data.publication}.</p>
          )}
        </section>
      )}
    </div>
  );
}

export default function Profiles({ context }: Scope) {
  const query = useQueryClient();
  const [visible, toggle] = useState(false);
  const [name, setName] = useState("");
  const [search, filter] = useState("");
  const inventory = useQuery({
    queryKey: ["profiles"],
    queryFn: ({ signal }) => api<Catalog>("/profiles", signal),
    enabled: visible,
  });
  const [choice, setChoice] = useState("");
  const installed = inventory.data?.installed ?? [];
  const drafts = inventory.data?.drafts ?? [];
  const values = [
    ...drafts.map((id) => "draft:" + id),
    ...installed.map((id) => "installed:" + id),
  ].filter((id) => id.includes(search.toLowerCase()));
  const selected = choice && values.includes(choice) ? choice : values[0];
  const [kind, profile] = (selected ?? "").split(":");
  const file = useQuery({
    queryKey: ["profile", profile, kind === "draft"],
    queryFn: ({ signal }) =>
      api<Profile>(
        "/profiles/" + profile + "?draft=" + (kind === "draft"),
        signal,
      ),
    enabled: visible && !!profile,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () =>
      post<Profile>("/profiles/" + encodeURIComponent(name) + "/draft"),
    onSuccess: async (entry) => {
      query.setQueryData(keyFor(entry), entry);
      await query.invalidateQueries({ queryKey: ["profiles"] });
      filter("");
      setName("");
      setChoice("draft:" + entry.name);
    },
  });
  return (
    <section className="panel stack pad">
      <div className="between">
        <div>
          <h2>Normalization profiles</h2>
          <p className="muted">
            Inspect source mappings and validate trade and depth
            interpretations.
          </p>
        </div>
        <button aria-expanded={visible} onClick={() => toggle(!visible)}>
          {visible ? "Close profiles" : "Browse profiles"}
        </button>
      </div>
      {visible && (
        <>
          <SampleRecording />
          <ErrorNotice error={inventory.error || file.error || create.error} />
          {inventory.data && !inventory.data.supported && (
            <p className="op-warning">
              Managed profile changes require Linux or macOS.
            </p>
          )}
          <div className="row">
            <input
              aria-label="Search profiles"
              type="search"
              placeholder="Exchange, market, type"
              value={search}
              onChange={(event) => filter(event.target.value)}
            />
            <select
              aria-label="Profile or draft"
              value={selected ?? ""}
              onChange={(event) => setChoice(event.target.value)}
            >
              {values.length ? (
                values.map((value) => (
                  <option key={value} value={value}>
                    {value.replace(":", " · ")}
                  </option>
                ))
              ) : (
                <option value="">No matching profiles</option>
              )}
            </select>
            <button
              onClick={() => {
                inventory.refetch();
                if (profile) file.refetch();
              }}
            >
              <RefreshCw />
              Refresh
            </button>
          </div>
          <details>
            <summary>Start from a template</summary>
            <div className="row">
              <input
                aria-label="New profile ID"
                placeholder="venue.spot.spot.trades"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
              <button
                disabled={
                  create.isPending || !inventory.data?.supported || !name
                }
                onClick={() => create.mutate()}
              >
                <FilePlus2 />
                New draft
              </button>
            </div>
          </details>
          {file.data && (
            <ProfileEditor
              key={selected}
              choose={(next) => {
                filter("");
                setChoice(next);
              }}
              context={context}
              source={file.data}
              supported={!!inventory.data?.supported}
            />
          )}
        </>
      )}
    </section>
  );
}
