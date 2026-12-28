/** Every detail of one instrument. */
import { Fragment, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api } from "./api";
import CanGet, { cryptoData } from "./CanGet";
import { DataPart, type Own } from "./InstrumentOwn";
import { date, type Details, type Field } from "./instruments";

const TOPICS = [
  "Basics",
  "Dates",
  "Order sizes",
  "Price rules",
  "Leverage and fees",
  "Order types",
  "Limits",
  "Risk",
  "Options",
  "Technical",
];

type Props = {
  selected: [string, string, string];
  fields: Field[];
  show: (selected: [string, string, string] | null) => void;
  navigate: (path: string) => void;
  own: Own;
};

export default function InstrumentDetails({
  selected,
  fields,
  show,
  navigate,
  own,
}: Props) {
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
  const everything = (data?.fields ?? []).filter((item) =>
    [item.label, item.name, item.about, item.text, item.value]
      .join(" ")
      .toLowerCase()
      .includes(find.toLowerCase()),
  );
  // Grouped by topic, in the order the details file gives them.
  const topics = [...new Set(everything.map((item) => item.topic))].sort(
    (a, b) => TOPICS.indexOf(a) - TOPICS.indexOf(b),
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
          <DataPart
            own={own}
            one={{
              exchange,
              section,
              symbol,
              name: data.name,
              where: data.about.split(" · ")[0].replace(/ \w+$/, ""),
              type: data.main.find((item) => item.name === "type")?.value ?? "",
              data: "none",
            }}
          />
          {!data.get_data && (
            <Crypto
              data={cryptoData(exchange, data.about.includes(" option"))}
              navigate={navigate}
            />
          )}
          <h3>All details</h3>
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
              {data.main_text?.map((item) => (
                <div key={item.name}>
                  <dt>{label(item.name)}</dt>
                  <dd>{item.value}</dd>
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
              <dl>
                {topics.map((topic) => (
                  <Fragment key={topic}>
                    <h3>{topic}</h3>
                    {everything
                      .filter((item) => item.topic === topic)
                      .map((item) => (
                        <div key={item.name}>
                          <dt className="in-dt" title={item.about}>
                            {item.label}
                            <code className="muted">{item.name}</code>
                          </dt>
                          <dd>
                            {item.text}
                            {item.text !== item.value && (
                              <code className="muted in-raw">
                                {" "}
                                {item.value}
                              </code>
                            )}
                          </dd>
                        </div>
                      ))}
                  </Fragment>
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

function Crypto({
  data,
  navigate,
}: {
  data: ReturnType<typeof cryptoData>;
  navigate: (path: string) => void;
}) {
  return (
    <CanGet text={data.text}>
      {data.path && (
        <button onClick={() => navigate(data.path!)}>{data.button}</button>
      )}
    </CanGet>
  );
}
