# Changelog

## Unreleased

- **Get data has a Standard format tab.** It shows which data can already be turned into the same columns, what comes next and what is planned, with one invented trade in both forms and every column in plain words. "Ready" is only what a program says it converts and has checked with a real file.
- **Bybit trades and order books in the Standard format.** Made and checked like Binance's trades. An order book keeps every message, missing messages are marked as a gap and never filled, and Studio says what only the original has.
- **Binance trades in the Standard format.** Get data can make it together with the original, and shows the space it needs first. **My data** makes it from trades you already have, for all days or some, and can be stopped and continued. The rows and sums are compared with the original, and anything odd in the source's files is listed, not repaired. It needs the separate `finthesis-adapters` program; without it the originals work as before.
- **The old way of storing data is removed.** The Datasets, Markets, Workflows and Add data pages and the Storage page are gone, with their `ft` commands. Use **Get data**, **My data**, **Instruments** and **Projects**. Old addresses open the new page, and an old command says what to use instead. Your old registry file is not opened for writing and not deleted; past research results and run history can still be read. The Rust Engine and the code that makes the Standard format are kept for the next version.
- Also removed: quote conversion and pipelines from Python, the offline replay form in Studio (`ft research replay` stays), nine built-in notebook templates that only read the old datasets, and the reviewed-data binding in notebooks.
- **Practice** in Studio asks a few questions a day and keeps a map of what you know, worked out only from your own answers. It comes with 237 cards. Select text in a paper, an article or Study to explain it, keep it as a note or learn it. It needs no account, model or internet, and stays on this computer. If you choose, a local model or your own key can explain things after you answered, coding agents can suggest cards with `ft practice`, and cards can go to Anki for your phone.
- A project's **Notebooks** tab is now **Code**. Rust, SQL, a Python script or a command of your own can live beside notebooks, on the same data. Each is a normal folder that also works without FinThesis.
- **Run** in Studio and `ft run` in a terminal keep every run: the data's fingerprint, the exact code, time, memory, log and results. A project from the internet runs nothing until you trust it.
- **Open in** starts your editor or coding agent on a program, at the line of an error. A short guide for agents is added to a project only after you have read it.
- **Same answer?** compares two programs, or a program and a notebook's saved result, row by row, and says the tolerance.
- **My data** is a page of its own in Studio. It shows what you downloaded or added yourself, by market, kind, source or project, with the days you have and the days that are missing. Get only missing days, look for newer ones, find moved files, and delete some days, one format or everything. FinThesis deletes only files that it downloaded or made.
- **Instruments** has a quick button on every row to get its data, a panel with what there is and what you have, saved instruments, and data for several at once. The size and dates are shown before anything is downloaded.
- **What’s inside** says in plain words what a source's files are before you download them: the package, what one row is, every column with its unit, the time, and known traps. After **Check the size** it also says how many rows to expect and whether your memory is enough.
- **My data** shows the columns, files and a summary of each dataset. The rows of new downloads are counted once in the background, and missing minutes are only named after looking. Older data is counted when you ask.
- **Start with a question** in the details of an instrument has three small notebooks: whether funding says anything about the next day, when the market is busiest, and whether wild days follow wild days. It shows which data is needed and which is here, and gets the rest after you see the size. Each notebook tests its answer against chance, and the answer may be no.
- Saved results and notebooks know exactly which files of **My data** they read. When a new run would read others, the notebook, **My data** and **Results** say so, and you choose the same files as before or the new ones. A notebook from Get data that you already have needs a new cell: choose **Use in a notebook** once more.
- Notebooks from Get data now note the files they read for every source. **My data** lists an older notebook that does not, and adds the new cell when you ask.
- **Use in a notebook** works again on a notebook you already have, for data from Alpaca and the sources with their own page.
- **Get data** takes US stock bars and trades from Massive (formerly Polygon.io) with your own key, for personal use under rules you accept first. One button deletes everything from Massive.
- Get data has a Kalshi source, used under Kalshi's Developer Agreement.
- **Study** in Studio lists a few people and books worth studying, each with a reason you can check, four small notebooks and the study behind it.
- Discover has a **Chart patterns** category. A category can name exact repositories, and a few projects carry dated notes on their license and on signals that use later candles.
- **Apps** replaces **All tools** and **Toolbox** in Studio. It finds installed tools with their icons, recommends tools by goal and for the open project, installs a reviewed command without `sudo`, adds Python tools to any managed environment, and searches Flathub. Sidebar layouts and page pins are under **Edit sidebar**.
- **Add data** in Studio takes a trade or L2 depth file you already have into Datasets without any configuration. It reads CSV, TSV, JSON, JSON lines, Parquet, Arrow, XLSX, Databento DBN and LOBSTER, inside GZ, ZST, BZ2, XZ, LZ4, ZIP and TAR layers.
- Option markets can be normalized.
- Removed custom canonical schemas. Trades and L2 depth are the supported data types.

## 0.1.0 — 2026-11-25

- First source release of the operational historical workflow. Discover and acquire supported archives, register external recordings, normalize and merge events, and optionally convert quote values.
- Run reusable historical recipes from the CLI or Forge workspace. Browse market metadata, registered datasets, and retained execution reports.
- Discover and inspect Parquet datasets in Python and Jupyter. Read exact values with Arrow or query compatible projections with Polars.
- Standard installation supports Ubuntu, Debian, and supported macOS configurations. Conversion publication currently requires Linux.
