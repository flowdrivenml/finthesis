import { Fragment, useState } from "react";
import { usePersistentState } from "./persistence";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  CheckCircle,
  DatabaseBackup,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import "./System.css";
import {
  DatabaseAdmin,
  EngineAdmin,
  StorageMaintenance,
  PhysicalInspector,
} from "./Administration";
import { MonitorSettings } from "./NativeMonitor";
import { RankingSettings } from "./InventoryPolicies";
import { ResearchDiagnostics } from "./ResearchDiagnostics";
import { SwitchEnvironment } from "./SwitchEnvironment";
import {
  SECTION_DOCS,
  choiceLabel,
  constraintNumber,
  controlKind,
  formatSettingValue,
  settingGroup,
  settingLabel,
  settingValue,
  sortSettings,
  DESCRIPTIONS,
  RELATED,
} from "./settingsPresentation";
import { ErrorNotice } from "./OperationControls";

type Setting = components["schemas"]["Setting"];
type ArchivePage = components["schemas"]["ArchivePage"];
type Review = components["schemas"]["StorageReview"];
function size(value?: string) {
  if (!value) return "Unknown";
  const bytes = BigInt(value);
  for (const [suffix, unit] of [
    ["TiB", 2n ** 40n],
    ["GiB", 2n ** 30n],
    ["MiB", 2n ** 20n],
    ["KiB", 1024n],
  ] as const) {
    if (bytes >= unit)
      return bytes / unit + "." + (((bytes * 10n) / unit) % 10n) + " " + suffix;
  }
  return value + " B";
}

