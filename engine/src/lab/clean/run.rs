//! One pass over the original file. With an output directory it writes the
//! standard files; without one it only measures, so a preview runs the same code.
use super::{
    answers::{Answers, DataKind, DepthMode, SymbolSource},
    error::{CleanError, Result},
    extract::Extractor,
    output::{Depth, Sortedness, Symbol, Trades},
    records::{self, Header, ReadOptions, Record, Sink},
    source::{self, Data, Flow, Format, Leaf, Limits},
    suggest, value,
};
use serde::Serialize;
use std::{
    collections::BTreeMap,
    io::{BufRead, BufReader, Write},
    path::Path,
};

#[derive(Debug, Clone, Serialize)]
pub struct SkipReason {
    pub reason: String,
    pub count: u64,
    pub examples: Vec<(u64, String)>,
}

#[derive(Debug, Serialize)]
pub struct Measured {
    /// Rows read from the file, including skipped ones.
    pub records: u64,
    pub skipped: u64,
    pub skip_reasons: Vec<SkipReason>,
    pub symbols: Vec<Symbol>,
    pub sorted: Sortedness,
    /// Column names of the standard file.
    pub with_trade_id: bool,
    pub with_receive_time: bool,
    pub complete: bool,
}

pub enum Target {
    Trades(Trades),
    Depth(Depth),
}

struct Feed<'a> {
    extractor: Extractor<'a>,
    target: Target,
    member: Option<String>,
    records: u64,
    skipped: BTreeMap<String, SkipReason>,
    /// Stop early for a preview of a large file.
    limit: u64,
    lobster_times: Option<std::io::Lines<BufReader<std::fs::File>>>,
    checked_l3: bool,
}

impl Feed<'_> {
    fn skip(&mut self, line: u64, reason: String, text: String) -> Result<()> {
        if !self.extractor.answers.skip_bad_rows {
            return Err(CleanError::new("bad_row", reason).at(line).with_value(text));
        }
        let entry = self
            .skipped
            .entry(reason.clone())
            .or_insert_with(|| SkipReason {
                reason,
                count: 0,
                examples: Vec::new(),
            });
        entry.count += 1;
        if entry.examples.len() < 5 {
            entry
                .examples
                .push((line, text.chars().take(200).collect()));
        }
        Ok(())
    }
}

impl Sink for Feed<'_> {
    fn header(&mut self, header: &Header) -> Result<()> {
        if suggest::l3_columns(&header.names) {
            return Err(CleanError::l3());
        }
        self.checked_l3 = !header.names.is_empty();
        self.extractor.header(header)
    }

    fn record(&mut self, header: &Header, record: Record) -> Result<Flow> {
        if !self.checked_l3 {
            self.checked_l3 = true;
            if let records::Body::Json { item, .. } = &record.body
                && item
                    .as_object()
                    .is_some_and(|o| suggest::l3_columns(&o.keys().cloned().collect::<Vec<_>>()))
                {
                    return Err(CleanError::l3());
                }
        }
        self.records += 1;
        let line = record.line;
        let member = self.member.as_deref();
        let outcome = match &mut self.target {
            Target::Trades(out) => match self.extractor.trade(&record, header, member) {
                Ok(Some(trade)) => {
                    out.push(trade)?;
                    Ok(())
                }
                Ok(None) => Ok(()),
                Err(bad) => Err(bad),
            },
            Target::Depth(out) => {
                let time = match &mut self.lobster_times {
                    None => Ok(None),
                    Some(times) => {
                        let text = times
                            .next()
                            .transpose()
                            .map_err(CleanError::io)?
                            .ok_or_else(|| {
                                CleanError::new(
                                    "damaged",
                                    "The order book file has more rows than the message file.",
                                )
                            })?;
                        let mut clock = value::Clock::new(
                            value::zone(self.extractor.answers.time_zone.as_deref())
                                .map_err(|e| CleanError::new("answers", e))?,
                        );
                        clock
                            .parse(&[&text], self.extractor.answers)
                            .map(Some)
                            .map_err(|e| super::extract::Bad {
                                reason: format!("The time {e}"),
                                value: text,
                            })
                    }
                };
                match time.and_then(|time| self.extractor.book(&record, header, member, time)) {
                    Ok(Some(book)) => {
                        out.push(book)?;
                        Ok(())
                    }
                    Ok(None) => Ok(()),
                    Err(bad) => Err(bad),
                }
            }
        };
        if let Err(bad) = outcome {
            self.skip(line, bad.reason, bad.value)?;
        }
        Ok(if self.records >= self.limit {
            Flow::Stop
        } else {
            Flow::Continue
        })
    }

    fn bad_row(&mut self, line: u64, text: String, message: String) -> Result<()> {
        self.records += 1;
        self.skip(line, message, text)
    }
}

