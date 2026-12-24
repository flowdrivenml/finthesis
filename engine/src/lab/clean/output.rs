//! Write one standard file for each symbol and measure what was written.
use super::{
    error::{CleanError, Result},
    extract::{Book, Trade},
};
use chrono::{TimeZone, Timelike};
use chrono_tz::Tz;
use flate2::{Compression, write::GzEncoder};
use rust_decimal::Decimal;
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BinaryHeap, HashSet, VecDeque},
    fs::File,
    io::{BufRead, BufReader, BufWriter, Write},
    path::{Path, PathBuf},
};

const HOUR: i64 = 3_600_000_000_000;
const CHUNK: usize = 250_000;
const MAX_SYMBOLS: usize = 1_000;
const PARTITIONS: usize = 256;

#[derive(Debug, Clone, Serialize)]
pub struct Gap {
    pub from_ns: i64,
    pub to_ns: i64,
}

#[derive(Debug, Default, Serialize)]
pub struct Symbol {
    pub symbol: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub file: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub sha256: Option<String>,
    pub rows: u64,
    /// Depth: events written, each a snapshot or one group of changes.
    pub events: u64,
    pub first_ns: Option<i64>,
    pub last_ns: Option<i64>,
    pub total_size: Decimal,
    pub buys: u64,
    pub sells: u64,
    pub duplicate_trade_ids: u64,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub duplicate_examples: Vec<String>,
    pub time_goes_backwards: u64,
    pub gap_count: u64,
    pub gaps: Vec<Gap>,
    pub head: Vec<String>,
    pub tail: VecDeque<String>,
    pub max_levels: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub best_bid: Option<(Decimal, Decimal)>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub best_ask: Option<(Decimal, Decimal)>,
    #[serde(skip)]
    previous: Option<i64>,
}

impl Symbol {
    fn seen(&mut self, time: i64, session: Option<Tz>) {
        self.first_ns = Some(self.first_ns.map_or(time, |t| t.min(time)));
        self.last_ns = Some(self.last_ns.map_or(time, |t| t.max(time)));
        if let Some(previous) = self.previous {
            if time < previous {
                self.time_goes_backwards += 1;
            } else if time - previous > HOUR && !closed(previous, time, session) {
                self.gap_count += 1;
                if self.gaps.len() < 20 {
                    self.gaps.push(Gap {
                        from_ns: previous,
                        to_ns: time,
                    });
                }
            }
        }
        self.previous = Some(time);
    }
    fn preview(&mut self, line: &str) {
        if self.head.len() < 10 {
            self.head.push(line.to_owned());
        }
        if self.tail.len() == 5 {
            self.tail.pop_front();
        }
        self.tail.push_back(line.to_owned());
    }
}

/// Nights, weekends and the thin hours around the session of a market that closes.
fn closed(from: i64, to: i64, session: Option<Tz>) -> bool {
    let Some(zone) = session else { return false };
    let local = |ns| zone.from_utc_datetime(&chrono::Utc.timestamp_nanos(ns).naive_utc());
    let (from, to) = (local(from), local(to));
    from.date_naive() != to.date_naive() || from.hour() >= 16 || to.hour() < 10
}

fn create(path: &Path) -> Result<BufWriter<File>> {
    File::options()
        .write(true)
        .create_new(true)
        .open(path)
        .map(BufWriter::new)
        .map_err(CleanError::io)
}

