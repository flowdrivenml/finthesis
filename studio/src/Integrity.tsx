import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "./api";
import type { components } from "./schema";
import type { Row } from "./model";

type Schema = components["schemas"];
const checks = "/datasets/checks/";

function Check({ identity, file }: { identity: string; file?: string }) {
  const client = useQueryClient();
  const target = { key: identity, file };
  const verify = useMutation({
    mutationFn: () => post<Schema["Verification"]>(checks + "verify", target),
  });
  const summary = useMutation({
    mutationFn: (digest?: string) =>
      post<Schema["SummaryPlan"]>(
        checks + "summary/" + (digest ? "confirm" : "review"),
        { ...target, digest },
      ),
    onSuccess(plan) {
      if (plan.status === "refreshed")
        void client.invalidateQueries({ queryKey: ["datasets"] });
    },
  });
  const result = verify.data;
  const plan = summary.data;
  const error = verify.error ?? summary.error;
  const pending = verify.isPending || summary.isPending;
  return (
    <div className="stack">
      <p>
        {file
          ? "Check the selected file and shared manifest against their registered SHA-256 values. This does not verify every file in the publication."
          : "Read the entire indexed conversion and compare each artifact against its retained fingerprint."}{" "}
        Reading large files may take time.
      </p>
      <div className="row">
        <button
          disabled={pending}
          onClick={() => {
            summary.reset();
            verify.mutate();
          }}
        >
          {verify.isPending
            ? "Checking…"
            : file
              ? "Verify file"
              : "Verify converted output"}
        </button>
        {file && (
          <button
            disabled={pending}
            onClick={() => {
              verify.reset();
              summary.mutate(undefined);
            }}
          >
            Review summary refresh
          </button>
        )}
      </div>
      {error && <p role="alert">{error.message}</p>}
      {result && (
        <div role="status">
          <strong>Verified · {result.scope}</strong>
          {result.checksum && (
            <p className="mono">SHA-256 · {result.checksum}</p>
          )}
          {result.artifacts_checked && (
            <p>Artifacts checked · {result.artifacts_checked}</p>
          )}
        </div>
      )}
      {plan && (
        <div className="stack">
          <p>
            File {plan.file} · {plan.memberships} retained memberships ·
            registry <code>{plan.registry}</code>
          </p>
          {plan.status === "review" ? (
            <>
              <p>
                Replace this file’s SQLite summary with the summary derived from
                retained publication evidence. The Parquet file stays unchanged.
                This cannot repair missing or damaged data.
              </p>
              <button
                className="primary"
                disabled={pending}
                onClick={() => summary.mutate(plan.digest)}
              >
                Refresh file {plan.file} summary
              </button>
            </>
          ) : (
            <p role="status">Summary refreshed.</p>
          )}
        </div>
      )}
    </div>
  );
}

export function Integrity({ row }: { row: Row }) {
  const [offset, setOffset] = useState(0);
  const [selected, select] = useState("");
  const files = useQuery({
    queryKey: ["datasets", row.key, "files", offset],
    enabled: row.stage !== "Converted",
    queryFn: ({ signal }) =>
      api<Schema["FilePage"]>(
        "/datasets/" + row.key + "/files?offset=" + offset,
        signal,
      ),
  });
  if (row.stage === "Converted") return <Check identity={row.key} />;
  if (files.error) return <p role="alert">{files.error.message}</p>;
  if (!files.data) return <p>Reading file identities…</p>;
  const page = files.data;
  const file = page.files.includes(selected) ? selected : page.files[0];
  return (
    <div className="stack">
      <div className="row">
        {file ? (
          <label className="row">
            Primary file
            <select
              value={file}
              onChange={(event) => select(event.target.value)}
            >
              {page.files.map((id) => (
                <option key={id}>{id}</option>
              ))}
            </select>
          </label>
        ) : (
          <p>No complete primary files available.</p>
        )}
        {(offset > 0 || page.more) && (
          <>
            <button disabled={!offset} onClick={() => setOffset(offset - 50)}>
              Previous files
            </button>
            <button
              disabled={!page.more}
              onClick={() => setOffset(offset + 50)}
            >
              Next files
            </button>
          </>
        )}
      </div>
      {file && <Check key={file} file={file} identity={row.key} />}
    </div>
  );
}

export function Migration({ environment }: { environment: string }) {
  const client = useQueryClient();
  const migration = useMutation({
    mutationFn: (digest?: string) =>
      post<Schema["MigrationPlan"]>(
        checks + "migration/" + (digest ? "confirm" : "review"),
        { digest },
      ),
    onSuccess(plan) {
      if (plan.applied)
        void client.invalidateQueries({ queryKey: ["datasets"] });
    },
  });
  const result = migration.data;
  return (
    <details className="panel pad">
      <summary>Registration migration · {environment} registry</summary>
      <div className="stack mt-3">
        <p>
          Review all legacy aggregates across this registry, including entries
          outside the current filters. Verification reads the original
          artifacts. Applying registers eligible primary files and retains links
          to the old IDs. Each registration commits separately.
        </p>
        <button
          disabled={migration.isPending}
          onClick={() => migration.mutate(undefined)}
        >
          {migration.isPending
            ? "Checking registrations…"
            : "Preview registration migration"}
        </button>
        {migration.error && <p role="alert">{migration.error.message}</p>}
        {result && (
          <>
            <p role="status">
              {result.applied ? "Migration finished" : "Preview"} ·{" "}
              {result.items.length} aggregates · {result.conflicts} conflicts ·
              registry <code>{result.registry}</code>
            </p>
            {!!result.items.length && (
              <div className="table-wrap max-h-72">
                <table>
                  <thead>
                    <tr>
                      <th>Legacy ID</th>
                      <th>Primary files</th>
                      <th>Status</th>
                      <th>Publication</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.items.map((item) => (
                      <tr key={item.legacy_id}>
                        <td>{item.legacy_id}</td>
                        <td>{item.primary_files}</td>
                        <td>{item.status}</td>
                        <td>{item.publication ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {result.conflicts !== "0" && (
              <p>
                Conflicts are skipped. Legacy merges and missing or inconsistent
                normalization evidence need separate review.
              </p>
            )}
            {!result.applied &&
              result.items.some((item) => item.status === "eligible") && (
                <button
                  className="primary"
                  onClick={() => migration.mutate(result.digest)}
                >
                  Register all eligible files in {environment}
                </button>
              )}
          </>
        )}
      </div>
    </details>
  );
}
