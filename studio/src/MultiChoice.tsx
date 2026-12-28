/** A filter that allows several values, searched, with how many each would give. */
import { useState } from "react";
import type { MarketList } from "./instruments";

type Props = {
  label: string;
  values: MarketList["facets"][number]["values"];
  chosen: string[];
  change: (chosen: string[]) => void;
  /** Quick groups above the list: each continent's countries. */
  groups?: MarketList["continents"];
};

const MOST = 200;

export default function MultiChoice(props: Props) {
  const [find, setFind] = useState("");
  const { chosen, values } = props;
  const found = values.filter((item) =>
    item.value.toLowerCase().includes(find.toLowerCase()),
  );
  // Ticked values stay in view, also when nothing has them any more.
  const listed = [
    ...found,
    ...chosen
      .filter((value) => !values.some((item) => item.value === value))
      .map((value) => ({ value, count: 0 })),
  ];
  const summary = !chosen.length
    ? "All"
    : chosen.length <= 2
      ? chosen.join(", ")
      : `${chosen.length} chosen`;
  return (
    <div className="in-multi">
      <span className="muted" aria-hidden="true">
        {props.label}
      </span>
      <details
        name="in-filter"
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.currentTarget.open = false;
          e.currentTarget.querySelector("summary")?.focus();
        }}
      >
        <summary aria-label={`${props.label}: ${summary}`}>{summary}</summary>
        <div className="in-multi-list" role="group" aria-label={props.label}>
          <input
            type="search"
            aria-label={"Find in " + props.label}
            placeholder="Search"
            value={find}
            onChange={(e) => setFind(e.target.value)}
          />
          {props.groups && (
            <div className="row">
              {Object.entries(props.groups).map(([name, countries]) => {
                const here = values
                  .map((item) => item.value)
                  .filter((value) => countries.includes(value));
                return (
                  here.length > 0 && (
                    <button key={name} onClick={() => props.change(here)}>
                      {name}
                    </button>
                  )
                );
              })}
            </div>
          )}
          {chosen.length > 0 && (
            <button onClick={() => props.change([])}>Clear</button>
          )}
          <ul>
            {listed.slice(0, MOST).map((item) => (
              <li key={item.value}>
                <label>
                  <input
                    type="checkbox"
                    checked={chosen.includes(item.value)}
                    onChange={() =>
                      props.change(
                        chosen.includes(item.value)
                          ? chosen.filter((v) => v !== item.value)
                          : [...chosen, item.value],
                      )
                    }
                  />
                  <span>{item.value}</span>
                  <span className="muted">{item.count.toLocaleString()}</span>
                </label>
              </li>
            ))}
          </ul>
          {listed.length > MOST && (
            <p className="muted">
              {listed.length - MOST} more. Type to find them.
            </p>
          )}
        </div>
      </details>
    </div>
  );
}
