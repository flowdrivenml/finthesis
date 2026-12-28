/** One stock, ETF, index or currency pair. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api } from "./api";
import CanGet from "./CanGet";
import { DataPart, type Own } from "./InstrumentOwn";
import type { MarketDetails } from "./instruments";

const SEEN = "openbb-yahoo-seen";

type Props = {
  market: string;
  symbol: string;
  show: (symbol: string) => void;
  navigate: (path: string) => void;
  own: Own;
};

export default function MarketDetailsPanel(props: Props) {
  const { market, symbol } = props;
  const [asking, setAsking] = useState(false);
  const found = useQuery({
    queryKey: ["instrument-market-details", market, symbol],
    queryFn: ({ signal }) =>
      api<MarketDetails>(
        `/instruments/markets/${market}/details?` +
          new URLSearchParams({ symbol }),
        signal,
      ),
  });
  const data = found.data;
  const open = () => {
    localStorage.setItem(SEEN, "1");
    props.navigate(
      "/data-sources/openbb?" +
        new URLSearchParams({
          call: data!.get.call,
          symbol: data!.get.symbol,
        }),
    );
  };
  return (
    <aside className="panel pad in-details" aria-label="Details">
      <div className="between">
        <h2>{data?.name ?? symbol}</h2>
        <button
          className="icon"
          aria-label="Close details"
          onClick={() => props.show("")}
        >
          <X />
        </button>
      </div>
      {found.error && <p role="alert">{found.error.message}</p>}
      {data && (
        <>
          <p className="mono in-symbol">{data.symbol}</p>
          {data.get.alpaca && (
            <DataPart
              own={props.own}
              one={{
                exchange: market,
                section: "",
                symbol,
                name: data.name,
                where: "Alpaca",
                type: market,
                data: "order",
              }}
            />
          )}
          <CanGet text={data.get.text}>
            {data.get.alpaca && (
              <button
                className="primary"
                onClick={() => props.navigate(data.get.alpaca!)}
              >
                Get from Alpaca
              </button>
            )}
            {data.get.notes.map((note) => (
              <p key={note} className="muted">
                {note}
              </p>
            ))}
            {asking ? (
              <>
                <p role="status">
                  This data comes from Yahoo. It is meant for personal use.
                  Check its terms.
                </p>
                <button className="primary" onClick={open}>
                  Continue to OpenBB
                </button>
              </>
            ) : (
              <button
                className={data.get.alpaca ? undefined : "primary"}
                onClick={() =>
                  localStorage.getItem(SEEN) ? open() : setAsking(true)
                }
              >
                Open in OpenBB
              </button>
            )}
          </CanGet>
          <h3>All details</h3>
          <dl>
            {data.details.map((item) => (
              <div key={item.name}>
                <dt>{item.name}</dt>
                <dd>{item.value}</dd>
              </div>
            ))}
          </dl>
          {data.listings.length > 0 && (
            <details className="in-listings">
              <summary>+{data.listings.length} listings</summary>
              <ul>
                {data.listings.map((other) => (
                  <li key={other.symbol}>
                    <button onClick={() => props.show(other.symbol)}>
                      {other.label}
                      {other.delisted && " · delisted"}
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <p className="muted">
            List from{" "}
            <a
              href="https://github.com/JerBouma/FinanceDatabase"
              target="_blank"
              rel="noreferrer"
            >
              FinanceDatabase
            </a>
            {data.list_date && `, ${data.list_date}`}. May be out of date. It is
            MIT licensed, © 2023 Jeroen Bouma. Thank you to its volunteers.
          </p>
        </>
      )}
    </aside>
  );
}
