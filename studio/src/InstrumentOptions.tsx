/** One exchange's options on one coin: the expiries, then strikes with calls and puts. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { date, type Expiry, type Ref } from "./instruments";

type Props = {
  /** The page's filters, narrowed to this group. */
  query: string;
  show: (selected: [string, string, string]) => void;
};

export default function InstrumentOptions({ query, show }: Props) {
  const [open, setOpen] = useState<string | null>(null);
  const found = useQuery({
    queryKey: ["instrument-options", query],
    queryFn: ({ signal }) =>
      api<Expiry[]>("/instruments/options?" + query, signal),
  });
  const side = (item: Ref | null | undefined) =>
    item ? (
      <button onClick={() => show([item.exchange, item.section, item.symbol])}>
        {item.label}
      </button>
    ) : (
      "—"
    );
  if (found.error) return <p role="alert">{found.error.message}</p>;
  if (!found.data) return <p className="muted">Loading options…</p>;
  return (
    <div className="in-expiries">
      {found.data.map((expiry) => {
        const key = expiry.expires ?? "";
        const name = expiry.expires ? date(expiry.expires) : "No expiry given";
        return (
          <div key={key}>
            <button
              aria-expanded={open === key}
              onClick={() => setOpen(open === key ? null : key)}
            >
              {name} · {expiry.strikes.length} strikes
            </button>
            {open === key && (
              <table aria-label={"Options expiring " + name}>
                <thead>
                  <tr>
                    <th>Strike</th>
                    <th>Call</th>
                    <th>Put</th>
                  </tr>
                </thead>
                <tbody>
                  {expiry.strikes.map((strike, index) => (
                    <tr key={index}>
                      <td>{strike.strike ?? "—"}</td>
                      <td>{side(strike.call)}</td>
                      <td>{side(strike.put)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        );
      })}
    </div>
  );
}
