//! The clean step: any supported file in, one standard file for Normalize out.
//!
//! The standard file is deliberately something the existing Normalize profiles
//! can already describe: gzip CSV with a header for trades, and gzip JSON lines
//! with `snapshot` and `update` events for depth. Times are UTC nanoseconds and
//! prices and sizes are exact decimal text.
mod answers;
mod dbn_rows;
mod error;
mod extract;
mod output;
mod records;
mod run;
mod source;
mod suggest;
#[cfg(test)]
mod tests;
mod value;
mod xlsx;

pub use answers::{Answers, Columns, DataKind, DateOrder, DepthMode, SymbolSource, TimeFormat};
pub use error::{CleanError, L3_MESSAGE, Result};
pub use output::{Gap, Symbol};
pub use run::{Measured, SkipReason};
pub use source::Limits;
pub use suggest::{MessageKinds, Suggestion};

use records::{Header, Record, Sink};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use source::{Flow, Format, Leaf};
use std::{fs::File, io::Read, path::Path};

/// Bump when the same file and answers would give different standard files.
pub const VERSION: u32 = 1;
const FULL_SCAN_BYTES: u64 = 256 << 20;
const PREVIEW_RECORDS: u64 = 50_000;

#[derive(Debug, Clone, Copy, Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct RequestLimits {
    pub unpacked_bytes: Option<u64>,
    pub members: Option<u64>,
    pub layers: Option<u32>,
    pub record_bytes: Option<usize>,
}

impl From<RequestLimits> for Limits {
    fn from(request: RequestLimits) -> Self {
        let defaults = Limits::default();
        Self {
            unpacked_bytes: request.unpacked_bytes.unwrap_or(defaults.unpacked_bytes),
            members: request.members.unwrap_or(defaults.members),
            layers: request.layers.unwrap_or(defaults.layers),
            record_bytes: request.record_bytes.unwrap_or(defaults.record_bytes),
        }
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub input: std::path::PathBuf,
    /// `clean` only: a directory that must not exist yet.
    #[serde(default)]
    pub output: Option<std::path::PathBuf>,
    #[serde(default)]
    pub answers: Option<Answers>,
    /// `inspect` only: what the user says the file holds.
    #[serde(default)]
    pub data: Option<DataKind>,
    #[serde(default)]
    pub limits: RequestLimits,
    /// `inspect` only: where archive members may be spilled. Defaults to the
    /// system temporary directory.
    #[serde(default)]
    pub scratch: Option<std::path::PathBuf>,
}

#[derive(Debug, Serialize)]
pub struct Column {
    pub name: String,
    pub samples: Vec<String>,
}

#[derive(Debug, Serialize)]
pub struct Inspection {
    pub version: u32,
    pub size: u64,
    pub layers: Vec<&'static str>,
    pub members: Vec<String>,
    pub format: String,
    pub delimiter: Option<String>,
    pub header: Option<bool>,
    pub json: Option<&'static str>,
    pub columns: Vec<Column>,
    pub rows: Vec<Vec<String>>,
    pub message_kinds: Option<MessageKinds>,
    pub record_paths: Vec<String>,
    /// One sample message, to choose where the records are.
    pub message: Option<Value>,
    pub answers: Answers,
    pub suggestions: Vec<Suggestion>,
    /// `whole_file` or `sample`: where counts, times and symbols come from.
    pub scope: &'static str,
    /// From Parquet statistics when only a sample was read.
    pub statistics_range: Option<(i64, i64)>,
    pub measured: Option<Measured>,
    pub problem: Option<CleanError>,
}

struct Sampler<'a> {
    sample: &'a mut suggest::Sample,
    records_path: Option<String>,
}

impl Sink for Sampler<'_> {
    fn header(&mut self, header: &Header) -> Result<()> {
        self.sample.names = header.names.clone();
        self.sample.kinds = header.kinds.clone();
        Ok(())
    }
    fn message(&mut self, message: &Value) {
        if self.sample.messages.len() < 500 {
            self.sample.messages.push(message.clone());
        }
    }
    fn record(&mut self, _: &Header, record: Record) -> Result<Flow> {
        if let records::Body::Row(cells) = record.body
            && self.sample.rows.len() < 500
        {
            self.sample.rows.push(
                cells
                    .iter()
                    .map(|c| match c {
                        Value::Null => String::new(),
                        Value::String(s) => s.clone(),
                        other => other.to_string(),
                    })
                    .collect(),
            );
        }
        let enough = if self.records_path.is_some() {
            false
        } else {
            self.sample.rows.len() >= 500 || self.sample.messages.len() >= 500
        };
        Ok(if enough { Flow::Stop } else { Flow::Continue })
    }
    fn bad_row(&mut self, _: u64, _: String, _: String) -> Result<()> {
        Ok(())
    }
}

/// A working directory for archive members that need seeking.
fn scratch(near: &Path) -> Result<tempfile::TempDir> {
    tempfile::Builder::new()
        .prefix(".clean-")
        .tempdir_in(near)
        .map_err(CleanError::io)
}

struct Opened {
    sample: suggest::Sample,
    delimiter: Option<String>,
    header: Option<bool>,
    json: Option<&'static str>,
}

