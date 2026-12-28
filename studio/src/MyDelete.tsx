/** Delete: what goes, what stays and what cannot be undone, and only then the click. */
import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { post } from "./api";
import { amount, manyDates, type Row } from "./myData";
import { displayName } from "./names";
import type { components } from "./schema";

type Schema = components["schemas"];
type Plan = Schema["MyDeletePlan"];
type Way = Plan["ways"][number];
export type Deleted = Schema["MyDeleted"];

const ways: Record<Way, [string, string]> = {
  range: ["Some days", "You choose which"],
  standard: ["Only the standard format", "The original stays"],
  original: ["Only the original", "The standard format stays"],
  all: ["Everything", ""],
};
const words = { original: "Original", standard: "Standard format" };
const files = (n: number) =>
  `${n.toLocaleString("en-GB")} ${n === 1 ? "file" : "files"}`;

/** The last day of a month that is written as "2026-02". */
const monthEnd = (month: string) => {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
};

export default function MyDelete({
  rows,
  done,
  cancel,
}: {
  rows: Row[];
  done: (results: Deleted[]) => void;
  cancel: () => void;
}) {
  const client = useQueryClient();
  const group = useId();
  const ids = rows.map((row) => row.id);
  // Nothing is chosen beforehand, neither a way nor a range.
  const [picked, pick] = useState<Way | "">("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const base = useQuery({
    queryKey: ["my-data", "delete", ids, "all"],
    queryFn: () => post<Plan>("/my-data/delete/plan", { ids, way: "all" }),
    staleTime: 0,
    gcTime: 0,
  });
  const offered = base.data?.ways ?? [];
  const way = offered.length === 1 ? offered[0] : picked;
  const months = !!base.data?.months;
  const valid = /^\d{4}-\d\d$/;
  const first = months ? (valid.test(from) ? from + "-01" : "") : from;
  const last = months ? (valid.test(to) ? monthEnd(to) : "") : to;
  const ranged = way === "range";
  const ready = !!way && (!ranged || (!!first && !!last && first <= last));
  const ask = { ids, way, ...(ranged ? { first, last } : {}) };
  const asked = useQuery({
    queryKey: ["my-data", "delete", ids, way, first, last],
    queryFn: () => post<Plan>("/my-data/delete/plan", ask),
    enabled: ready && way !== "all",
    staleTime: 0,
    gcTime: 0,
  });
  const shown = way === "all" ? base : asked;
  const plan = ready ? shown.data : undefined;
  const remove = useMutation({
    mutationFn: () =>
      post<Deleted[]>("/my-data/delete", { ...ask, token: plan!.token }),
    onSuccess: async (results) => {
      done(results);
      await client.invalidateQueries({ queryKey: ["my-data"] });
    },
    // What was shown is out of date, so it is worked out again.
    onError: () =>
      client.invalidateQueries({ queryKey: ["my-data", "delete"] }),
  });
  const input = (
    label: string,
    value: string,
    change: (value: string) => void,
  ) => (
    <label>
      {label}
      <input
        type={months ? "month" : "date"}
        value={value}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );

  return (
    <section className="md-delete" aria-label="Delete">
      <h3>Delete</h3>
      {base.isPending && <p role="status">Looking at the files…</p>}
      {base.error && <p role="alert">{base.error.message}</p>}
      {offered.length > 1 && (
        <fieldset>
          <legend className="sr-only">What to delete</legend>
          {offered.map((id) => (
            <label key={id}>
              <input
                type="radio"
                name={group}
                checked={way === id}
                onChange={() => {
                  remove.reset();
                  pick(id);
                }}
              />
              <span>
                <strong>{ways[id][0]}</strong>
                {ways[id][1] && <small>{ways[id][1]}</small>}
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {ranged && (
        <>
          {months && (
            <p className="muted">
              Each file holds a whole month and files are never cut, so you
              choose months.
            </p>
          )}
          <div className="row md-range">
            {input(months ? "First month" : "First day", from, setFrom)}
            {input(months ? "Last month" : "Last day", to, setTo)}
          </div>
          {!!first && !!last && first > last && (
            <p role="alert">The last one is before the first.</p>
          )}
        </>
      )}
      {ready && shown.isFetching && !plan && (
        <p role="status">Looking at the files…</p>
      )}
      {ready && asked.error && way !== "all" && (
        <p role="alert">{asked.error.message}</p>
      )}
      {plan && (
        <div role="status" className="md-effect">
          {!plan.going.length ? (
            <p>You have nothing from these days.</p>
          ) : (
            <>
              <p>
                {plan.files === 0
                  ? "No file is deleted."
                  : `This deletes ${files(plan.files)}. ${plan.bytes < 2e6 ? "Under 2 MB comes" : amount(plan.bytes) + " come"} back.`}
              </p>
              {plan.wider && (
                <p className="md-warn">
                  More days go than you chose, because files are never cut.
                </p>
              )}
              {plan.everything && (
                <p className="md-warn">That is everything you have of it.</p>
              )}
              {rows.length === 1 && (
                <ul>
                  {plan.going.map((part) => (
                    <li key={part.format}>
                      {words[part.format]}:{" "}
                      {part.days.length
                        ? manyDates(part.days)
                        : files(part.files)}
                    </li>
                  ))}
                </ul>
              )}
              {plan.projects.length > 0 && (
                <p className="md-warn">
                  Used in {plan.projects.map(displayName).join(", ")}. Results
                  you saved may not run again.
                </p>
              )}
              {plan.notes.map((note) => (
                <p key={note} className="muted">
                  {note}
                </p>
              ))}
            </>
          )}
          {plan.blocked && <p role="alert">{plan.blocked}</p>}
        </div>
      )}
      {remove.error && <p role="alert">{remove.error.message}</p>}
      <div className="row">
        <button
          type="button"
          className="md-danger"
          disabled={!plan?.token || shown.isFetching || remove.isPending}
          onClick={() => remove.mutate()}
        >
          {remove.isPending ? "Deleting…" : (plan?.button ?? "Delete")}
        </button>
        <button type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}

/** What came of it. Of several, each one that failed says why. */
export function Results({
  results,
  close,
}: {
  results: Deleted[];
  close: () => void;
}) {
  const good = results.filter((r) => r.done);
  const bad = results.filter((r) => !r.done);
  const bytes = results.reduce((n, r) => n + (r.bytes ?? 0), 0);
  return (
    <div className="panel md-results" role="status">
      <div>
        {good.length > 0 && (
          <p>
            {good.length === 1 ? good[0].name : `${good.length} sets`}: done.{" "}
            {bytes >= 2e6 && `${amount(bytes)} came back.`}
          </p>
        )}
        {bad.map((r) => (
          <p key={r.id} className="md-warn">
            {r.name}: {r.message}
          </p>
        ))}
      </div>
      <button type="button" onClick={close}>
        Close
      </button>
    </div>
  );
}

/** Files that a deletion left when it was stopped halfway. */
export function Leftovers({ count, bytes }: { count: number; bytes: number }) {
  const client = useQueryClient();
  const clear = useMutation({
    mutationFn: () => post<number>("/my-data/leftovers"),
    onSettled: () => client.invalidateQueries({ queryKey: ["my-data"] }),
  });
  if (!count) return null;
  return (
    <div className="panel md-results">
      <div>
        <p>
          A deletion was stopped halfway. {files(count)} you deleted{" "}
          {count === 1 ? "is" : "are"} still on the disk, {amount(bytes)}.
        </p>
        {clear.error && <p role="alert">{clear.error.message}</p>}
      </div>
      <button
        type="button"
        disabled={clear.isPending}
        onClick={() => clear.mutate()}
      >
        Delete the leftovers
      </button>
    </div>
  );
}
