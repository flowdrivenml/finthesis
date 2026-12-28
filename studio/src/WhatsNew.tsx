/** What appeared, left and changed, from the history that is already saved. */
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { date, say, title, type Entry, type News } from "./instruments";

const PERIODS = [
  ["last", "Since the last refresh"],
  ["7", "7 days"],
  ["30", "30 days"],
];

type Props = {
  query: string;
  period: string;
  change: (period: string) => void;
  show: (selected: [string, string, string]) => void;
};

export default function WhatsNew({ query, period, change, show }: Props) {
  const params = new URLSearchParams(query);
  params.set("period", period);
  const found = useQuery({
    queryKey: ["instruments-new", params.toString()],
    queryFn: ({ signal }) => api<News>("/instruments/new?" + params, signal),
  });
  const data = found.data;

  const name = (item: {
    exchange: string;
    name: string;
    section?: string | null;
    symbol?: string | null;
  }) =>
    item.symbol ? (
      <button
        className="in-name"
        onClick={() => show([item.exchange, item.section!, item.symbol!])}
      >
        {item.name}
        <span className="muted mono">{item.symbol}</span>
      </button>
    ) : (
      item.name
    );
  const more = (shown: number, total: number) =>
    total > shown && (
      <p className="muted">
        The latest {shown} of {total.toLocaleString()}. Use the filters to see
        fewer.
      </p>
    );
  const entries = (label: string, rows: Entry[], total: number) => (
    <section aria-label={label} className="panel pad">
      <h2>
        {label} <span className="muted">{total.toLocaleString()}</span>
      </h2>
      {!total ? (
        <p className="muted">Nothing in this period.</p>
      ) : (
        <ul className="in-news">
          {rows.map((item) => (
            <li
              key={[
                item.exchange,
                item.section,
                item.symbol,
                item.name,
                item.status,
              ].join("~")}
            >
              <span>{name(item)}</span>
              <span>{item.label}</span>
              <span className="muted">
                {item.options
                  ? `${item.options.toLocaleString()} ${item.options === 1 ? "option" : "options"}`
                  : title(item.type)}
                {label !== "New" && item.status ? ", " + item.status : ""}
              </span>
              <span className="muted">{date(item.when)}</span>
            </li>
          ))}
        </ul>
      )}
      {more(rows.length, total)}
    </section>
  );

  return (
    <>
      <div role="group" aria-label="Period" className="row">
        {PERIODS.map(([value, text]) => (
          <button
            key={value}
            aria-pressed={period === value}
            onClick={() => change(value)}
          >
            {text}
          </button>
        ))}
      </div>
      {found.error && <p role="alert">{found.error.message}</p>}
      {data && (
        <>
          <p className="muted">
            {data.history.length > 0
              ? "History starts with the first refresh: " +
                data.history
                  .map((h) => `${h.label} on ${date(h.since)}`)
                  .join(", ") +
                ". Nothing older is known."
              : "There is no history yet."}
          </p>
          {entries("New", data.new, data.new_total)}
          {entries("Delisted or expired", data.gone, data.gone_total)}
          <section aria-label="Changed" className="panel pad">
            <h2>
              Changed{" "}
              <span className="muted">
                {data.changed_total.toLocaleString()}
              </span>
            </h2>
            {!data.changed_total ? (
              <p className="muted">Nothing in this period.</p>
            ) : (
              <ul className="in-news">
                {data.changed.map((item, index) => (
                  <li key={index}>
                    <span>{name(item)}</span>
                    <span>{item.label}</span>
                    <span>
                      {item.detail}:{" "}
                      {item.before == null
                        ? "nothing"
                        : say(item.column, item.before)}{" "}
                      →{" "}
                      {item.after == null
                        ? "nothing"
                        : say(item.column, item.after)}
                    </span>
                    <span className="muted">{date(item.when)}</span>
                  </li>
                ))}
              </ul>
            )}
            {more(data.changed.length, data.changed_total)}
          </section>
        </>
      )}
    </>
  );
}
