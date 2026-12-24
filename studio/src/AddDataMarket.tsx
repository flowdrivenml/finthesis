/** Step 2: add only what the catalogue does not already know. */
import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { post } from "./api";
import { suggestedStep, utcDay, type SymbolSummary } from "./addData";

export type Draft = {
  include: boolean;
  symbol: string;
  base: string;
  quote: string;
  quantity: "base" | "quote" | "contracts";
  tick: string;
  step: string;
  stepsChecked: boolean;
  contractValue: string;
  contractAsset: string;
  from: string;
  to: string;
  checkedAt: string;
};

export type Known = {
  exchange: { code: string; name: string } | null;
  instrument: { symbol: string } | null;
  rules: Record<string, string | null> | null;
};

export function draft(summary: SymbolSummary, symbol: string): Draft {
  return {
    include: true,
    symbol,
    base: "",
    quote: "",
    quantity: "base",
    tick: "",
    step: "",
    stepsChecked: false,
    contractValue: "",
    contractAsset: "",
    // Filled from the data once it can be read.
    from: summary.first_ns ? utcDay(summary.first_ns) : "",
    to: summary.last_ns ? utcDay(summary.last_ns) : "",
    checkedAt: "",
  };
}

export function instrumentReady(value: Draft, known?: Known) {
  return (
    !!value.symbol && (!!known?.instrument || (!!value.base && !!value.quote))
  );
}

export function rulesReady(value: Draft, known?: Known) {
  if (known?.rules) return true;
  return (
    !!value.tick &&
    !!value.step &&
    value.stepsChecked &&
    !!value.from &&
    !!value.to &&
    !!value.checkedAt.trim() &&
    (value.quantity !== "contracts" ||
      (!!value.contractValue && !!value.contractAsset))
  );
}

type Props = {
  exchange: string;
  kind: { group: string; instrument: string; market: string };
  summary: SymbolSummary;
  prices: string[];
  sizes: string[];
  value: Draft;
  change: (value: Draft) => void;
  found: (known: Known) => void;
  several: boolean;
};

export default function Market(props: Props) {
  const { exchange, kind, summary, value, change, found } = props;
  const known = useQuery({
    queryKey: [
      "add-market",
      exchange,
      kind.instrument,
      kind.market,
      value.symbol,
      summary.first_ns,
      summary.last_ns,
    ],
    enabled: !!exchange && !!value.symbol,
    queryFn: () =>
      post<Known>("/add/market", {
        exchange,
        instrument_type: kind.instrument,
        market_category: kind.market,
        symbol: value.symbol,
        first_ns: summary.first_ns,
        last_ns: summary.last_ns,
      }),
  });
  useEffect(() => {
    if (known.data) found(known.data);
  }, [known.data]);
  const set = (patch: Partial<Draft>) => change({ ...value, ...patch });
  const stock = kind.group === "Stock";
  const unit = stock ? "shares" : "units";
  return (
    <fieldset className="add-market">
      <legend>
        {props.several ? (
          <label className="row">
            <input
              type="checkbox"
              checked={value.include}
              onChange={(e) => set({ include: e.target.checked })}
            />
            {summary.symbol} · {summary.rows.toLocaleString()} rows
          </label>
        ) : (
          "Instrument"
        )}
      </legend>
      {value.include && (
        <div className="add-grid">
          <label>
            Symbol
            <input
              value={value.symbol}
              onChange={(e) => set({ symbol: e.target.value.trim() })}
            />
          </label>
          {known.data?.instrument ? (
            <p className="add-found">
              The instrument is already in Markets.
              {known.data.rules && " Its rules cover these dates."}
            </p>
          ) : (
            <>
              <label>
                {stock ? "Ticker of the company" : "Base asset"}
                <input
                  value={value.base}
                  onChange={(e) => set({ base: e.target.value.trim() })}
                />
              </label>
              <label>
                Currency
                <input
                  value={value.quote}
                  onChange={(e) => set({ quote: e.target.value.trim() })}
                  placeholder={stock ? "USD" : "USDT"}
                />
              </label>
            </>
          )}
          {!known.data?.rules && (
            <>
              {!stock && (
                <label>
                  Size is counted in
                  <select
                    value={value.quantity}
                    onChange={(e) =>
                      set({ quantity: e.target.value as Draft["quantity"] })
                    }
                  >
                    <option value="base">
                      {kind.group === "Crypto" ? "Coins" : "Units"}
                    </option>
                    {kind.instrument !== "spot" && (
                      <option value="contracts">Contracts</option>
                    )}
                    <option value="quote">Currency</option>
                  </select>
                </label>
              )}
              {value.quantity === "contracts" && (
                <>
                  <label>
                    One contract is worth
                    <input
                      inputMode="decimal"
                      value={value.contractValue}
                      onChange={(e) => set({ contractValue: e.target.value })}
                    />
                  </label>
                  <label>
                    In which asset
                    <input
                      value={value.contractAsset}
                      onChange={(e) => set({ contractAsset: e.target.value })}
                    />
                  </label>
                </>
              )}
              <label>
                Price step
                <input
                  inputMode="decimal"
                  value={value.tick}
                  placeholder={"Suggested " + suggestedStep(props.prices)}
                  onChange={(e) => set({ tick: e.target.value })}
                />
              </label>
              <label>
                Size step, in{" "}
                {value.quantity === "contracts" ? "contracts" : unit}
                <input
                  inputMode="decimal"
                  value={value.step}
                  placeholder={"Suggested " + suggestedStep(props.sizes)}
                  onChange={(e) => set({ step: e.target.value })}
                />
              </label>
              <button
                type="button"
                onClick={() =>
                  set({
                    tick: value.tick || suggestedStep(props.prices),
                    step: value.step || suggestedStep(props.sizes),
                    stepsChecked: false,
                  })
                }
              >
                Use the suggested steps
              </button>
              <label className="row">
                <input
                  type="checkbox"
                  checked={value.stepsChecked}
                  onChange={(e) => set({ stepsChecked: e.target.checked })}
                />
                I checked the price and size steps
              </label>
              <label>
                Rules valid from
                <input
                  type="date"
                  value={value.from}
                  onChange={(e) => set({ from: e.target.value })}
                />
              </label>
              <label>
                Rules valid until (including)
                <input
                  type="date"
                  value={value.to}
                  onChange={(e) => set({ to: e.target.value })}
                />
              </label>
              <label>
                Where did you check these rules?
                <input
                  value={value.checkedAt}
                  placeholder="The exchange's contract page"
                  onChange={(e) => set({ checkedAt: e.target.value })}
                />
              </label>
            </>
          )}
        </div>
      )}
    </fieldset>
  );
}
