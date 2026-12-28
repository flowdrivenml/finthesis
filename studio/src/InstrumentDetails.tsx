/** Every detail of one instrument. */
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api } from "./api";
import { date, say, type Details, type Field } from "./instruments";

type Props = {
  selected: [string, string, string];
  fields: Field[];
  show: (selected: [string, string, string] | null) => void;
};

export default function InstrumentDetails({ selected, fields, show }: Props) {
  const [exchange, section, symbol] = selected;
  const [tab, setTab] = useState<"main" | "everything">("main");
  const [find, setFind] = useState("");
  const [copied, setCopied] = useState(false);
  const found = useQuery({
    queryKey: ["instrument", exchange, section, symbol],
    queryFn: ({ signal }) =>
      api<Details>(
        "/instruments/details?" +
          new URLSearchParams({ exchange, section, symbol }),
        signal,
      ),
  });
  useEffect(() => setCopied(false), [exchange, section, symbol]);
  const label = (key: string) =>
    fields.find((field) => field.key === key)?.label ?? key;
  const data = found.data;
  const everything = data?.everything.filter((item) =>
    (item.name + " " + item.value).toLowerCase().includes(find.toLowerCase()),
  );
  return (
    <aside className="panel pad in-details" aria-label="Details">
      <div className="between">
        <h2>{data?.name ?? symbol}</h2>
        <button
          className="icon"
          aria-label="Close details"
          onClick={() => show(null)}
        >
          <X />
        </button>
      </div>
      {found.error && <p role="alert">{found.error.message}</p>}
      {data && (
        <>
          <p className="muted">{data.about}</p>
          <p className="mono in-symbol">{data.symbol}</p>
          {data.through && (
            <p className="muted">
              Through CCXT {data.through.replace("ccxt ", "")}. Thanks to the{" "}
              <a
                href="https://github.com/ccxt/ccxt"
                target="_blank"
                rel="noreferrer"
              >
                CCXT
              </a>{" "}
              team and its contributors.
            </p>
          )}
          <button
            onClick={() =>
              navigator.clipboard
                .writeText(data.symbol)
                .then(() => setCopied(true))
            }
          >
            {copied ? "Copied" : "Copy symbol"}
          </button>
          <div role="group" aria-label="Which details" className="row">
            <button
              aria-pressed={tab === "main"}
              onClick={() => setTab("main")}
            >
              Main details
            </button>
            <button
              aria-pressed={tab === "everything"}
              onClick={() => setTab("everything")}
            >
              Everything ({data.everything.length})
            </button>
          </div>
          {tab === "main" ? (
            <dl>
              {data.main.map((item) => (
                <div key={item.name}>
                  <dt>{label(item.name)}</dt>
                  <dd>{say(item.name, item.value)}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <>
              <input
                type="search"
                aria-label="Find in these details"
                placeholder="Find in these details"
                value={find}
                onChange={(e) => setFind(e.target.value)}
              />
              <dl className="mono">
                {everything?.map((item) => (
                  <div key={item.name}>
                    <dt>{item.name}</dt>
                    <dd>{item.value}</dd>
                  </div>
                ))}
              </dl>
            </>
          )}
          {data.changes.length > 0 && (
            <section>
              <h3>What changed</h3>
              <ul>
                {data.changes.map((change, index) => (
                  <li key={index}>
                    {change.label} was {change.before} until{" "}
                    {date(change.until)}, then {change.after}.
                  </li>
                ))}
              </ul>
            </section>
          )}
          {data.also.length > 0 && (
            <section>
              <h3>Also on</h3>
              <div className="row">
                {data.also.map((other) => (
                  <button
                    key={other.exchange + other.section + other.symbol}
                    onClick={() =>
                      show([other.exchange, other.section, other.symbol])
                    }
                  >
                    {other.label}
                  </button>
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </aside>
  );
}
