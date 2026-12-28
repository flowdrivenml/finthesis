/** "What you can get": the data there is for one instrument, and where. */
import type { ReactNode } from "react";
import { ccxt, sources, types } from "./sources";

export default function CanGet({
  text,
  children,
}: {
  text: string;
  children?: ReactNode;
}) {
  return (
    <section className="in-get" aria-label="What you can get">
      <h3>What you can get</h3>
      <p>{text}</p>
      {children}
    </section>
  );
}

/** For a crypto instrument: the historical downloads, or CCXT. */
export function cryptoData(exchange: string, option: boolean) {
  const source = sources.find((s) => s.id === exchange);
  const works = (source?.data ?? []).filter(
    (d) =>
      d.status === "works" &&
      (d.type.startsWith("option") ? option : !option || d.type === "trades"),
  );
  if (source && works.length)
    return {
      text: `${works.map((d) => types[d.type].name).join(", ")}. From ${source.name}.`,
      button: "Find data",
      path: "/data-sources/" + source.id,
    };
  const id =
    source?.ccxt?.id ??
    ccxt.exchanges.find((e) => e.id === exchange)?.id ??
    // An exchange added through CCXT is known there by the same name.
    (source ? undefined : exchange);
  return {
    text: "No download in FinThesis yet",
    button: id ? "Open in CCXT" : undefined,
    path: id && "/data-sources/ccxt?exchange=" + id,
  };
}
