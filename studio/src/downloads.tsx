/** The queue of Get data, and one line of it, for every page that shows downloads. */
import { Fragment, useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "./api";
import type { components } from "./schema";
import { myDataPath } from "./tools";
import "./GetData.css";

export type Job = components["schemas"]["GetJob"];

export function useDownloads() {
  const client = useQueryClient();
  const queue = useQuery({
    queryKey: ["get-data-queue"],
    queryFn: ({ signal }) => api<{ jobs: Job[] }>("/get-data/queue", signal),
    refetchInterval: (query) =>
      query.state.data?.jobs.some((job) =>
        ["queued", "running"].includes(job.state ?? ""),
      )
        ? 1000
        : false,
  });
  const jobs = queue.data?.jobs ?? [];
  const finished = jobs.filter((job) => job.state === "done").length;
  const before = useRef<number>(undefined);
  useEffect(() => {
    if (!queue.data) return;
    if (before.current !== undefined && finished > before.current)
      void client.invalidateQueries({ queryKey: ["my-data"] });
    before.current = finished;
  }, [finished, queue.data, client]);
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["get-data-queue"] });
  const act = useMutation({
    mutationFn: (path: string) => post("/get-data/queue/" + path),
    onSettled: refresh,
  });
  return { jobs, act, refresh };
}

const gigabytes = (bytes: number) =>
  bytes >= 1e9
    ? (bytes / 1e9).toFixed(1) + " GB"
    : bytes >= 1e6
      ? (bytes / 1e6).toFixed(1) + " MB"
      : Math.ceil(bytes / 1e3) + " KB";

export function Line({
  job,
  kinds,
  act,
  navigate,
}: {
  job: Job;
  kinds: components["schemas"]["DataKind"][];
  act: (path: string) => void;
  navigate: (path: string) => void;
}) {
  const names = [...new Set(job.parts.map((part) => part.kind))]
    .map((id) => kinds.find((kind) => kind.id === id)?.name ?? id)
    .join(", ");
  const symbols = [...new Set(job.parts.map((part) => part.target.symbol))];
  const sources = [...new Set(job.parts.map((part) => part.target.source))]
    .map(
      (id) =>
        kinds.flatMap((kind) => kind.sources).find((s) => s.id === id)?.name ??
        id,
    )
    .join(", ");
  const title = `${sources} ${symbols.join(", ")} · ${names} · ${
    job.one_day
      ? `the newest day up to ${job.last}`
      : job.first + (job.last === job.first ? "" : " to " + job.last)
  }`;
  const running = job.state === "running";
  const link = (path: string, label: string) => (
    <a
      className="button"
      href={path}
      onClick={(e) => {
        e.preventDefault();
        navigate(path);
      }}
    >
      {label}
    </a>
  );
  const opened = job.parts.find((part) => part.state === "done")?.dataset;
  return (
    <li aria-label={title}>
      <div>
        <strong>{title}</strong>
        <span role="status">
          {running
            ? job.message?.startsWith("Making")
              ? job.message + "…"
              : `Getting ${job.done} of ${job.files || "?"} files · ${gigabytes(job.bytes ?? 0)}`
            : job.state === "queued"
              ? "Waiting for the download before it."
              : job.state === "confirm" && !job.message
                ? `This is ${job.size ? gigabytes(job.size) : "of unknown size"}. ${job.standard_size ? `The Standard format needs about ${gigabytes(job.standard_size)} more. ` : ""}${gigabytes(job.free ?? 0)} are free on this computer.`
                : job.message}
        </span>
        {running && (
          <progress
            max={job.files || undefined}
            value={job.done || undefined}
          />
        )}
      </div>
      <div className="row">
        {(running || job.state === "queued") && (
          <button type="button" onClick={() => act("stop")}>
            Stop
          </button>
        )}
        {job.state === "confirm" && (
          <button
            type="button"
            className="primary"
            onClick={() => act("continue?confirmed=true")}
          >
            {job.message
              ? "Yes, go on and charge me"
              : job.standard_size || job.ask
                ? "Get it"
                : "Download anyway"}
          </button>
        )}
        {(job.state === "stopped" || job.state === "failed") && (
          <button type="button" onClick={() => act("continue")}>
            Continue
          </button>
        )}
        {job.notebook &&
          link(
            `/notebooks/${job.project}?show=${encodeURIComponent("notebooks/" + job.notebook)}`,
            "Open notebook",
          )}
        {opened && link(myDataPath({ open: "raw/" + opened }), "Open")}
        {opened &&
          job.state === "done" &&
          (["rust", "sql"] as const).map((language) => (
            <Fragment key={language}>
              {link(
                myDataPath({ open: "raw/" + opened, use: language }),
                language === "rust" ? "Use in Rust" : "Use in SQL",
              )}
            </Fragment>
          ))}
        {!running && job.state !== "queued" && (
          <button type="button" onClick={() => act("dismiss")}>
            {job.state === "confirm" ? "Cancel" : "Clear"}
          </button>
        )}
      </div>
    </li>
  );
}