function Configuration({ context, navigate }: Workspace) {
  const client = useQueryClient();
  const [section, change] = usePersistentState("system:section", "application");
  const [filter, search] = usePersistentState("system:filter", "");
  const params = new URLSearchParams(location.search);
  const urlSection = params.get("section");
  const policyParam = params.get("policy") ?? undefined;
  const activeSection =
    urlSection &&
    [
      "application",
      "normalize",
      "merge",
      "convert",
      "pipeline",
      "rankings",
    ].includes(urlSection)
      ? urlSection
      : section;
  const [editing, edit] = useState<Setting>();
  const [draft, setDraft] = useState("");
  const [unit, setUnit] = useState("GiB");
  const [editError, setEditError] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const [acknowledged, acknowledge] = useState(false);
  const [queued, queue] = useState<
    { field: string; value: string | null; version: string }[]
  >([]);
  const query = useQuery({
    queryKey: ["settings", context.registry, activeSection],
    enabled: activeSection !== "rankings",
    queryFn: ({ signal }) =>
      api<Setting[]>("/configuration?section=" + activeSection, signal),
  });
  const sorted = sortSettings(query.data ?? []);
  const rows = sorted.filter((s) =>
    [
      s.field,
      settingLabel(s.field),
      s.source,
      s.value,
      s.purpose,
      settingGroup(s.field),
    ].some((v) => v.toLowerCase().includes(filter.toLowerCase())),
  );
  const proposal = useMutation({
    mutationFn: ({
      field,
      version,
      value,
    }: {
      field: string;
      version: string;
      value: string | null;
    }) =>
      post<components["schemas"]["SettingReview"]>("/configuration/preview", {
        section: activeSection,
        field,
        version,
        value,
        additional: queued
          .filter((item) => item.field !== field)
          .map(({ field, value }) => ({ field, value })),
      }),
  });
  const stage = useMutation({
    mutationFn: ({
      field,
      version,
      value,
    }: {
      field: string;
      version: string;
      value: string | null;
    }) =>
      post<components["schemas"]["SettingReview"]>("/configuration/preview", {
        section: activeSection,
        field,
        version,
        value,
        additional: queued
          .filter((item) => item.field !== field)
          .map(({ field, value }) => ({ field, value })),
      }),
    onSuccess: (_data, vars) => {
      queue([
        ...queued.filter((item) => item.field !== vars.field),
        { field: vars.field, value: vars.value, version: vars.version },
      ]);
      edit(undefined);
    },
  });
  const save = useMutation({
    mutationFn: (id: string) =>
      post<{ message: string }>("/configuration/confirm", {
        id,
        acknowledge: acknowledged,
      }),
    onSuccess: () => queue([]),
    onSettled: async () => {
      await client.invalidateQueries({ queryKey: ["settings"] });
      proposal.reset();
      edit(undefined);
    },
  });
  const locked = proposal.isPending || save.isPending || stage.isPending;
  const review = proposal.data;
  function startEdit(setting: Setting) {
    edit(setting);
    setEditError("");
    const kind = controlKind(setting);
    if (kind === "bytes") {
      const bytes = Number(setting.value);
      const units: [string, number][] = [
        ["TiB", 2 ** 40],
        ["GiB", 2 ** 30],
        ["MiB", 2 ** 20],
        ["KiB", 1024],
      ];
      const pick = units.find(
        ([, factor]) => Number.isFinite(bytes) && bytes % factor === 0,
      );
      setUnit(pick?.[0] ?? "KiB");
      setDraft(pick ? String(bytes / pick[1]) : setting.value);
    } else if (kind === "duration") {
      setUnit(setting.kind === "milliseconds" ? "ms" : "seconds");
      setDraft(setting.value);
    } else {
      setDraft(
        setting.value !== "Unset" &&
          (!setting.choices.length || setting.choices.includes(setting.value))
          ? setting.value
          : "",
      );
    }
  }
  function rawValue(setting: Setting): string | null {
    const kind = controlKind(setting);
    if (kind === "bytes") {
      const factors: Record<string, number> = {
        KiB: 1024,
        MiB: 2 ** 20,
        GiB: 2 ** 30,
        TiB: 2 ** 40,
      };
      const bytes = Number(draft) * factors[unit];
      if (!Number.isFinite(bytes) || !Number.isInteger(bytes)) return null;
      return String(bytes);
    }
    if (kind === "duration") {
      const factors: Record<string, number> = {
        ms: 1,
        seconds: 1000,
        minutes: 60_000,
        hours: 3_600_000,
      };
      const base = setting.kind === "milliseconds" ? "ms" : "seconds";
      const value = Number(draft) * (factors[unit] / factors[base]);
      if (!Number.isFinite(value) || !Number.isInteger(value)) return null;
      return String(value);
    }
    return draft;
  }
  function validate(setting: Setting): string {
    const raw = rawValue(setting);
    if (raw === null) return "Enter a whole number in the selected unit.";
    const kind = controlKind(setting);
    if (
      kind === "integer" ||
      kind === "decimal" ||
      kind === "bytes" ||
      kind === "duration"
    ) {
      const num = Number(raw);
      if (!Number.isFinite(num)) return "Enter a number.";
      const min = constraintNumber(setting, "minimum");
      const max = constraintNumber(setting, "maximum");
      if (min !== undefined && num < min) return `Must be at least ${min}.`;
      if (max !== undefined && num > max) return `Must be at most ${max}.`;
    }
    return "";
  }
  function confirmEdit() {
    if (!editing) return;
    const problem = validate(editing);
    if (problem) {
      setEditError(problem);
      return;
    }
    stage.mutate({ ...editing, value: rawValue(editing) });
  }
  function cancelEdit() {
    edit(undefined);
    setEditError("");
  }
  function renderControl(setting: Setting) {
    const kind = controlKind(setting);
    const common = {
      autoFocus: true,
      disabled: locked,
      onChange: (event: { target: { value: string } }) =>
        setDraft(event.target.value),
      onKeyDown: (event: { key: string }) => {
        if (event.key === "Enter") confirmEdit();
        if (event.key === "Escape") cancelEdit();
      },
    };
    if (kind === "boolean") {
      return (
        <button
          type="button"
          role="switch"
          aria-checked={draft === "true"}
          aria-label={settingLabel(setting.field)}
          disabled={locked}
          onClick={() => setDraft(draft === "true" ? "false" : "true")}
          onKeyDown={(event: { key: string }) => {
            if (event.key === "Enter") confirmEdit();
            if (event.key === "Escape") cancelEdit();
          }}
        >
          {draft === "true" ? "On" : "Off"}
        </button>
      );
    }
    if (kind === "select") {
      return (
        <select
          aria-label={settingLabel(setting.field)}
          value={draft}
          {...common}
        >
          {!draft && <option value="">Select…</option>}
          {setting.choices.map((value) => (
            <option key={value} value={value}>
              {choiceLabel(setting.kind, value)}
            </option>
          ))}
        </select>
      );
    }
    if (kind === "bytes") {
      return (
        <span className="row">
          <input
            type="number"
            step="any"
            aria-label={settingLabel(setting.field)}
            value={draft}
            {...common}
          />
          <select
            aria-label="Unit"
            value={unit}
            disabled={locked}
            onChange={(event) => setUnit(event.target.value)}
          >
            {["KiB", "MiB", "GiB", "TiB"].map((u) => (
              <option key={u}>{u}</option>
            ))}
          </select>
        </span>
      );
    }
    if (kind === "duration") {
      const units =
        setting.kind === "milliseconds"
          ? ["ms", "seconds", "minutes", "hours"]
          : ["seconds", "minutes", "hours"];
      return (
        <span className="row">
          <input
            type="number"
            step="any"
            aria-label={settingLabel(setting.field)}
            value={draft}
            {...common}
          />
          <select
            aria-label="Unit"
            value={unit}
            disabled={locked}
            onChange={(event) => setUnit(event.target.value)}
          >
            {units.map((u) => (
              <option key={u}>{u}</option>
            ))}
          </select>
        </span>
      );
    }
    return (
      <input
        type={kind === "text" ? "text" : "number"}
        step={kind === "integer" ? 1 : "any"}
        min={constraintNumber(setting, "minimum")}
        max={constraintNumber(setting, "maximum")}
        aria-label={settingLabel(setting.field)}
        value={draft}
        {...common}
      />
    );
  }
  const groups: { name: string; items: Setting[] }[] = [];
  for (const row of rows) {
    const name = settingGroup(row.field);
    const group = groups.find((g) => g.name === name);
    if (group) group.items.push(row);
    else groups.push({ name, items: [row] });
  }
  return (
    <>
      <div className="row">
        {[
          "application",
          "normalize",
          "merge",
          "convert",
          "pipeline",
          "rankings",
        ].map((s) => (
          <button
            key={s}
            disabled={locked || !!editing || !!queued.length}
            aria-pressed={activeSection === s}
            onClick={() => {
              edit(undefined);
              change(s);
              search("");
              if (urlSection) navigate("/configuration");
            }}
          >
            {s === "rankings"
              ? "Market rankings"
              : s[0].toUpperCase() + s.slice(1)}
          </button>
        ))}
      </div>
      {activeSection === "rankings" ? (
        <RankingSettings navigate={navigate} initialPolicy={policyParam} />
      ) : (
        <>
          {activeSection === "application" && <MonitorSettings />}
          <div className="between">
            <span className="muted">Configuration</span>
            <a
              href={SECTION_DOCS[activeSection]?.url}
              target="_blank"
              rel="noreferrer"
              aria-label={
                SECTION_DOCS[activeSection]?.label + " (opens in a new tab)"
              }
            >
              Documentation ↗
            </a>
          </div>
          <div className="between">
            <input
              placeholder="Filter settings"
              aria-label="Filter settings"
              value={filter}
              disabled={!!editing}
              onChange={(event) => search(event.target.value)}
            />
            <button
              disabled={query.isFetching || !!editing}
              onClick={() => void query.refetch()}
            >
              <RefreshCw />
              Refresh
            </button>
          </div>
          {query.isPending && <p role="status">Reading effective settings…</p>}
          {query.error && <p role="alert">{query.error.message}</p>}
          {save.error && <p role="alert">{save.error.message}</p>}
          {save.data && <p role="status">{save.data.message}</p>}
          {!!queued.length && (
            <div className="op-inline staged-bar" role="status">
              <strong>
                {queued.length} unsaved change{queued.length === 1 ? "" : "s"}
              </strong>
              <span className="muted">
                {queued.map((item) => settingLabel(item.field)).join(" · ")}
              </span>
              <button disabled={locked} onClick={() => queue([])}>
                Discard
              </button>
              <button
                className="primary"
                disabled={
                  locked || queued[0].version !== query.data?.[0]?.version
                }
                onClick={() => proposal.mutate(queued[0])}
              >
                Review &amp; save
              </button>
            </div>
          )}
          {query.data &&
            queued.length &&
            queued[0].version !== query.data[0]?.version && (
              <p role="alert">
                Settings changed on disk. Discard these edits and start again.
              </p>
            )}
          {review && (
            <section
              className="panel stack pad system-review"
              aria-live="polite"
            >
              <h2>Review changes</h2>
              {review.updates.map((item) => (
                <p key={item.field}>
                  {settingLabel(item.field)} ·{" "}
                  {formatSettingValue(
                    item.field,
                    query.data?.find((s) => s.field === item.field)?.kind ?? "",
                    item.before,
                  )}{" "}
                  →{" "}
                  <strong>
                    {formatSettingValue(
                      item.field,
                      query.data?.find((s) => s.field === item.field)?.kind ??
                        "",
                      item.after,
                    )}
                  </strong>{" "}
                  · {item.source}
                </p>
              ))}
              {review.acknowledgement && (
                <label className="row">
                  <input
                    type="checkbox"
                    checked={acknowledged}
                    onChange={(event) => acknowledge(event.target.checked)}
                  />
                  I accept the integrity risk of changing these Engine settings.
                </label>
              )}
              <p>
                Changes apply to this checkout across registries.{" "}
                {section === "application"
                  ? "Restart Studio after saving."
                  : "Existing runs keep their original settings."}
              </p>
              <div className="row">
                <button
                  disabled={locked || (review.acknowledgement && !acknowledged)}
                  className="primary"
                  onClick={() => save.mutate(review.id)}
                >
                  {save.isPending ? "Saving…" : "Apply change"}
                </button>
                <button disabled={locked} onClick={() => proposal.reset()}>
                  Cancel
                </button>
              </div>
            </section>
          )}
          {rows && (
            <section className="panel table-wrap settings-table">
              <table>
                <thead>
                  <tr>
                    <th>Setting</th>
                    <th>Value</th>
                    <th>Source</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((group) => (
                    <Fragment key={group.name}>
                      <tr className="settings-group">
                        <td colSpan={4}>{group.name}</td>
                      </tr>
                      {group.items.map((s) => (
                        <Fragment key={s.field}>
                          <tr>
                            <td title={s.purpose}>
                              <button
                                className="settings-disclosure"
                                aria-expanded={expanded === s.field}
                                onClick={() =>
                                  setExpanded(
                                    expanded === s.field ? null : s.field,
                                  )
                                }
                              >
                                {expanded === s.field ? "▾" : "▸"}
                              </button>{" "}
                              {settingLabel(s.field)}
                            </td>
                            <td
                              className={
                                s.kind === "path" || s.kind === "string"
                                  ? "mono system-value"
                                  : "system-value"
                              }
                            >
                              {editing?.field === s.field ? (
                                <>
                                  {renderControl(s)}
                                  {editError && (
                                    <p className="op-warning" role="alert">
                                      {editError}
                                    </p>
                                  )}
                                </>
                              ) : (
                                settingValue(s)
                              )}
                            </td>
                            <td>{s.source}</td>
                            <td>
                              {editing?.field === s.field ? (
                                <span className="row">
                                  <button
                                    className="primary"
                                    disabled={locked}
                                    aria-label={
                                      "Confirm " + settingLabel(s.field)
                                    }
                                    onClick={confirmEdit}
                                  >
                                    ✓
                                  </button>
                                  <button
                                    disabled={locked}
                                    aria-label={
                                      "Cancel " + settingLabel(s.field)
                                    }
                                    onClick={cancelEdit}
                                  >
                                    ×
                                  </button>
                                  {s.reset && (
                                    <button
                                      disabled={locked}
                                      onClick={() =>
                                        stage.mutate({ ...s, value: null })
                                      }
                                    >
                                      Reset
                                    </button>
                                  )}
                                </span>
                              ) : s.editable ? (
                                <button
                                  aria-label={"Edit " + settingLabel(s.field)}
                                  disabled={
                                    !!editing ||
                                    query.isFetching ||
                                    locked ||
                                    queued.some(
                                      (item) =>
                                        item.field === s.field ||
                                        item.version !== s.version,
                                    )
                                  }
                                  onClick={() => startEdit(s)}
                                >
                                  Edit
                                </button>
                              ) : (
                                <span className="muted">Read-only</span>
                              )}
                            </td>
                          </tr>
                          {expanded === s.field && (
                            <tr className="settings-description">
                              <td colSpan={4}>
                                <p>{DESCRIPTIONS[s.field] ?? s.purpose}</p>
                                {RELATED[s.field]?.length ? (
                                  <p className="muted">
                                    Related:{" "}
                                    {RELATED[s.field].map((field, i) => (
                                      <span key={field}>
                                        {i > 0 && ", "}
                                        <button
                                          onClick={() => {
                                            search("");
                                            setExpanded(field);
                                          }}
                                        >
                                          {settingLabel(field)}
                                        </button>
                                      </span>
                                    ))}
                                  </p>
                                ) : null}
                                <p className="muted">
                                  {s.default != null && (
                                    <>Default: {s.default} · </>
                                  )}
                                  {constraintNumber(s, "minimum") !==
                                    undefined &&
                                    `Allowed range: ${constraintNumber(s, "minimum")} – ${constraintNumber(s, "maximum") ?? "∞"} · `}
                                  {section === "application"
                                    ? "Restart Studio after saving."
                                    : "Applies to new runs."}
                                </p>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      ))}
                    </Fragment>
                  ))}
                </tbody>
              </table>
              {!rows.length && <p className="pad">No matching settings.</p>}
            </section>
          )}
          <ErrorNotice error={stage.error} />
        </>
      )}
    </>
  );
}

function EnvironmentReport({ checks }: { checks: Record<string, string> }) {
  const groups: Record<string, string[]> = {
    Workspace: [
      "profile",
      "environment",
      "registry",
      "finthesis",
      "python",
      "sqlite",
      "bundle",
      "fastapi",
      "uvicorn",
    ],
    "Research editors": [
      "marimo",
      "jupyterlab",
      "kernel",
      "theme",
      "formatter",
      "language server",
      "language_provider",
      "ruff executable",
      "ruff",
      "debugpy",
      "ipykernel",
      "jupyterlab-lsp",
      "jupyter-lsp",
      "jupyterlab-code-formatter",
      "python-lsp-server",
      "python-lsp-ruff",
    ],
    Engine: Object.keys(checks).filter((key) => key.startsWith("Engine · ")),
  };
  const named = new Set(Object.values(groups).flat());
  groups["Research libraries"] = Object.keys(checks).filter(
    (key) => !named.has(key),
  );
  function section(title: string) {
    const keys = groups[title].filter((key) => key in checks);
    if (!keys.length) return null;
    return (
      <section className="panel pad">
        <h2 className="mb-3">{title}</h2>
        <dl className="doctor-list">
          {keys.map((name) => {
            const value = checks[name];
            const unavailable =
              /missing|fail|unavailable|mismatch|invalid|false|repair|unsafe|unreadable|not_|stale/i.test(
                value,
              );
            return (
              <div key={name}>
                <dt>{name.replace(/^Engine · /, "").replaceAll("_", " ")}</dt>
                <dd
                  className="mono"
                  style={{
                    color: unavailable
                      ? "var(--choice)"
                      : value === "ready"
                        ? "var(--up-text)"
                        : "var(--time)",
                  }}
                >
                  {unavailable ? (
                    <ShieldAlert aria-hidden="true" />
                  ) : value === "ready" ? (
                    <CheckCircle aria-hidden="true" />
                  ) : null}
                  {value}
                </dd>
              </div>
            );
          })}
        </dl>
      </section>
    );
  }
  return (
    <div className="grid gap-4 xl:grid-cols-2 items-start">
      <div className="stack">
        {section("Workspace")}
        {section("Engine")}
      </div>
      <div className="stack">
        {section("Research editors")}
        {section("Research libraries")}
      </div>
    </div>
  );
}

function Diagnostics({ context }: Workspace) {
  const query = useQuery({
    queryKey: ["doctor", context.registry],
    queryFn: ({ signal }) =>
      api<Record<string, string>>("/diagnostics", signal),
  });
  return (
    <>
      <div className="between">
        <p>Local environment checks run without starting a kernel.</p>
        <button
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw />
          Check again
        </button>
      </div>
      {query.isPending && <p role="status">Checking dependencies…</p>}
      {query.error && <p role="alert">{query.error.message}</p>}
      <DatabaseAdmin />
      <SwitchEnvironment />
      <ResearchDiagnostics />
      {query.data && <EnvironmentReport checks={query.data} />}
      <EngineAdmin />
      <p className="muted">
        Run <code>ft studio doctor --{context.environment}</code> locally for
        interpreter details. Rerun <code>./install.sh</code> from your checkout
        to repair missing components.
      </p>
    </>
  );
}

const archiveChoices: Record<string, string[]> = {
  market: ["spot", "linear", "inverse", "option", "equity"],
  instrument_type: ["spot", "perpetual", "future", "option", "equity"],
  scope_kind: ["instrument", "family", "base_coin"],
  data_type: ["trades", "order_book_l2"],
  feed: ["snapshot", "incremental", "unknown"],
};
function Storage({ context }: Workspace) {
  const client = useQueryClient();
  const [grouped, group] = useState(false);
  const [search, filter] = useState("");
  const [origin, source] = useState("");
  const [offset, move] = useState(0);
  const [ids, pick] = useState<string[]>([]);
  const [criteria, configure] = useState<Record<string, string>>({});
  const filters = { ...criteria, ...(origin ? { origin } : {}) };
  const [active, select] = useState("");
  const [typed, type] = useState("");
  const query = useQuery({
    queryKey: ["storage", context.registry, grouped, search, filters, offset],
    queryFn: () =>
      post<ArchivePage>("/storage/search?grouped=" + grouped, {
        ...filters,
        search: search || null,
        offset,
      }),
  });
  const records = query.data;
  const row = records?.rows.find((r) => r.id === active);
  const proposal = useMutation({
    mutationFn: (action: Review["action"]) =>
      post<Review>("/storage/preview", {
        action,
        registry: context.registry,
        archive: action === "backup" ? null : active,
      }),
  });
  const confirm = useMutation({
    mutationFn: (id: string) =>
      post<{ message: string }>("/storage/confirm", {
        id,
        target: typed || null,
      }),
    onSettled: () => {
      proposal.reset();
      type("");
      void client.invalidateQueries({ queryKey: ["storage"] });
    },
  });
  const review = proposal.data;
  const locked = confirm.isPending || proposal.isPending;
  function reset() {
    proposal.reset();
    confirm.reset();
    type("");
    select("");
    move(0);
  }
  function propose(action: Review["action"]) {
    confirm.reset();
    type("");
    proposal.mutate(action);
  }
  const destructive = review?.action === "prune" || review?.action === "delete";
  return (
    <>
      <div className="between">
        <div className="row">
          <button
            disabled={locked}
            aria-pressed={!grouped}
            onClick={() => {
              reset();
              group(false);
            }}
          >
            Archives
          </button>
          <button
            disabled={locked}
            aria-pressed={grouped}
            onClick={() => {
              reset();
              group(true);
            }}
          >
            Nominal coverage
          </button>
        </div>
        {context.environment === "testing" ? (
          <button
            disabled={locked || !!review || !context.registry}
            onClick={() => propose("backup")}
          >
            <DatabaseBackup />
            Review backup
          </button>
        ) : (
          <span className="muted">Registry backups require Testing.</span>
        )}
      </div>
      <div className="row">
        <input
          aria-label="Search local archives"
          disabled={locked}
          type="search"
          placeholder="ID, venue or symbol"
          value={search}
          onChange={(e) => {
            reset();
            filter(e.target.value);
          }}
        />
        <select
          aria-label="Archive origin"
          disabled={locked}
          value={origin}
          onChange={(e) => {
            reset();
            source(e.target.value);
          }}
        >
          <option value="">All origins</option>
          <option value="remote">Remote</option>
          <option value="external">External</option>
        </select>
        <button disabled={locked} onClick={() => void query.refetch()}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <details className="panel pad administration">
        <summary>
          Archive selectors · {Object.keys(criteria).length} active
        </summary>
        <form
          className="selector-grid mt-3"
          onSubmit={(event) => {
            event.preventDefault();
            reset();
            configure(
              Object.fromEntries(
                Array.from(new FormData(event.currentTarget).entries())
                  .map(([k, v]) => [k, String(v).trim()])
                  .filter((entry) => entry[1]),
              ),
            );
          }}
          onReset={() => {
            reset();
            configure({});
          }}
        >
          {[
            "exchange",
            "instrument",
            "market",
            "instrument_type",
            "scope_kind",
            "match",
            "base_asset",
            "quote_asset",
            "data_type",
            "feed",
            "status",
            "raw_source_key",
            "start",
            "end",
          ].map((name) => (
            <label key={name}>
              {name[0].toUpperCase() + name.slice(1).replaceAll("_", " ")}
              {archiveChoices[name] ? (
                <select name={name}>
                  <option value="">All</option>
                  {archiveChoices[name].map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              ) : (
                <input
                  name={name}
                  maxLength={180}
                  placeholder={
                    name === "start" || name === "end"
                      ? "ISO 8601 with timezone"
                      : undefined
                  }
                />
              )}
            </label>
          ))}
          <button>Apply selectors</button>
          <button type="reset">Clear selectors</button>
        </form>
      </details>
      {!grouped && (
        <div className="row">
          <span>{ids.length} / 200 selected across pages</span>
          <button
            disabled={
              !records?.rows.length ||
              ids.length +
                records.rows.filter((row) => !ids.includes(row.id)).length >
                200
            }
            onClick={() =>
              pick(
                [
                  ...new Set([
                    ...ids,
                    ...(records?.rows.map((r) => r.id) ?? []),
                  ]),
                ].slice(0, 200),
              )
            }
          >
            Select page
          </button>
          <button disabled={!ids.length} onClick={() => pick([])}>
            Clear selection
          </button>
        </div>
      )}
      <PhysicalInspector />
      <StorageMaintenance
        testing={context.environment === "testing"}
        ids={ids}
        filters={filters}
      />
      {query.isPending && <p role="status">Reading registered archives…</p>}
      {query.error && <p role="alert">{query.error.message}</p>}
      {records && (
        <>
          <div className="system-capacity">
            <span>
              <Archive /> {records.total} {grouped ? "groups" : "archives"}
            </span>
            <span title={records.recorded_bytes + " bytes"}>
              {size(records.recorded_bytes)} recorded · {records.unknown_sizes}{" "}
              unknown sizes
            </span>
            <span title={records.free_bytes + " bytes"}>
              {size(records.free_bytes)} available on volume
            </span>
          </div>
          <p className="muted">
            {grouped
              ? "Complete registry entries grouped by stream. Gaps describe nominal archive intervals between the first and last bounds. Event coverage remains unverified."
              : "Browsing uses stored metadata. Select an archive to review its current verification or recovery options."}
          </p>
        </>
      )}
      {row && !review && (
        <section className="panel pad stack">
          <div className="between">
            <h2>
              local:{row.id} · {row.scope_identifier ?? "Unknown instrument"}
            </h2>
            <button disabled={locked} onClick={() => select("")}>
              Close
            </button>
          </div>
          <p className="muted">
            Last verification ·{" "}
            {row.last_verified_at ?? "No timestamp recorded"}
          </p>
          <dl className="doctor-list">
            {Object.entries(row).map(([field, text]) => (
              <div key={field}>
                <dt>{field.replaceAll("_", " ")}</dt>
                <dd className="mono">{text}</dd>
              </div>
            ))}
          </dl>
          <div className="row">
            <button disabled={locked} onClick={() => propose("verify")}>
              <CheckCircle />
              Review verification
            </button>
            <button disabled={locked} onClick={() => propose("reconcile")}>
              Review recovery
            </button>
          </div>
          <details>
            <summary>Destructive maintenance</summary>
            <button
              className="mt-3"
              disabled={locked}
              onClick={() =>
                propose(row.status === "failed" ? "prune" : "delete")
              }
            >
              <ShieldAlert />
              {row.status === "failed"
                ? "Plan failed reservation cleanup"
                : "Plan archive deletion"}
            </button>
          </details>
        </section>
      )}
      {proposal.isPending && <p role="status">Preparing review…</p>}
      {review && (
        <section className="panel pad stack system-review">
          <h2>Review {review.action}</h2>
          <p className="mono">
            {context.environment} · {review.registry}
          </p>
          <strong>{review.target}</strong>
          <p>{review.effect}</p>
          {destructive && (
            <label>
              Type <code>{review.target}</code> to confirm{" "}
              <input
                autoComplete="off"
                disabled={locked}
                value={typed}
                onChange={(e) => type(e.target.value)}
              />
            </label>
          )}
          <div className="row">
            <button
              className="primary"
              disabled={locked || (destructive && typed !== review.target)}
              onClick={() => confirm.mutate(review.id)}
            >
              {confirm.isPending ? "Working…" : "Confirm " + review.action}
            </button>
            <button disabled={locked} onClick={() => proposal.reset()}>
              Cancel
            </button>
          </div>
        </section>
      )}
      {(proposal.error || confirm.error) && (
        <p role="alert">{(proposal.error || confirm.error)?.message}</p>
      )}
      {confirm.data && <p role="status">{confirm.data.message}</p>}
      {records && (
        <>
          <section className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{grouped ? "Files" : "Local ID"}</th>
                  <th>Market</th>
                  <th>Data</th>
                  <th>Nominal interval · UTC</th>
                  <th>{grouped ? "Gaps" : "State"}</th>
                  <th className="text-right">Size</th>
                </tr>
              </thead>
              <tbody>
                {records.rows.map((r, i) => (
                  <tr key={r.id ?? i}>
                    <td>
                      {!grouped && (
                        <input
                          type="checkbox"
                          aria-label={"Select archive " + r.id}
                          checked={ids.includes(r.id)}
                          disabled={!ids.includes(r.id) && ids.length >= 200}
                          onChange={(event) =>
                            pick(
                              event.target.checked
                                ? [...ids, r.id]
                                : ids.filter((id) => id !== r.id),
                            )
                          }
                        />
                      )}
                      {grouped ? (
                        r.local_file_count
                      ) : (
                        <button
                          className="mono"
                          aria-pressed={r.id === active}
                          disabled={locked || !!review}
                          onClick={() => {
                            confirm.reset();
                            select(r.id);
                          }}
                        >
                          {r.id}
                        </button>
                      )}
                    </td>
                    <td>
                      <strong>{r.scope_identifier ?? "Unknown"}</strong>
                      <br />
                      <span className="muted">
                        {[r.exchange, r.market_category, r.instrument_type]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </td>
                    <td>
                      {r.data_type ?? "Unknown"}
                      <br />
                      <span className="muted">
                        {r.origin} {r.feed}
                      </span>
                    </td>
                    <td className="mono">
                      {r.start_at ?? r.earliest_start ?? "Unknown"}
                      <br />
                      {r.end_at ?? r.latest_end_exclusive ?? "Unknown"}
                    </td>
                    <td>
                      {grouped && r.gaps ? (
                        <details>
                          <summary>{r.gap_count} gaps</summary>
                          {r.gaps}
                        </details>
                      ) : grouped ? (
                        (r.gap_count ?? "Unknown")
                      ) : (
                        r.status
                      )}
                    </td>
                    <td
                      className="text-right mono"
                      title={r.bytes_written ?? r.recorded_bytes}
                    >
                      {size(r.bytes_written ?? r.recorded_bytes)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!records.rows.length && (
              <p className="pad">No registered archives match this view.</p>
            )}
          </section>
          <div className="row">
            <button
              disabled={locked || offset === 0 || !!review}
              onClick={() => {
                reset();
                move(offset - 30);
              }}
            >
              Previous
            </button>
            <button
              disabled={locked || !records.more || !!review}
              onClick={() => {
                reset();
                move(offset + 30);
              }}
            >
              Next
            </button>
          </div>
        </>
      )}
    </>
  );
}

export default function System(props: Workspace) {
  return (
    <div className="stack system">
      <h1>{props.page[0].toUpperCase() + props.page.slice(1)}</h1>
      {props.page === "storage" ? (
        <Storage {...props} />
      ) : props.page === "configuration" ? (
        <Configuration {...props} />
      ) : (
        <Diagnostics {...props} />
      )}
    </div>
  );
}
