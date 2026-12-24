/** Step 3: what each column means. */
import {
  assign,
  codes,
  needsRecords,
  roleOf,
  roles,
  type Answers,
  type Inspection,
  type Role,
} from "./addData";
import { dataOf, MessageKinds, SampleMessage } from "./AddDataMessage";

const timeFormats = {
  epoch_seconds: "Seconds since 1970",
  epoch_milliseconds: "Milliseconds since 1970",
  epoch_microseconds: "Microseconds since 1970",
  epoch_nanoseconds: "Nanoseconds since 1970",
  iso: "ISO date and time",
  date_time: "Written date and time",
  excel: "Spreadsheet date number",
  seconds_after_midnight: "Seconds after midnight",
};
const local = ["date_time", "excel", "seconds_after_midnight", "iso"];
const zones = Intl.supportedValuesOf?.("timeZone") ?? [];

type Props = {
  inspection: Inspection;
  change: (answers: Answers) => void;
};

export default function Columns({ inspection, change }: Props) {
  const answers = inspection.answers;
  const set = (patch: Partial<Answers>) => change({ ...answers, ...patch });
  /** A new place for the records means new columns to suggest. */
  const relocate = (patch: Partial<Answers>) =>
    change({ ...answers, ...patch, columns: { time: [] }, sides: {} });
  const indexed = !!(answers.columns.bids || answers.columns.bid_price);
  const depth = answers.data === "depth";
  const noun = depth ? "books" : "trades";
  const sideColumn = answers.columns.side;
  const meanings = depth ? ["bid", "ask"] : ["buy", "sell", "unknown"];
  const names: Record<string, string> = {
    bid: "Bid (buy side of the book)",
    ask: "Ask (sell side of the book)",
    buy: "Buyer",
    sell: "Seller",
    unknown: "Unknown",
  };
  const menu = Object.entries(roles).filter(
    ([role]) =>
      !indexed || !["price", "size", "side", "trade_id"].includes(role),
  );
  const missing = needsRecords(inspection);
  return (
    <>
      {inspection.format === "JSON" && (
        <>
          <MessageKinds
            inspection={inspection}
            choose={(kind) =>
              relocate({
                data: dataOf(kind) ?? answers.data,
                message_field: inspection.message_kinds!.field,
                message_value: kind,
                records_path: answers.records_path ?? "",
              })
            }
          />
          <div className="between">
            <h3>Where are the {noun}?</h3>
            {missing ? (
              <span className="add-bad" role="alert">
                There is no price or size here
              </span>
            ) : (
              <span className="add-found">Found in this message</span>
            )}
          </div>
          <SampleMessage
            message={inspection.message}
            chosen={answers.records_path ?? ""}
            readable={!missing}
            choose={(records_path) => relocate({ records_path })}
          />
        </>
      )}
      <div className="between">
        <h3>
          As a table: one row for each {depth ? "book or change" : "trade"}
        </h3>
        <span className="add-found">Suggested by Studio</span>
      </div>
      <div className="add-table">
        <table>
          <thead>
            <tr>
              {inspection.columns.map((column) => {
                const role = roleOf(answers, column.name);
                return (
                  <th key={column.name} data-role={role}>
                    <select
                      aria-label={"Meaning of " + column.name}
                      value={role}
                      onChange={(e) =>
                        change(
                          assign(answers, column.name, e.target.value as Role),
                        )
                      }
                    >
                      {menu.map(([key, label]) => (
                        <option key={key} value={key}>
                          {label}
                        </option>
                      ))}
                    </select>
                    <code>{column.name}</code>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {inspection.rows.map((row, i) => (
              <tr key={i}>
                {inspection.columns.map((column, j) => (
                  <td
                    key={column.name}
                    data-role={roleOf(answers, column.name)}
                  >
                    {(row[j] ?? "").slice(0, 60)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="add-grid">
        {!answers.lobster && (
          <label>
            Time is written as
            <select
              value={answers.time_format}
              onChange={(e) => set({ time_format: e.target.value })}
            >
              {Object.entries(timeFormats).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        )}
        {answers.time_format === "date_time" && (
          <label>
            Date order
            <select
              value={answers.date_order}
              onChange={(e) => set({ date_order: e.target.value })}
            >
              <option value="ymd">Year, month, day</option>
              <option value="mdy">Month, day, year</option>
              <option value="dmy">Day, month, year</option>
            </select>
          </label>
        )}
        {local.includes(answers.time_format) && (
          <label>
            Time zone of the file
            <input
              list="add-zones"
              defaultValue={answers.time_zone ?? ""}
              key={answers.time_zone ?? ""}
              placeholder="UTC"
              onBlur={(e) => {
                const zone = e.target.value.trim() || undefined;
                if (zone !== answers.time_zone) set({ time_zone: zone });
              }}
            />
            <datalist id="add-zones">
              {["UTC", ...zones].map((zone) => (
                <option key={zone} value={zone} />
              ))}
            </datalist>
          </label>
        )}
        {(answers.price_scale !== undefined ||
          inspection.suggestions.some((s) => s.field === "price_scale") ||
          inspection.format === "Parquet" ||
          inspection.format === "CSV") && (
          <label>
            Prices in the file are multiplied by
            <input
              inputMode="numeric"
              defaultValue={answers.price_scale ?? ""}
              key={answers.price_scale ?? ""}
              placeholder="Not multiplied"
              onBlur={(e) => {
                const scale = e.target.value.trim() || undefined;
                if (scale !== answers.price_scale) set({ price_scale: scale });
              }}
            />
          </label>
        )}
        <label className="row">
          <input
            type="checkbox"
            checked={answers.decimal_comma}
            onChange={(e) => set({ decimal_comma: e.target.checked })}
          />
          62,40 means 62.40
        </label>
        {depth && !answers.lobster && (
          <label>
            Each row or message is
            <select
              value={answers.depth_mode}
              onChange={(e) =>
                set({ depth_mode: e.target.value as Answers["depth_mode"] })
              }
            >
              <option value="snapshots">A full snapshot of the book</option>
              <option value="changes">Changes; size 0 removes a price</option>
              {answers.snapshot_field && (
                <option value="by_field">Either, as the message says</option>
              )}
            </select>
          </label>
        )}
      </div>
      {sideColumn && !indexed && (
        <fieldset className="add-grid add-box">
          <legend>
            {depth
              ? "Which side of the book is each code?"
              : "Who started the trade?"}
          </legend>
          {codes(inspection, sideColumn).map((code) => (
            <label key={code}>
              <code>{code}</code>
              <select
                value={answers.sides?.[code] ?? ""}
                onChange={(e) =>
                  set({ sides: { ...answers.sides, [code]: e.target.value } })
                }
              >
                <option value="" disabled>
                  Choose
                </option>
                {meanings.map((meaning) => (
                  <option key={meaning} value={meaning}>
                    {names[meaning]}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </fieldset>
      )}
      {!sideColumn && !depth && (
        <p className="muted">
          No side column is chosen, so the side of every trade stays unknown.
        </p>
      )}
    </>
  );
}