fn open(path: &Path, limits: Limits, scratch: &Path, given: Option<&Answers>) -> Result<Opened> {
    let mut opened = Opened {
        sample: suggest::Sample::default(),
        delimiter: None,
        header: None,
        json: None,
    };
    let large = std::fs::metadata(path).map_err(CleanError::io)?.len() > FULL_SCAN_BYTES;
    let mut options = records::ReadOptions {
        record_bytes: limits.record_bytes,
        ..Default::default()
    };
    if let Some(answers) = given {
        options = run::read_options(answers, limits);
        options.records_path = None;
        options.message_field = None;
        options.message_value = None;
    }
    source::walk(path, limits, scratch, &mut |leaf: Leaf<'_>| {
        if let Some(member) = &leaf.member
            && opened.sample.members.len() < 100
        {
            opened.sample.members.push(member.clone());
        }
        if opened.sample.format.is_some() {
            return Ok(Flow::Continue);
        }
        opened.sample.format = Some(leaf.format);
        opened.sample.layers = leaf.layers.clone();
        opened.sample.member = leaf.member.clone();
        let format = leaf.format;
        let mut sampler = Sampler {
            sample: &mut opened.sample,
            records_path: None,
        };
        // A sample only; a later full pass checks the whole file.
        let shape = match records::read(leaf, &options, &mut sampler) {
            Ok((_, shape)) => shape,
            Err(error) if format == Format::Json && !opened.sample.messages.is_empty() => {
                return Err(error);
            }
            Err(error) => return Err(error),
        };
        opened.delimiter = shape.delimiter.map(|d| (d as char).to_string());
        opened.header = shape.header;
        opened.json = shape.json;
        Ok(if large { Flow::Stop } else { Flow::Continue })
    })?;
    if opened.sample.format.is_none() {
        return Err(CleanError::new("empty", "No data files were found."));
    }
    Ok(opened)
}

fn empty_books(data: DataKind, measured: &Measured) -> bool {
    data == DataKind::Depth
        && measured.symbols.iter().any(|s| s.rows > 0)
        && measured.symbols.iter().all(|s| s.events == 0)
}

fn no_levels() -> CleanError {
    CleanError::new(
        "empty_book",
        "Every order book in this file is empty, so there is nothing to add.",
    )
}

fn parquet_range(path: &Path, column: &str) -> Option<(i64, i64)> {
    use parquet::file::{reader::FileReader, statistics::Statistics};
    let reader = parquet::file::reader::SerializedFileReader::new(File::open(path).ok()?).ok()?;
    let schema = reader.metadata().file_metadata().schema_descr();
    let index = schema.columns().iter().position(|c| c.name() == column)?;
    // Only nanosecond integers map directly onto our clock.
    let logical = format!("{:?}", schema.column(index).logical_type_ref());
    if !logical.contains("NANOS") && !logical.contains("Nanos") {
        return None;
    }
    let mut range: Option<(i64, i64)> = None;
    for group in reader.metadata().row_groups() {
        let Some(Statistics::Int64(stats)) = group.column(index).statistics() else {
            return None;
        };
        let (low, high) = (*stats.min_opt()?, *stats.max_opt()?);
        range = Some(range.map_or((low, high), |(a, b)| (a.min(low), b.max(high))));
    }
    range
}

