/** Step 4: the converted rows, the period and anything to look at first. */
import { Check } from "lucide-react";
import {
  previewRow,
  refusal,
  utcText,
  type Answers,
  type Inspection,
  type SymbolSummary,
} from "./addData";

type Props = {
  inspection: Inspection;
  symbols: SymbolSummary[];
  market: (symbol: string) => string;
  change: (answers: Answers) => void;
  confirmed: boolean;
  confirm: (value: boolean) => void;
};

export default function CheckStep(props: Props) {
  const { inspection, symbols } = props;
  const depth = inspection.answers.data === "depth";
  const guesses = inspection.suggestions.filter((s) => s.confirm);
  return (
    <>
      {inspection.problem && (
        <p className="op-warning" role="alert">
          {refusal(inspection.problem)}
        </p>
      )}
      {inspection.problem?.code === "bad_row" && (
        <label className="add-check">
          <input
            type="checkbox"
            checked={inspection.answers.skip_bad_rows}
            onChange={(e) =>
              props.change({
                ...inspection.answers,
                skip_bad_rows: e.target.checked,
              })
            }
          />
          Skip bad rows. How many were skipped, and why, is stored with the
          data.
        </label>
      )}
      {inspection.measured?.skip_reasons.map((r) => (
        <p key={r.reason}>
          {r.count.toLocaleString()} {r.count === 1 ? "row" : "rows"}:{" "}
          {r.reason} (for example line {r.examples[0]?.[0]}:{" "}
          {r.examples[0]?.[1]})
        </p>
      ))}
      {inspection.scope === "sample" && (
        <p className="op-warning">
          This file is large, so these numbers come from its first rows only.
          Every row is checked when you add it.
          {inspection.statistics_range &&
            " The file's own statistics give the period " +
              utcText(inspection.statistics_range[0]) +
              " to " +
              utcText(inspection.statistics_range[1]) +
              "."}
        </p>
      )}
      {symbols.map((s) => (
        <div key={s.symbol}>
          <h3>First rows after conversion · {props.market(s.symbol)}</h3>
          <div className="add-table add-converted">
            <table>
              <thead>
                <tr>
                  <th data-role="time">Time (UTC)</th>
                  <th data-role="symbol">Market</th>
                  <th data-role="side">{depth ? "Event" : "Side"}</th>
                  <th data-role="price">{depth ? "Bid change" : "Price"}</th>
                  <th data-role="size">{depth ? "Ask change" : "Size"}</th>
                </tr>
              </thead>
              <tbody>
                {[...s.head.slice(0, 5), ...s.tail.slice(-2)].map((line, i) => {
                  const row = previewRow(line, inspection.answers.data);
                  return (
                    <tr key={i}>
                      <td data-role="time">
                        {utcText(row.time).replace(" UTC", "")}
                      </td>
                      <td data-role="symbol">{props.market(s.symbol)}</td>
                      <td data-role="side">{row.side}</td>
                      <td data-role="price">{row.price}</td>
                      <td data-role="size">{row.size}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="add-box">
            <h3>Period, read from the file</h3>
            <dl className="add-period">
              <dt>First {depth ? "event" : "trade"}</dt>
              <dd>{utcText(s.first_ns)}</dd>
              <dt>Last {depth ? "event" : "trade"}</dt>
              <dd>{utcText(s.last_ns)}</dd>
              <dt>{depth ? "Events" : "Trades"}</dt>
              <dd>{(depth ? s.events : s.rows).toLocaleString()}</dd>
              {depth && s.best_bid && s.best_ask && (
                <>
                  <dt>Book at the end</dt>
                  <dd>
                    {s.best_bid.join(" × ")} / {s.best_ask.join(" × ")}
                  </dd>
                </>
              )}
            </dl>
            {s.gap_count ? (
              <p className="op-warning">
                {s.gap_count.toLocaleString()} gaps longer than one hour, for
                example {utcText(s.gaps[0]?.from_ns)} to{" "}
                {utcText(s.gaps[0]?.to_ns)}.
              </p>
            ) : (
              <p className="add-found">
                <Check size={16} /> No long gaps found
              </p>
            )}
            {s.duplicate_trade_ids > 0 && (
              <p className="op-warning">
                {s.duplicate_trade_ids.toLocaleString()} trade IDs appear more
                than once. All rows are kept.
              </p>
            )}
          </div>
        </div>
      ))}
      {!!guesses.length && (
        <div className="add-box">
          <h3>Please confirm what Studio guessed</h3>
          <ul>
            {guesses.map((s) => (
              <li key={s.field + s.value}>
                <strong>{s.field.replaceAll("_", " ")}</strong>: {s.value}.{" "}
                {s.reason}
              </li>
            ))}
          </ul>
          <label className="add-check">
            <input
              type="checkbox"
              checked={props.confirmed}
              onChange={(e) => props.confirm(e.target.checked)}
            />
            I checked these against the rows
          </label>
        </div>
      )}
    </>
  );
}
