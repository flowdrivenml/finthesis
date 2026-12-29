import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import { OpenIn, useOpenIn } from "./OpenIn";
import { RunView } from "./RunView";
import {
  languageName,
  took,
  type Program,
  type Run,
  type Schema,
} from "./types";

const TIMES = 5;

/** The median and spread of the last runs with the latest one's code and data. */
function measured(runs: Run[]) {
  const key = (run: Run) =>
    run.code.fingerprint + (run.data ?? []).map((d) => d.fingerprint).join();
  const latest = runs.find((run) => run.outcome === "finished");
  if (!latest) return;
  const seconds = runs
    .filter((r) => r.outcome === "finished" && key(r) === key(latest))
    .slice(0, TIMES)
    .flatMap((r) => (r.seconds == null ? [] : [r.seconds]))
    .sort((a, b) => a - b);
  if (seconds.length < TIMES) return;
  return {
    median: seconds[Math.floor(seconds.length / 2)],
    low: seconds[0],
    high: seconds[seconds.length - 1],
  };
}

/** The chosen program: Run or Stop, and its kept runs. */
export function ProgramPanel({
  project,
  program,
  untrusted,
}: {
  project: string;
  program: Program;
  untrusted: string;
}) {
  const client = useQueryClient();
  const [chosen, setChosen] = useState<number>();
  // The last run number a measurement will reach.
  const [until, setUntil] = useState(0);
  const address = "/projects/" + project + "/programs";
  const runs = useQuery({
    queryKey: ["programs", project, "runs", program.id],
    queryFn: ({ signal }) =>
      api<Schema["RunInfo"][]>(
        address + "/runs?program=" + encodeURIComponent(program.id),
        signal,
      ),
    refetchInterval: (query) => {
      const last = query.state.data?.[0]?.run;
      const measuring =
        last?.outcome === "finished" && (last.number ?? 0) < until;
      return last?.outcome === "running" || measuring ? 1000 : false;
    },
  });
  const going = runs.data?.find((item) => item.run.outcome === "running");
  const latest = runs.data?.[0];
  const outcome = latest?.run.outcome;
  // The list beside says how the last run ended.
  useEffect(() => {
    if (outcome && outcome !== program.last)
      void client.invalidateQueries({
        queryKey: ["programs", project, "list"],
      });
  }, [outcome, program.last, project, client]);
  const start = useMutation({
    mutationFn: ({ anyway, times }: { anyway: boolean; times: number }) =>
      post<Schema["Started"]>(address + "/run", {
        program: program.id,
        anyway,
        times,
      }),
    async onSuccess(started, { times }) {
      setChosen(undefined);
      setUntil(started.number ? started.number + times - 1 : 0);
      await client.invalidateQueries({ queryKey: ["programs", project] });
    },
  });
  const stop = useMutation({
    mutationFn: (number: number) =>
      post(address + "/stop", { program: program.id, number }),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["programs", project] }),
  });
  const shown = runs.data?.find((item) => item.run.number === chosen) ?? latest;
  const warning = start.data?.warning;
  const times = measured(runs.data?.map((item) => item.run) ?? []);
  const tools = useOpenIn(project, program.id);
  const editor = tools.editor;
  return (
    <section className="panel pad stack code-panel" aria-label="Chosen code">
      <div className="between">
        <div>
          <h2>{program.name}</h2>
          <p className="muted">
            {languageName[program.language]}
            {program.data.length > 0 &&
              " · reads " +
                program.data.map((d) => `${d.id} as ${d.alias}`).join(", ")}
          </p>
          {program.about && <p>{program.about}</p>}
        </div>
        {going ? (
          <button
            className="primary"
            disabled={stop.isPending}
            onClick={() => stop.mutate(going.run.number)}
          >
            Stop
          </button>
        ) : (
          <button
            className="primary"
            disabled={start.isPending || !!program.problem || !!untrusted}
            onClick={() => start.mutate({ anyway: false, times: 1 })}
          >
            Run
          </button>
        )}
      </div>
      <p className="muted">
        Folder: <span className="mono code-path">{program.folder}</span>
      </p>
      <OpenIn tools={tools} disabled={!!untrusted} />
      {program.problem && <p role="alert">{program.problem}</p>}
      {program.language !== "sql" && !program.problem && (
        <p className="muted">
          {program.build.length > 0 && (
            <>
              Builds with{" "}
              <span className="mono">{program.build.join(" ")}</span>
              {". "}
            </>
          )}
          Runs <span className="mono">{program.run.join(" ")}</span>. It can do
          what you can do on this computer; FinThesis gives it your data only to
          read.
        </p>
      )}
      {program.language === "sql" && (
        <p className="muted">
          Runs <span className="mono">{program.query}</span> with DuckDB. It can
          read this data and nothing else.
        </p>
      )}
      {program.language === "rust" && runs.data?.length === 0 && (
        <p>
          The first build downloads packages from crates.io on the internet, and
          building a package can run its code.
        </p>
      )}
      {warning && (
        <div className="row" role="alert">
          <span>{warning}</span>
          <button
            onClick={() =>
              start.mutate({ anyway: true, times: start.variables!.times })
            }
          >
            Run anyway
          </button>
          <button onClick={() => start.reset()}>Don’t run</button>
        </div>
      )}
      {!going && latest?.run.outcome === "finished" && (
        <div className="row">
          <button
            disabled={start.isPending || !!program.problem || !!untrusted}
            onClick={() => start.mutate({ anyway: false, times: TIMES })}
          >
            Measure again {TIMES} times
          </button>
          {times && (
            <span>
              Median {took(times.median)}, from {took(times.low)} to{" "}
              {took(times.high)} over the last {TIMES} runs.
            </span>
          )}
        </div>
      )}
      {(runs.error || start.error || stop.error) && (
        <p role="alert">{(runs.error ?? start.error ?? stop.error)!.message}</p>
      )}
      {runs.data && runs.data.length > 0 && (
        <div className="row" role="group" aria-label="Runs">
          {runs.data.map((item) => (
            <button
              key={item.run.number}
              aria-pressed={item === shown}
              onClick={() => setChosen(item.run.number)}
            >
              Run {item.run.number}
            </button>
          ))}
        </div>
      )}
      {shown ? (
        <RunView
          key={shown.run.number}
          project={project}
          program={program.id}
          run={shown.run}
          size={shown.size}
          deleted={() => setChosen(undefined)}
          open={
            editor && !untrusted
              ? {
                  name: editor.name,
                  at: (place) =>
                    tools.open.mutate({ app: editor.id, ...place }),
                }
              : undefined
          }
        />
      ) : (
        runs.data && (
          <p>Not run yet. Press Run to see that it works, then change it.</p>
        )
      )}
    </section>
  );
}
