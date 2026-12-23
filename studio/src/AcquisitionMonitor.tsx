import { formatPeriodDate } from "./period";

type Activity = { identity: string; activity: string };

export type AcquisitionProgress = {
  files: {
    resolved: number;
    total: number;
    remaining: number;
    downloaded: number;
    reused: number;
    failed: number;
    cancelled: number;
  };
  requests: {
    finished: number;
    total: number;
    failed: number;
    unsupported: number;
    archives: number;
  };
  provisional: boolean;
  finished: boolean;
  active: Activity[];
  discovering: Activity[];
  recent: string[];
  failures: string[];
};

export function acquisitionOf(progress: unknown): AcquisitionProgress | null {
  const data = (progress as { acquisition?: AcquisitionProgress } | undefined)
    ?.acquisition;
  return data?.files && data.requests ? data : null;
}

/** Colour follows what the line reports; the text always says it too. */
function tone(line: string): string {
  if (/^failed|error/i.test(line)) return "acq-failed";
  if (/retry|retrying/i.test(line)) return "acq-retry";
  if (/^cancelled|^unsupported/i.test(line)) return "acq-cancelled";
  if (/discover|listing|probing/i.test(line)) return "acq-discover";
  if (/verif|hash|check/i.test(line)) return "acq-verify";
  if (/^reused|reus/i.test(line)) return "acq-reused";
  if (/download/i.test(line)) return "acq-download";
  if (/^completed|^successful/i.test(line)) return "acq-done";
  return "";
}

export function AcquisitionMonitor({
  data,
  download,
  interval,
}: {
  data: AcquisitionProgress;
  download: boolean;
  interval?: string[] | null;
}) {
  const { files, requests } = data;
  const [done, total] = download
    ? [files.resolved, files.total]
    : [requests.finished, requests.total];
  const unit = download ? "Files resolved" : "Requests finished";
  const known = !download || !data.provisional;
  return (
    <section className="acq" aria-label="Acquisition progress">
      {interval && (
        <div className="muted">
          UTC [{formatPeriodDate(interval[0])}, {formatPeriodDate(interval[1])})
        </div>
      )}
      <div className="acq-head">
        {unit} {done}/{total}
        {download &&
          (data.provisional
            ? " · total provisional (discovery ongoing)"
            : " · total final")}
      </div>
      {known && total > 0 && (
        <progress aria-label={unit} max={total} value={done} />
      )}
      {download ? (
        <div className="acq-counts">
          <span className="acq-download">Downloaded {files.downloaded}</span>
          <span className="acq-reused">Reused {files.reused}</span>
          <span className={files.failed ? "acq-failed" : "muted"}>
            Failed {files.failed}
          </span>
          <span className={files.cancelled ? "acq-cancelled" : "muted"}>
            Cancelled {files.cancelled}
          </span>
          <span>Remaining {files.remaining}</span>
          <span className="muted">
            Discovery {requests.finished}/{requests.total} requests
          </span>
        </div>
      ) : (
        <div className="acq-counts">
          <span>Archives discovered {requests.archives}</span>
          <span className={requests.failed ? "acq-failed" : "muted"}>
            Failed {requests.failed}
          </span>
          <span className="muted">Unsupported {requests.unsupported}</span>
        </div>
      )}
      {[
        ...data.active.map((item) => ({ ...item, tone: tone(item.activity) })),
        // A discovery row stays one unless it is retrying or has failed.
        ...data.discovering.map((item) => ({
          ...item,
          tone: tone(item.activity) || "acq-discover",
        })),
      ].map((item, i) => (
        <div key={i} className={"acq-row " + item.tone} title={item.identity}>
          <span>{item.activity}</span>
          <span>{item.identity}</span>
        </div>
      ))}
      {data.recent.length > 0 && <div className="muted">Recent</div>}
      {data.recent.map((line, i) => (
        <div key={i} className={tone(line)}>
          {line}
        </div>
      ))}
      {data.failures
        .filter((line) => !data.recent.includes(line))
        .map((line, i) => (
          <div key={i} className="acq-failed">
            {line}
          </div>
        ))}
    </section>
  );
}