/// Read a file and propose everything, without changing anything.
pub fn inspect(request: &Request) -> Result<Inspection> {
    let limits = Limits::from(request.limits);
    let path = &request.input;
    let size = std::fs::metadata(path).map_err(CleanError::io)?.len();
    let parent = request.scratch.clone().unwrap_or_else(std::env::temp_dir);
    let scratch = scratch(&parent)?;
    let mut opened = open(path, limits, scratch.path(), request.answers.as_ref())?;
    // Answers without columns only fix the structure, so columns are suggested.
    let chosen = request
        .answers
        .as_ref()
        .filter(|a| a.columns != Columns::default());
    let hint = request.answers.as_ref().filter(|_| chosen.is_none());
    let data = hint.map(|h| h.data).or(request.data);
    let (suggested, mut suggestions) = suggest::suggest(&mut opened.sample, data, hint);
    let answers = chosen.cloned().unwrap_or(suggested);
    let sample = &mut opened.sample;
    let mut record_paths = Vec::new();
    let mut message_kinds = None;
    let mut message = None;
    if sample.format == Some(Format::Json) {
        record_paths = suggest::record_paths(&sample.messages, answers.data)
            .into_iter()
            .map(|p| p.0)
            .collect();
        message_kinds = suggest::message_kinds(&sample.messages);
        suggest::tabulate(sample, &answers);
        message = sample
            .messages
            .iter()
            .find(|m| match (&answers.message_field, &answers.message_value) {
                (Some(f), Some(v)) => records::path(m, f).and_then(Value::as_str) == Some(v),
                _ => true,
            })
            .cloned();
    }
    let format = sample
        .format
        .map(|f| f.label().to_owned())
        .unwrap_or_default();
    // Databento DBN and LOBSTER files are fixed layouts.
    if sample.format == Some(Format::Dbn) {
        suggestions.retain(|s| !matches!(s.field, "price_scale" | "time_unit"));
    }
    let columns: Vec<Column> = sample
        .names
        .iter()
        .enumerate()
        .map(|(i, name)| Column {
            name: name.clone(),
            samples: sample
                .rows
                .iter()
                .take(3)
                .map(|r| r.get(i).cloned().unwrap_or_default())
                .collect(),
        })
        .collect();
    let rows = sample.rows.iter().take(8).cloned().collect();
    let large = size > FULL_SCAN_BYTES;
    let mut preview = answers.clone();
    preview.skip_bad_rows = true;
    let outcome = run::run(
        path,
        &preview,
        limits,
        scratch.path(),
        None,
        if large { PREVIEW_RECORDS } else { u64::MAX },
    );
    let (measured, problem) = match outcome {
        Ok(measured) => {
            let problem = (!answers.skip_bad_rows)
                .then(|| measured.skip_reasons.first())
                .flatten()
                .map(|r| {
                    let (line, value) = r.examples.first().cloned().unwrap_or_default();
                    CleanError::new("bad_row", r.reason.clone())
                        .at(line)
                        .with_value(value)
                });
            (Some(measured), problem)
        }
        Err(error) if error.code == "l3" => return Err(error),
        Err(error) => (None, Some(error)),
    };
    let problem = problem.or_else(|| {
        measured
            .as_ref()
            .filter(|m| m.complete && empty_books(answers.data, m))
            .map(|_| no_levels())
    });
    let scope = if measured.as_ref().is_some_and(|m| m.complete) {
        "whole_file"
    } else {
        "sample"
    };
    let statistics_range = (scope == "sample" && sample.format == Some(Format::Parquet))
        .then(|| {
            answers
                .columns
                .time
                .first()
                .and_then(|c| parquet_range(path, c))
        })
        .flatten();
    Ok(Inspection {
        version: VERSION,
        size,
        layers: sample.layers.clone(),
        members: sample.members.clone(),
        format,
        delimiter: opened.delimiter,
        header: opened.header,
        json: opened.json,
        columns,
        rows,
        message_kinds,
        record_paths,
        message,
        answers,
        suggestions,
        scope,
        statistics_range,
        measured,
        problem,
    })
}

#[derive(Debug, Serialize)]
pub struct Report {
    pub version: u32,
    pub source_sha256: String,
    pub source_bytes: u64,
    pub answers: Answers,
    pub layers: Vec<&'static str>,
    #[serde(flatten)]
    pub measured: Measured,
}

fn file_sha256(path: &Path) -> Result<String> {
    let mut file = File::open(path).map_err(CleanError::io)?;
    let mut hash = Sha256::new();
    let mut buffer = vec![0; 1 << 20];
    loop {
        let count = file.read(&mut buffer).map_err(CleanError::io)?;
        if count == 0 {
            break;
        }
        hash.update(&buffer[..count]);
    }
    Ok(hash.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

/// Write the standard files. The output directory appears only when every row
/// of the whole file passed.
pub fn clean(request: &Request) -> Result<Report> {
    let limits = Limits::from(request.limits);
    let answers = request
        .answers
        .clone()
        .ok_or_else(|| CleanError::new("answers", "Cleaning needs confirmed answers."))?;
    let output = request
        .output
        .as_deref()
        .ok_or_else(|| CleanError::new("answers", "Cleaning needs an output directory."))?;
    if output.symlink_metadata().is_ok() {
        return Err(CleanError::new(
            "io",
            "The output directory already exists.",
        ));
    }
    let parent = output
        .parent()
        .ok_or_else(|| CleanError::new("io", "The output directory has no parent."))?;
    let before = std::fs::metadata(&request.input).map_err(CleanError::io)?;
    let source_sha256 = file_sha256(&request.input)?;
    let staging = scratch(parent)?;
    let work = staging.path().join("work");
    let files = staging.path().join("files");
    std::fs::create_dir(&work).map_err(CleanError::io)?;
    std::fs::create_dir(&files).map_err(CleanError::io)?;
    let mut layers = Vec::new();
    source::walk(&request.input, limits, &work, &mut |leaf: Leaf<'_>| {
        layers = leaf.layers.clone();
        Ok(Flow::Stop)
    })?;
    let measured = run::run(
        &request.input,
        &answers,
        limits,
        &work,
        Some(&files),
        u64::MAX,
    )?;
    if measured.symbols.iter().all(|s| s.rows == 0) {
        return Err(CleanError::new("empty", "No rows were found to import."));
    }
    if empty_books(answers.data, &measured) {
        return Err(no_levels());
    }
    let after = std::fs::metadata(&request.input).map_err(CleanError::io)?;
    if before.len() != after.len() || before.modified().ok() != after.modified().ok() {
        return Err(CleanError::new(
            "changed",
            "The file changed while it was read.",
        ));
    }
    std::fs::rename(&files, output).map_err(CleanError::io)?;
    Ok(Report {
        version: VERSION,
        source_sha256,
        source_bytes: before.len(),
        answers,
        layers,
        measured,
    })
}
