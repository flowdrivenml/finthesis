/** The one panel shown in place of a page while the registry cannot be used. */
import { Database, RefreshCw } from "lucide-react";
import { Reviewed, type Result } from "./Administration";
import RestartStudio from "./RestartStudio";
import type { components } from "./schema";

export type Health = components["schemas"]["DatabaseHealth"];

export default function Recovery({
  health,
  instance,
  updated,
  checking,
  check,
  done,
}: {
  health: Health;
  instance: string;
  updated: Result | null;
  checking: boolean;
  check: () => void;
  done: (result: Result) => void;
}) {
  const backup = updated?.rows?.[0]?.Backup;
  return (
    <section
      className="panel pad stack recovery administration"
      aria-label="Database status"
    >
      <h2 className="row">
        <Database /> {updated ? "Your database was updated" : health.title}
      </h2>
      {updated ? (
        <>
          {backup && (
            <>
              <p>The backup taken before the update is here:</p>
              <pre className="mono recovery-command">{backup}</pre>
            </>
          )}
          <p>Restart Studio to use the updated database.</p>
          <RestartStudio instance={instance} primary />
        </>
      ) : (
        <>
          <p>{health.detail}</p>
          {health.command && (
            <pre className="mono recovery-command">{health.command}</pre>
          )}
          {health.state === "restart" && (
            <RestartStudio instance={instance} primary />
          )}
          {health.state === "update" && (
            <Reviewed name="migrate" label="Review update" done={done} />
          )}
          {health.state !== "restart" && health.state !== "update" && (
            <div className="row">
              <button disabled={checking} onClick={check}>
                <RefreshCw />
                {checking ? "Checking…" : "Check again"}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