fn digest(path: &Path) -> Result<String> {
    let mut file = File::open(path).map_err(CleanError::io)?;
    let mut hash = Sha256::new();
    let mut buffer = vec![0; 1 << 20];
    loop {
        let count = std::io::Read::read(&mut file, &mut buffer).map_err(CleanError::io)?;
        if count == 0 {
            break;
        }
        hash.update(&buffer[..count]);
    }
    Ok(hash.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

struct Row {
    symbol: usize,
    time: i64,
    order: u64,
    line: String,
}

/// Trades are sorted with a bounded external merge; depth keeps source order.
pub struct Trades {
    directory: Option<PathBuf>,
    session: Option<Tz>,
    with_id: bool,
    with_receive: bool,
    pub symbols: Vec<Symbol>,
    index: BTreeMap<String, usize>,
    chunk: Vec<Row>,
    runs: Vec<Vec<PathBuf>>,
    run_count: u64,
    order: u64,
    newest_first: Option<bool>,
    pub sortedness: Sortedness,
    ids: Vec<Option<BufWriter<File>>>,
}

#[derive(Debug, Default, Clone, Serialize)]
pub struct Sortedness {
    pub ascending: u64,
    pub descending: u64,
    #[serde(skip)]
    previous: BTreeMap<usize, i64>,
}
impl Sortedness {
    fn add(&mut self, symbol: usize, time: i64) {
        if let Some(previous) = self.previous.insert(symbol, time) {
            if time > previous {
                self.ascending += 1;
            } else if time < previous {
                self.descending += 1;
            }
        }
    }
}

fn csv_line(fields: &[&str]) -> Result<String> {
    let mut writer = csv::WriterBuilder::new()
        .terminator(csv::Terminator::Any(b'\n'))
        .from_writer(Vec::new());
    writer.write_record(fields).map_err(CleanError::io)?;
    let mut bytes = writer.into_inner().map_err(CleanError::io)?;
    bytes.pop();
    String::from_utf8(bytes).map_err(CleanError::io)
}

impl Trades {
    pub fn new(
        directory: Option<PathBuf>,
        session: Option<Tz>,
        with_id: bool,
        with_receive: bool,
    ) -> Self {
        Self {
            directory,
            session,
            with_id,
            with_receive,
            symbols: Vec::new(),
            index: BTreeMap::new(),
            chunk: Vec::new(),
            runs: Vec::new(),
            run_count: 0,
            order: 0,
            newest_first: None,
            sortedness: Sortedness::default(),
            ids: Vec::new(),
        }
    }

    pub fn header(&self) -> String {
        let mut names = vec!["time", "price", "size", "side"];
        if self.with_id {
            names.push("trade_id");
        }
        if self.with_receive {
            names.push("receive_time");
        }
        names.join(",")
    }

    fn slot(&mut self, name: &str) -> Result<usize> {
        if let Some(&slot) = self.index.get(name) {
            return Ok(slot);
        }
        if self.symbols.len() >= MAX_SYMBOLS {
            return Err(CleanError::new(
                "limit",
                format!(
                    "The file has more than {MAX_SYMBOLS} symbols. Choose the symbols to import."
                ),
            ));
        }
        self.symbols.push(Symbol {
            symbol: name.to_owned(),
            ..Default::default()
        });
        self.runs.push(Vec::new());
        self.index.insert(name.to_owned(), self.symbols.len() - 1);
        Ok(self.symbols.len() - 1)
    }

    pub fn push(&mut self, trade: Trade) -> Result<()> {
        let slot = self.slot(&trade.symbol)?;
        let price = trade.price.normalize().to_string();
        let size = trade.size.normalize().to_string();
        let time = trade.time.to_string();
        let mut fields = vec![time.as_str(), price.as_str(), size.as_str(), trade.side];
        let receive = trade.receive.map(|r| r.to_string()).unwrap_or_default();
        if self.with_id {
            fields.push(trade.id.as_deref().unwrap_or_default());
        }
        if self.with_receive {
            fields.push(&receive);
        }
        let line = csv_line(&fields)?;
        let summary = &mut self.symbols[slot];
        summary.rows += 1;
        summary.total_size = summary
            .total_size
            .checked_add(trade.size)
            .ok_or_else(|| CleanError::new("limit", "The total size is too large."))?;
        match trade.side {
            "buy" => summary.buys += 1,
            "sell" => summary.sells += 1,
            _ => {}
        }
        self.sortedness.add(slot, trade.time);
        if let (Some(directory), Some(id)) = (&self.directory, &trade.id) {
            if self.ids.is_empty() {
                self.ids.resize_with(PARTITIONS, || None);
            }
            let key = format!("{slot}\u{1f}{}", id.replace('\n', " "));
            let partition = usize::from(Sha256::digest(key.as_bytes())[0]);
            if self.ids[partition].is_none() {
                self.ids[partition] = Some(create(&directory.join(format!("ids-{partition}")))?);
            }
            let file = self.ids[partition].as_mut().expect("just created");
            writeln!(file, "{key}").map_err(CleanError::io)?;
        }
        self.order += 1;
        self.chunk.push(Row {
            symbol: slot,
            time: trade.time,
            order: self.order,
            line,
        });
        if self.chunk.len() >= CHUNK {
            self.flush()?;
        }
        Ok(())
    }

    /// Rows with equal times keep the order they happened in, which is reversed
    /// for a newest-first file.
    fn flush(&mut self) -> Result<()> {
        if self.chunk.is_empty() {
            return Ok(());
        }
        let newest_first = *self
            .newest_first
            .get_or_insert(self.sortedness.descending > self.sortedness.ascending);
        for row in &mut self.chunk {
            if newest_first {
                row.order = u64::MAX - row.order;
            }
        }
        self.chunk.sort_by_key(|r| (r.symbol, r.time, r.order));
        let Some(directory) = self.directory.clone() else {
            // A preview measures each chunk in memory and writes nothing.
            for row in std::mem::take(&mut self.chunk) {
                let summary = &mut self.symbols[row.symbol];
                summary.seen(row.time, self.session);
                summary.preview(&row.line);
            }
            return Ok(());
        };
        let mut writer: Option<(usize, BufWriter<File>)> = None;
        for row in std::mem::take(&mut self.chunk) {
            if writer.as_ref().is_none_or(|(s, _)| *s != row.symbol) {
                if let Some((_, mut done)) = writer.take() {
                    done.flush().map_err(CleanError::io)?;
                }
                self.run_count += 1;
                let path = directory.join(format!("run-{}", self.run_count));
                writer = Some((row.symbol, create(&path)?));
                self.runs[row.symbol].push(path);
            }
            let (_, file) = writer.as_mut().expect("just set");
            writeln!(file, "{}\t{}\t{}", row.time, row.order, row.line).map_err(CleanError::io)?;
        }
        if let Some((_, mut done)) = writer {
            done.flush().map_err(CleanError::io)?;
        }
        Ok(())
    }

    fn merge(&mut self, slot: usize, name: &str) -> Result<()> {
        let directory = self.directory.clone().expect("merge writes files");
        let mut runs = std::mem::take(&mut self.runs[slot]);
        // Keep the number of open files bounded.
        while runs.len() > 64 {
            let group: Vec<PathBuf> = runs.drain(..64).collect();
            self.run_count += 1;
            let path = directory.join(format!("run-{}", self.run_count));
            let mut out = create(&path)?;
            merge_runs(&group, |time, order, line| {
                writeln!(out, "{time}\t{order}\t{line}").map_err(CleanError::io)
            })?;
            out.flush().map_err(CleanError::io)?;
            runs.push(path);
        }
        let path = directory.join(name);
        let mut out = GzEncoder::new(create(&path)?, Compression::fast());
        writeln!(out, "{}", self.header()).map_err(CleanError::io)?;
        let session = self.session;
        let summary = &mut self.symbols[slot];
        merge_runs(&runs, |time, _, line| {
            summary.seen(time, session);
            summary.preview(line);
            writeln!(out, "{line}").map_err(CleanError::io)
        })?;
        out.finish()
            .and_then(|mut w| w.flush())
            .map_err(CleanError::io)?;
        summary.sha256 = Some(digest(&path)?);
        summary.file = Some(name.to_owned());
        Ok(())
    }

    fn duplicates(&mut self) -> Result<()> {
        let Some(directory) = self.directory.clone() else {
            return Ok(());
        };
        for (partition, writer) in std::mem::take(&mut self.ids).into_iter().enumerate() {
            let Some(mut writer) = writer else { continue };
            writer.flush().map_err(CleanError::io)?;
            let path = directory.join(format!("ids-{partition}"));
            let mut seen = HashSet::new();
            for line in BufReader::new(File::open(&path).map_err(CleanError::io)?).lines() {
                let line = line.map_err(CleanError::io)?;
                if seen.contains(&line) {
                    if let Some((slot, id)) = line.split_once('\u{1f}') {
                        let summary = &mut self.symbols[slot.parse::<usize>().unwrap_or(0)];
                        summary.duplicate_trade_ids += 1;
                        if summary.duplicate_examples.len() < 5 {
                            summary.duplicate_examples.push(id.to_owned());
                        }
                    }
                } else {
                    seen.insert(line);
                }
            }
            std::fs::remove_file(path).map_err(CleanError::io)?;
        }
        Ok(())
    }

    pub fn finish(&mut self) -> Result<()> {
        self.flush()?;
        if self.directory.is_some() {
            for slot in 0..self.symbols.len() {
                self.merge(slot, &format!("{slot}.csv.gz"))?;
            }
            self.duplicates()?;
            for entry in std::fs::read_dir(self.directory.as_ref().expect("checked"))
                .map_err(CleanError::io)?
            {
                let path = entry.map_err(CleanError::io)?.path();
                if path
                    .file_name()
                    .and_then(|n| n.to_str())
                    .is_some_and(|n| n.starts_with("run-"))
                {
                    std::fs::remove_file(path).map_err(CleanError::io)?;
                }
            }
        }
        Ok(())
    }
}

/// (time, order, run) ordering for the merge heap; smallest first.
fn merge_runs(runs: &[PathBuf], mut emit: impl FnMut(i64, u64, &str) -> Result<()>) -> Result<()> {
    use std::cmp::Reverse;
    let mut readers = Vec::with_capacity(runs.len());
    let mut heap = BinaryHeap::new();
    let next =
        |reader: &mut std::io::Lines<BufReader<File>>| -> Result<Option<(i64, u64, String)>> {
            let Some(line) = reader.next() else {
                return Ok(None);
            };
            let line = line.map_err(CleanError::io)?;
            let mut parts = line.splitn(3, '\t');
            let time = parts.next().and_then(|p| p.parse().ok());
            let order = parts.next().and_then(|p| p.parse().ok());
            match (time, order, parts.next()) {
                (Some(time), Some(order), Some(rest)) => Ok(Some((time, order, rest.to_owned()))),
                _ => Err(CleanError::new("io", "A sort file is damaged.")),
            }
        };
    for (index, path) in runs.iter().enumerate() {
        let mut lines = BufReader::new(File::open(path).map_err(CleanError::io)?).lines();
        if let Some((time, order, line)) = next(&mut lines)? {
            heap.push(Reverse((time, order, index, line)));
        }
        readers.push(lines);
    }
    while let Some(Reverse((time, order, index, line))) = heap.pop() {
        emit(time, order, &line)?;
        if let Some((time, order, line)) = next(&mut readers[index])? {
            heap.push(Reverse((time, order, index, line)));
        }
    }
    Ok(())
}

struct BookState {
    file: Option<GzEncoder<BufWriter<File>>>,
    bids: BTreeMap<Decimal, Decimal>,
    asks: BTreeMap<Decimal, Decimal>,
    pending: Option<Book>,
    started: bool,
}

pub struct Depth {
    directory: Option<PathBuf>,
    session: Option<Tz>,
    /// Join consecutive one-level changes that share a time into one event.
    group: bool,
    pub with_receive: bool,
    pub symbols: Vec<Symbol>,
    states: Vec<BookState>,
    index: BTreeMap<String, usize>,
    pub sortedness: Sortedness,
}

fn levels(levels: &[(Decimal, Decimal)]) -> String {
    let items: Vec<String> = levels
        .iter()
        .map(|(p, q)| format!("[\"{}\",\"{}\"]", p.normalize(), q.normalize()))
        .collect();
    format!("[{}]", items.join(","))
}

fn apply(book: &mut BTreeMap<Decimal, Decimal>, levels: &[(Decimal, Decimal)]) {
    for (price, size) in levels {
        if size.is_zero() {
            book.remove(price);
        } else {
            book.insert(*price, *size);
        }
    }
}

impl Depth {
    pub fn new(
        directory: Option<PathBuf>,
        session: Option<Tz>,
        group: bool,
        with_receive: bool,
    ) -> Self {
        Self {
            directory,
            session,
            group,
            with_receive,
            symbols: Vec::new(),
            states: Vec::new(),
            index: BTreeMap::new(),
            sortedness: Sortedness::default(),
        }
    }

    fn slot(&mut self, name: &str) -> Result<usize> {
        if let Some(&slot) = self.index.get(name) {
            return Ok(slot);
        }
        // Each symbol keeps an open file and its book.
        if self.symbols.len() >= 200 {
            return Err(CleanError::new(
                "limit",
                "The file has more than 200 symbols. Choose the symbols to import.",
            ));
        }
        let slot = self.symbols.len();
        let mut summary = Symbol {
            symbol: name.to_owned(),
            ..Default::default()
        };
        let file = match &self.directory {
            Some(directory) => {
                summary.file = Some(format!("{slot}.jsonl.gz"));
                Some(GzEncoder::new(
                    create(&directory.join(format!("{slot}.jsonl.gz")))?,
                    Compression::fast(),
                ))
            }
            None => None,
        };
        self.symbols.push(summary);
        self.states.push(BookState {
            file,
            bids: BTreeMap::new(),
            asks: BTreeMap::new(),
            pending: None,
            started: false,
        });
        self.index.insert(name.to_owned(), slot);
        Ok(slot)
    }

    pub fn push(&mut self, book: Book) -> Result<()> {
        let slot = self.slot(&book.symbol)?;
        self.symbols[slot].rows += 1;
        self.sortedness.add(slot, book.time);
        if let Some(pending) = &mut self.states[slot].pending
            && self.group
            && !book.snapshot
            && !pending.snapshot
            && pending.time == book.time
        {
            pending.bids.extend(book.bids);
            pending.asks.extend(book.asks);
            return Ok(());
        }
        if let Some(previous) = self.states[slot].pending.replace(book) {
            self.write(slot, previous)?;
        }
        Ok(())
    }

    fn write(&mut self, slot: usize, mut book: Book) -> Result<()> {
        let state = &mut self.states[slot];
        if !state.started && !book.snapshot {
            // Changes start from an empty book, so the first ones are the book.
            let mut bids = BTreeMap::new();
            let mut asks = BTreeMap::new();
            apply(&mut bids, &book.bids);
            apply(&mut asks, &book.asks);
            if bids.is_empty() && asks.is_empty() {
                return Ok(());
            }
            book.snapshot = true;
            book.bids = bids.into_iter().rev().collect();
            book.asks = asks.into_iter().collect();
        }
        // An empty change says nothing, and neither does an empty book before
        // the first level: Normalize cannot start a book from it.
        if book.bids.is_empty() && book.asks.is_empty() && (!book.snapshot || !state.started) {
            return Ok(());
        }
        state.started = true;
        if book.snapshot {
            state.bids.clear();
            state.asks.clear();
        }
        apply(&mut state.bids, &book.bids);
        apply(&mut state.asks, &book.asks);
        let summary = &mut self.symbols[slot];
        summary.events += 1;
        summary.seen(book.time, self.session);
        summary.max_levels = summary.max_levels.max(book.bids.len()).max(book.asks.len());
        let receive = if self.with_receive {
            format!(",\"r\":{}", book.receive.unwrap_or(book.time))
        } else {
            String::new()
        };
        let line = format!(
            "{{\"t\":{}{receive},\"k\":\"{}\",\"u\":{},\"b\":{},\"a\":{}}}",
            book.time,
            if book.snapshot { "snapshot" } else { "update" },
            summary.events,
            levels(&book.bids),
            levels(&book.asks),
        );
        summary.preview(&line);
        if let Some(file) = &mut state.file {
            writeln!(file, "{line}").map_err(CleanError::io)?;
        }
        Ok(())
    }

    pub fn finish(&mut self) -> Result<()> {
        for slot in 0..self.symbols.len() {
            if let Some(pending) = self.states[slot].pending.take() {
                self.write(slot, pending)?;
            }
            let state = &mut self.states[slot];
            let summary = &mut self.symbols[slot];
            summary.best_bid = state.bids.iter().next_back().map(|(p, q)| (*p, *q));
            summary.best_ask = state.asks.iter().next().map(|(p, q)| (*p, *q));
            if let Some(file) = state.file.take() {
                file.finish()
                    .and_then(|mut w| w.flush())
                    .map_err(CleanError::io)?;
                let directory = self.directory.as_ref().expect("files have a directory");
                summary.sha256 = Some(digest(
                    &directory.join(summary.file.as_deref().expect("named")),
                )?);
            }
        }
        Ok(())
    }
}
