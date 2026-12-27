# FinThesis data plan (27 Dec 2026)

## Main idea
source → raw files → adapter → canonical Parquet → anyone reads it

- raw = exactly what the source gave, never edited
- canonical = clean and uniform, the only thing research uses
- FinThesis only writes the Parquet files. Spectra and others just read them.
- No live data here. Latensia will handle live, later.

## The 9 canonical formats
Every format has: market, event_time, receive_time (empty if unknown)

1. trades: trade_id, side, price, size, size_unit, trade_count, is_block
2. depth (L2): kind (snapshot/update/gap), message_id, sequence, side,
   price, size, size_unit
3. quotes (L1): bid_price, bid_size, ask_price, ask_size, size_unit
4. bars: interval, open, high, low, close, volume, volume_unit, trade_count
5. funding: kind (predicted/final), rate, interval_hours, funding_time
6. open_interest: size, size_unit
7. prices: kind (mark/index), price
8. liquidations: liquidation_id, side, price, size, size_unit
9. orders (L3 and L4): kind (snapshot/add/change/remove/gap), message_id,
   sequence, order_id, owner (empty for L3), side, price, size, size_unit,
   reason (fill/cancel)

Drafts: depth, until I check a sample from my recorder.
        orders, until Databento L3 and Hyperliquid L4 both fit.

Not included: economic data, auctions, news, fundamentals, on-chain.
Later: options data (Greeks, IV, chains).

## Rules
- Prices and sizes are Decimal128(38, 18). If it doesn't fit, stop. Never round.
- Times are UTC nanoseconds. Never invent a missing time.
- Every size has a unit: base, quote or contracts.
- In depth, size is the NEW size at that price. Zero means removed.
- After a gap, the book is unreliable until the next snapshot.
- Trade side = who started the trade.
- Liquidation side = the side of the forced order (sell = a long was closed).
- Bar event_time = start of the bar.
- Rows keep the source's order.
- File metadata stores the source, type and version (such as trades v1).
- Never mix sources in one dataset. Use one source for each period.
- L4 can become L3, L2 and L1. Never the other way.
- A new type becomes standard when two sources have it.

## New repo: finthesis-adapters (Rust)
Three steps: find → fetch → convert (convert never uses the internet)

crates/canonical   the 9 formats and the Parquet writer
crates/adapter     the three steps, downloads, retries, checksums
crates/checker     tests every adapter must pass
crates/cli         find, fetch, convert, check
adapters/          binance, bybit, recorder, tardis, databento
template/          copy this to start a new adapter

- The Parquet file is the contract, so adapters in other languages work too.
- No bridges or integrations.

## Source order
1. Binance   2. Bybit (proves L2)   3. My recorder   4. Tardis   5. Databento
Later: OKX, Hyperliquid

## Other projects
- hftbacktest (MIT): learn from its converters and compare results in tests.
  Not a dependency.
- barter-rs (MIT): look at it later for Latensia's live connections.
- Nautilus (LGPL): not included, don't copy its code.

## Cleaning up FinThesis
- Remove from the Studio: Datasets, Markets, Workflows, Add data.
  Also clean mentions in Home, Notebooks, Projects and Templates.
- Keep the Python code and all saved data.
- Move Rust normalize, merge and convert to legacy/. It must still build,
  but not by default.
- Check first: Python commands and one research package depend on it.
- Reuse: archive file finding, exchange format descriptions, test samples.
- Later: one simple Data page built on the new registry.

## Registry (proposed, not final)
- 3 tables: datasets, files, markets
- Each dataset is marked raw or canonical
- Canonical remembers which raw files and adapter version made it
- Files are the truth. The registry can be rebuilt from them.
- Same file added twice = nothing happens
- Removing a dataset never deletes its files

## LATER: dynamic adapter for any user file
your file → suggested mapping → you check it → saved recipe → canonical

- It guesses once, I confirm, then it never guesses again.
- A recipe is a small text file that says which column means what.
- Works for: trades, bars, quotes, funding, open interest, prices,
  liquidations and simple L2.
- Not for: complicated L2, L3 or L4. Those need a real adapter.
- Must ask if unclear: size unit, meaning of side, timezone, and whether a
  depth row is the new size or a change.
- Checks before saving: high >= low, bid normally below ask, sensible dates.
- If a new file has different columns, stop and ask.
- Official adapters could use recipes too (Binance trades and bars).
- People can share recipes.
- AI suggestions are optional. The basic version works offline.
- Build order: recipe reader first, guessing second.

Example recipe:
    type = "trades"
    market = "myexchange/btc-usdt"
    [columns]
    event_time = { from = "ts", unit = "ms" }
    price = "px"
    size = { from = "qty", unit = "base" }
    side = { from = "is_sell", buy = "false", sell = "true" }

## Still to decide
- When adding files: leave them where they are (suggested) or copy them?
- Send a small sample from my recorder (trades + depth)
- Final name of the new repo

## Next steps
1. Agent prompt: clean the Studio + move old Rust code to legacy/
2. Agent prompt: new repo with formats, checker and Binance
3. Bybit, then my recorder, Tardis and Databento