pub fn read_options(answers: &Answers, limits: Limits) -> ReadOptions {
    ReadOptions {
        delimiter: answers.delimiter.as_ref().and_then(|d| d.bytes().next()),
        header: answers.header,
        records_path: answers.records_path.clone(),
        message_field: answers.message_field.clone(),
        message_value: answers.message_value.clone(),
        record_bytes: limits.record_bytes,
    }
}

/// LOBSTER pairs a message file, which has the times, with an order book file.
fn lobster_times(path: &Path, limits: Limits, scratch: &Path) -> Result<std::path::PathBuf> {
    let times = scratch.join("lobster-times");
    let mut out = std::io::BufWriter::new(std::fs::File::create(&times).map_err(CleanError::io)?);
    let mut found = false;
    source::walk(path, limits, scratch, &mut |leaf: Leaf<'_>| {
        if found || !suggest::lobster_member(leaf.member.as_deref(), "message") {
            return Ok(Flow::Continue);
        }
        if let (Format::Csv, Data::Stream(reader)) = (leaf.format, leaf.data) {
            found = true;
            for line in BufReader::new(reader).lines() {
                let line = line.map_err(CleanError::read)?;
                let time = line.split(',').next().unwrap_or_default();
                writeln!(out, "{time}").map_err(CleanError::io)?;
            }
        }
        Ok(Flow::Continue)
    })?;
    out.flush().map_err(CleanError::io)?;
    if !found {
        return Err(CleanError::new(
            "columns",
            "A LOBSTER order book also needs its message file, which has the times.",
        ));
    }
    Ok(times)
}

pub fn run(
    path: &Path,
    answers: &Answers,
    limits: Limits,
    scratch: &Path,
    output: Option<&Path>,
    record_limit: u64,
) -> Result<Measured> {
    if answers.data == DataKind::Trades && answers.columns.time.is_empty() {
        return Err(CleanError::new("columns", "Choose the time column."));
    }
    let session =
        value::zone(answers.session_zone.as_deref()).map_err(|e| CleanError::new("answers", e))?;
    let with_trade_id = answers.columns.trade_id.is_some();
    let with_receive_time = answers.columns.receive_time.is_some();
    let directory = output.map(Path::to_path_buf);
    let target = match answers.data {
        DataKind::Trades => Target::Trades(Trades::new(
            directory,
            session,
            with_trade_id,
            with_receive_time,
        )),
        DataKind::Depth => Target::Depth(Depth::new(
            directory,
            session,
            answers.depth_mode == DepthMode::Changes && answers.columns.bids.is_none(),
            with_receive_time,
        )),
    };
    let mut feed = Feed {
        extractor: Extractor::new(answers)?,
        target,
        member: None,
        records: 0,
        skipped: BTreeMap::new(),
        limit: record_limit,
        lobster_times: None,
        checked_l3: false,
    };
    if answers.lobster {
        let times = lobster_times(path, limits, scratch)?;
        feed.lobster_times =
            Some(BufReader::new(std::fs::File::open(times).map_err(CleanError::io)?).lines());
    }
    let options = read_options(answers, limits);
    let mut complete = true;
    let mut data_files = 0u64;
    source::walk(path, limits, scratch, &mut |mut leaf: Leaf<'_>| {
        let mut options = options.clone();
        if answers.lobster {
            if !suggest::lobster_member(leaf.member.as_deref(), "orderbook") {
                return Ok(Flow::Continue);
            }
            options.header = Some(false);
        }
        data_files += 1;
        feed.member = leaf.member.take();
        feed.checked_l3 = false;
        let (flow, _) = records::read(leaf, &options, &mut feed)?;
        if flow == Flow::Stop {
            complete = false;
        }
        Ok(flow)
    })?;
    if data_files == 0 {
        return Err(CleanError::new("empty", "No data files were found."));
    }
    let symbols = match &mut feed.target {
        Target::Trades(out) => {
            out.finish()?;
            (std::mem::take(&mut out.symbols), out.sortedness.clone())
        }
        Target::Depth(out) => {
            out.finish()?;
            (std::mem::take(&mut out.symbols), out.sortedness.clone())
        }
    };
    let (mut symbols, sorted) = symbols;
    // One market per file or archive: name it after the source when it matters.
    if answers.symbol_source == SymbolSource::Single {
        for symbol in &mut symbols {
            symbol.symbol.clear();
        }
    }
    let skipped = feed.skipped.values().map(|r| r.count).sum();
    Ok(Measured {
        records: feed.records,
        skipped,
        skip_reasons: feed.skipped.into_values().collect(),
        symbols,
        sorted,
        with_trade_id,
        with_receive_time,
        complete,
    })
}
