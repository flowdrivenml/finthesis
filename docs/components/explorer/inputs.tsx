import { useEffect, useRef, useState } from "react";
import {
  instruments,
  key,
  venues,
  markets,
  sources,
  streams,
  type Workflow,
  type Instrument,
  type Stream,
} from "./model";

function Picker({
  workflow,
  index,
  onSave,
  close,
}: {
  workflow: Workflow;
  index: number;
  onSave: (i: Instrument) => void;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const choices = instruments(workflow.source);
  const original = workflow.inputs[index];
  const taken = (item: Instrument) =>
    workflow.inputs.some((other, i) => i !== index && key(other) === key(item));
  const [draft, setDraft] = useState(
    original ?? choices.find((i) => !taken(i)) ?? choices[0],
  );
  const venueOptions = choices.filter((i) => i.venue === draft.venue);
  const symbols = venueOptions.filter((i) => i.market === draft.market);
  function update(options: Instrument[]) {
    const samePair = (item: Instrument) =>
      item.base === draft.base && item.quote === draft.quote;
    const next =
      options.find((i) => samePair(i) && i.market === draft.market) ??
      options.find(samePair) ??
      options.find((i) => i.market === draft.market) ??
      options[0];
    const feeds = next.feeds.filter((feed) => draft.feeds.includes(feed));
    setDraft({ ...next, feeds: feeds.length ? feeds : next.feeds });
  }
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-labelledby="market-picker" onClose={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!taken(draft)) {
            onSave(draft);
            ref.current?.close();
          }
        }}
      >
        <h2 id="market-picker">
          {original ? "Edit instrument" : "Add an instrument"}
        </h2>
        <label>
          Exchange
          <select
            value={draft.venue}
            onChange={(e) =>
              update(choices.filter((i) => i.venue === e.target.value))
            }
          >
            {[...new Set(choices.map((i) => i.venue))].map((venue) => (
              <option key={venue} value={venue}>
                {venues[venue]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Market
          <select
            value={draft.market}
            onChange={(e) =>
              update(venueOptions.filter((i) => i.market === e.target.value))
            }
          >
            {[...new Set(venueOptions.map((i) => i.market))].map((market) => (
              <option key={market} value={market}>
                {markets[market]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Instrument
          <select
            value={draft.symbol}
            onChange={(e) =>
              update(symbols.filter((i) => i.symbol === e.target.value))
            }
          >
            {symbols.map((i) => (
              <option key={i.symbol}>{i.symbol}</option>
            ))}
          </select>
        </label>
        {taken(draft) ? (
          <p role="alert">This market is already selected.</p>
        ) : (
          <p className="we-muted">
            {draft.venue === "example_exchange"
              ? "Synthetic equity from the catalogue example."
              : workflow.source === "exchange" && draft.venue === "binance"
                ? "Binance archives provide trades only."
                : "Sample symbols. Check availability for your dates."}
          </p>
        )}
        <div className="we-spread">
          <button type="button" onClick={() => ref.current?.close()}>
            Cancel
          </button>
          <button className="we-primary" disabled={taken(draft)}>
            {original ? "Save changes" : "Add instrument"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function Inputs({
  workflow,
  change,
  inspect,
  count,
  expanded,
  children,
}: {
  workflow: Workflow;
  change: (inputs: Instrument[]) => void;
  inspect: (button: HTMLButtonElement) => void;
  count: number;
  expanded: boolean;
  children: React.ReactNode;
}) {
  const [edit, pick] = useState<number>();
  const { source, inputs } = workflow;
  const fixed = source === "merged" || source === "converted";
  const choices = instruments(source);
  function replace(index: number, item: Instrument) {
    const next = inputs.slice();
    next[index] = item;
    change(next);
  }
  return (
    <div className="we-inputs">
      <button
        className="we-label"
        onClick={(event) => inspect(event.currentTarget)}
        aria-expanded={expanded}
        aria-label={"About " + sources[source][0]}
      >
        {sources[source][1]} · {count} stream{count === 1 ? "" : "s"}{" "}
        <span aria-hidden="true">ⓘ</span>
      </button>
      {inputs.map((item, index) => {
        const identity =
          venues[item.venue] + " " + item.symbol + " " + markets[item.market];
        const allowed = choices.find((i) => key(i) === key(item))!.feeds;
        return (
          <section
            className="we-source"
            data-port="inputs"
            key={key(item)}
            aria-label={identity}
          >
            <div className="we-spread">
              {fixed ? (
                <strong>{item.symbol}</strong>
              ) : (
                <button
                  className="we-edit"
                  aria-label={"Edit " + identity}
                  onClick={() => pick(index)}
                >
                  {item.symbol}
                  <svg
                    aria-hidden="true"
                    width="13"
                    height="13"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                  >
                    <path d="m4 16 13-13 4 4-13 13-5 1zM14 6l4 4" />
                  </svg>
                </button>
              )}
              {!fixed && inputs.length > 1 && (
                <button
                  className="we-remove"
                  aria-label={"Remove " + identity}
                  onClick={() => change(inputs.filter((_, i) => i !== index))}
                >
                  ×
                </button>
              )}
            </div>
            <div className="we-venue">
              {venues[item.venue]} · {markets[item.market]}
            </div>
            <div className="we-row">
              {(Object.keys(streams) as Stream[]).map((feed) => {
                const on = item.feeds.includes(feed);
                if (fixed && !on) return null;
                const supported = allowed.includes(feed);
                const title = !supported
                  ? "Unavailable from this archive adapter"
                  : on && item.feeds.length === 1
                    ? "Keep at least one stream"
                    : undefined;
                return fixed ? (
                  <span key={feed} className="we-chip" data-feed={feed}>
                    {streams[feed]}
                  </span>
                ) : (
                  <button
                    key={feed}
                    className="we-chip"
                    data-feed={feed}
                    aria-pressed={on}
                    title={title}
                    aria-label={
                      streams[feed] + (!supported ? " unavailable" : "")
                    }
                    disabled={!!title}
                    onClick={() =>
                      replace(index, {
                        ...item,
                        feeds: allowed.filter((f) =>
                          f === feed ? !on : item.feeds.includes(f),
                        ),
                      })
                    }
                  >
                    {streams[feed]}
                  </button>
                );
              })}
            </div>
          </section>
        );
      })}
      {!fixed && inputs.length < choices.length && (
        <button className="we-add" onClick={() => pick(inputs.length)}>
          ＋ Add instrument
        </button>
      )}
      {children}
      {edit !== undefined && (
        <Picker
          index={edit}
          workflow={workflow}
          onSave={(item) => replace(edit, item)}
          close={() => pick(undefined)}
        />
      )}
    </div>
  );
}
