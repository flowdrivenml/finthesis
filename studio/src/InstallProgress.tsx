import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "./api";
import type { Job } from "./apps";

/** The one install that is running or ran last. */
export function InstallProgress() {
  const client = useQueryClient();
  const job = useQuery({
    queryKey: ["apps-job"],
    queryFn: ({ signal }) => api<Job | null>("/apps/job", signal),
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 1000 : false,
  });
  const cancel = useMutation({
    mutationFn: () => post("/apps/job/cancel"),
    onSettled: () => job.refetch(),
  });
  const data = job.data;
  const done = data?.state === "done";
  useEffect(() => {
    if (done) void client.invalidateQueries({ queryKey: ["apps"] });
  }, [done, data?.id, client]);
  if (!data) return null;
  return (
    <section className="panel pad stack" aria-label="Install progress">
      <div className="between">
        <p role={data.state === "failed" ? "alert" : "status"}>
          <strong>{data.name}</strong> · {data.message}
        </p>
        {data.state === "running" && (
          <button disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            Cancel install
          </button>
        )}
      </div>
      {cancel.error && <p role="alert">{cancel.error.message}</p>}
      <details open={data.state === "failed"}>
        <summary>Log</summary>
        <pre className="app-log">{[data.command, ...data.log].join("\n")}</pre>
      </details>
    </section>
  );
}
