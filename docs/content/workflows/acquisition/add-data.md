# Add your own data

Bring a file of trades or L2 depth that you already have. Studio opens it, suggests what everything means, you confirm, and it appears in **Datasets** in the same format as exchange downloads. You do not write any configuration.

## In Studio

Open **Data → Add data**.

1. **File.** Drop a file, choose one, or pick a file from an allowed folder. Say whether it holds trades or depth, what is traded, and where you got it. Studio shows the layers it found, for example `GZ → TAR → GZ → CSV`.
2. **Market details.** Fill in only what Markets does not already know: the exchange, the instrument, and its rules (size unit, price step, size step, contract value, the dates they are valid for, and where you checked them). Suggested steps need your confirmation.
3. **Columns.** Above each column choose Time, Price, Size, Side, Trade ID, Symbol or Ignore. Studio asks for a time zone, a decimal comma or a price multiplier only when the file needs one. For trades, say which code means the buyer and which the seller. For message recordings, choose the kind of message and click where the trades are.
4. **Check and add.** Look at the first and last converted rows and the period read from the file, then choose **Add to Datasets**.

Nothing appears in Datasets until every step has passed. If a step fails, Studio names it and keeps your answers. A file with the same layout is filled in the next time, and you still see the preview.

To keep a copy of a file without converting it, use **Only store a copy** on the first step.

## What Studio can read

| | Supported |
| --- | --- |
| Data | Trades, L2 depth (snapshots or changes) |
| Markets | Stocks and ETFs, crypto spot, perpetuals and futures, futures, options |
| Files | CSV with any separator, TSV, JSON, JSON lines, Parquet, Arrow, XLSX, Databento DBN, LOBSTER |
| Compression | GZ, ZST, BZ2, XZ, LZ4, including several layers |
| Archives | ZIP, TAR |

The format is recognised from the content, not the file name.

Files that list every single order (L3) are refused: FinThesis supports trades and L2 depth. Funding, open interest and liquidations are not supported.

## What happens to your file

Your file is never changed. Studio keeps an unchanged copy with its checksum, your confirmed answers, and the cleaned file made from it under `data/added/`.

- Prices and sizes are read as exact decimals.
- Trades are sorted by event time. Depth is never reordered.
- A trade with no known side stays unknown.
- Several symbols in one file become one dataset each.
- A cut-off file is an error. A bad row is reported with its line and value and stops the import, unless you choose to skip bad rows.
- Repeated trade IDs are reported and kept.
- The period comes from the first and last event. Studio does not claim that the data in between is complete.

An import needs free disk space for the copy, the cleaned file, the registered file and the Parquet output.

## Limits

- Files larger than about 64 MB are previewed from their first rows. Every row is checked when you add the file.
- A file may hold at most 200 symbols for depth.
- Expiry and strike are not separate catalogue fields. Keep them in the symbol.

## Advanced

**Advanced** on the last step shows everything that will be saved as TOML. To write recipes and profiles yourself, or to work from the command line, see [registering external recordings](external-data.md).
