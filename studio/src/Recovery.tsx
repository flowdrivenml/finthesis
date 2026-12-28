/** The one panel shown in place of a page while the registry cannot be used. */
import { useState } from "react";
import { Database, RefreshCw } from "lucide-react";
import RestartStudio from "./RestartStudio";
import type { components } from "./schema";

export type Health = components["schemas"]["DatabaseHealth"];
export type SetupAction = components["schemas"]["Setup"]["action"];

export default function Recovery({
  health,
  instance,
  restartByItself,
  checking,
  working,
  check,
  setUp,
}: {
  health: Health;
  instance: string;
  restartByItself: boolean;
  checking: boolean;
  working: boolean;
  check: () => void;
  setUp: (action: SetupAction) => void;
}) {
  const [confirming, confirm] = useState(false);
  const { state } = health;
  const settingUp = working || !!health.automatic;
  const again = (
    <button disabled={checking} onClick={check}>
      <RefreshCw />
      {checking ? "Checking…" : "Check again"}
    </button>
  );
  return (
    <section
      className="panel pad stack recovery administration"
      aria-label="Database status"
    >
      <h2 className="row">
        <Database /> {health.title}
      </h2>
      {health.detail && <p>{health.detail}</p>}
      {!!health.found?.length && (
        <ul aria-label="What was found" className="recovery-found">
          {health.found.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
      {settingUp && <p role="status">Working. This can take a moment…</p>}
      {state === "restart" && (
        <RestartStudio
          instance={instance}
          automatic={restartByItself}
          primary
        />
      )}
      {!settingUp && (state === "update" || state === "missing") && (
        <div className="row">
          <button className="primary" onClick={() => setUp("retry")}>
            {state === "update" ? "Update now" : "Try again"}
          </button>
        </div>
      )}
      {!settingUp && (state === "update" || state === "different") && (
        <RestartStudio instance={instance} />
      )}
      {(state === "earlier" ||
        state === "busy" ||
        state === "damaged" ||
        state === "unreachable" ||
        state === "newer" ||
        state === "different") && (
        <div className="row">
          {again}
          {health.can_start_new && !confirming && (
            <button disabled={working} onClick={() => confirm(true)}>
              Start with a new database
            </button>
          )}
        </div>
      )}
      {health.can_start_new && confirming && (
        <div className="system-review stack pad">
          <p>
            Start with a new, empty database? The files listed above stay as
            they are.
          </p>
          <div className="row">
            <button
              className="primary"
              disabled={working}
              onClick={() => setUp("new")}
            >
              Yes, start new
            </button>
            <button onClick={() => confirm(false)}>Cancel</button>
          </div>
        </div>
      )}
    </section>
  );
}
