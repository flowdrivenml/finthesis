"use client";
import { useState } from "react";

/** One control, one visible effect: move size between the two sides. */
export function ImbalanceExample() {
  const [bids, setBids] = useState(20);
  const total = 30;
  const asks = total - bids;
  const value = (bids - asks) / total;
  const side = value > 0 ? "more buyers" : value < 0 ? "more sellers" : "even";
  return (
    <div className="imbalance not-prose">
      <label>
        Buyers' share of 30 units
        <input
          type="range"
          min={0}
          max={total}
          value={bids}
          onChange={(e) => setBids(Number(e.target.value))}
        />
      </label>
      <div className="imbalance-bar" aria-hidden="true">
        <span style={{ flex: bids }} />
        <span style={{ flex: asks }} />
      </div>
      <p>
        Bids {bids}, asks {asks}:{" "}
        <output data-side={side}>
          {value > 0 ? "+" : ""}
          {value.toFixed(2)}, {side}
        </output>
      </p>
    </div>
  );
}
