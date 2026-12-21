import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { post } from "./api";
import type { components } from "./schema";

type Row = Record<string, string>;
type Review = components["schemas"]["InventoryReview"] & { snapshots?: Row };
export const title = (name: string) => name.replaceAll("_", " ");

export function Facts({ data }: { data: Row }) {
  return (
    <dl className="inventory-facts">
      {Object.entries(data).map(([field, value]) => (
        <div key={field}>
          <dt>{title(field)}</dt>
          <dd className="mono">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function useReview() {
  const request = useMutation({
    mutationFn: async ({
      body,
      confirm,
    }: {
      body: unknown;
      confirm: string;
    }) => ({
      plan: await post<Review>("/inventory/review", body),
      confirm,
    }),
  });
  return {
    review: (body: unknown, confirm: string) =>
      request.mutate({ body, confirm }),
    busy: request.isPending,
    error: request.error,
    step: request.data,
    close: request.reset,
  };
}

export function Confirm({
  step,
  back,
  done,
}: {
  step: { plan: Review; confirm: string };
  back: () => void;
  done: (result: Row) => void;
}) {
  const client = useQueryClient();
  const { plan, confirm } = step;
  const [checked, check] = useState(false);
  const deleting =
    plan.detail.action === "preview" && "eligible_count" in plan.detail;
  const commit = useMutation({
    mutationFn: () => post<Row>("/inventory/confirm", { token: plan.token }),
    onSuccess: (result) => {
      for (const key of [
        "inventory",
        "specifications",
        "operations",
        "market-status",
        "policies",
      ])
        void client.invalidateQueries({ queryKey: [key] });
      done(result);
      back();
    },
  });
  return (
    <section className="panel pad stack">
      <div className="row">
        <ShieldCheck />
        <h2>{plan.effect}</h2>
      </div>
      <p className="muted">
        Registry · <code>{plan.registry}</code>
      </p>
      <Facts data={plan.detail} />
      {deleting && (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Snapshot</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(plan.snapshots ?? {}).map(([id, status]) => (
                  <tr key={id}>
                    <td className="mono">{id}</td>
                    <td>
                      {status === "blocked" ? "Keep · referenced" : "Delete"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {Number(plan.detail.eligible_count) > 0 ? (
            <label className="inventory-check">
              <input
                type="checkbox"
                checked={checked}
                onChange={(e) => check(e.target.checked)}
              />
              I reviewed the eligible snapshots and understand deletion is
              permanent.
            </label>
          ) : (
            <p>No eligible snapshots. Referenced snapshots are protected.</p>
          )}
        </>
      )}
      {commit.error && <p role="alert">{commit.error.message}</p>}
      <div className="row">
        <button disabled={commit.isPending} onClick={back}>
          Back to draft
        </button>
        <button
          className={deleting ? "danger" : "primary"}
          disabled={
            commit.isPending || !!commit.error || (deleting && !checked)
          }
          onClick={() => commit.mutate()}
        >
          {confirm}
        </button>
      </div>
    </section>
  );
}
