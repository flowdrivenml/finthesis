//! Stream rows out of one data file. Every format yields the same record shape;
//! numbers keep the exact text of the source.
use super::{
    error::{CleanError, Result},
    source::{Data, Flow, Format, Leaf},
};
use serde_json::{Map, Number, Value};
use std::{
    collections::HashMap,
    fs::File,
    io::{self, BufRead, BufReader, Read},
};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ColumnKind {
    Text,
    /// Nanoseconds since the Unix epoch, already in UTC.
    TimestampUtc,
    /// Nanoseconds of a wall clock without a time zone.
    TimestampLocal,
    /// The source stores binary floating point.
    Float,
    Nested,
}

#[derive(Debug, Default)]
pub struct Header {
    pub names: Vec<String>,
    pub kinds: Vec<ColumnKind>,
    index: HashMap<String, usize>,
}
impl Header {
    pub fn new(names: Vec<String>, kinds: Vec<ColumnKind>) -> Self {
        let mut index = HashMap::new();
        for (position, name) in names.iter().enumerate() {
            index.entry(name.clone()).or_insert(position);
        }
        Self {
            names,
            kinds,
            index,
        }
    }
    pub fn position(&self, name: &str) -> Option<usize> {
        self.index.get(name).copied()
    }
    pub fn kind(&self, name: &str) -> ColumnKind {
        self.position(name)
            .and_then(|i| self.kinds.get(i).copied())
            .unwrap_or(ColumnKind::Text)
    }
}

pub enum Body {
    Row(Vec<Value>),
    Json { item: Value, message: Value },
}

pub struct Record {
    pub line: u64,
    pub body: Body,
}

/// Dot path with numeric array indexes; a leading `^` reads the whole message.
pub fn path<'a>(value: &'a Value, path: &str) -> Option<&'a Value> {
    if path.is_empty() {
        return Some(value);
    }
    if let Some(found) = value.as_object().and_then(|o| o.get(path)) {
        return Some(found);
    }
    path.split('.').try_fold(value, |value, part| match value {
        Value::Object(map) => map.get(part),
        Value::Array(list) => part.parse::<usize>().ok().and_then(|i| list.get(i)),
        _ => None,
    })
}

impl Record {
    pub fn get<'a>(&'a self, header: &Header, name: &str) -> Option<&'a Value> {
        match &self.body {
            Body::Row(cells) => header.position(name).and_then(|i| cells.get(i)),
            Body::Json { item, message } => match name.strip_prefix('^') {
                Some(outer) => path(message, outer),
                None => path(item, name),
            },
        }
    }
}

pub trait Sink {
    /// Called once per data file before its first record, for tabular formats.
    fn header(&mut self, header: &Header) -> Result<()>;
    /// Every message of a JSON file, before the message filter.
    fn message(&mut self, _message: &Value) {}
    fn record(&mut self, header: &Header, record: Record) -> Result<Flow>;
    /// A row that cannot be read. `last` means it ends the file without a newline.
    fn bad_row(&mut self, line: u64, text: String, message: String) -> Result<()>;
}

#[derive(Debug, Clone, Default)]
pub struct ReadOptions {
    pub delimiter: Option<u8>,
    pub header: Option<bool>,
    pub records_path: Option<String>,
    pub message_field: Option<String>,
    pub message_value: Option<String>,
    pub record_bytes: usize,
}

#[derive(Debug, Default, Clone)]
pub struct Shape {
    pub delimiter: Option<u8>,
    pub header: Option<bool>,
    /// `lines`, `list` or `documents` for JSON.
    pub json: Option<&'static str>,
}

pub fn read(leaf: Leaf<'_>, options: &ReadOptions, sink: &mut dyn Sink) -> Result<(Flow, Shape)> {
    let format = leaf.format;
    match (format, leaf.data) {
        (Format::Csv, Data::Stream(reader)) => csv_rows(reader, options, sink),
        (Format::Json, Data::Stream(reader)) => json_rows(reader, options, sink),
        (Format::Parquet, Data::File(file)) => parquet_rows(file, sink),
        (Format::ArrowFile, Data::File(file)) => {
            let file = BufReader::new(File::open(file).map_err(CleanError::io)?);
            let reader =
                arrow_ipc::reader::FileReader::try_new(file, None).map_err(CleanError::read)?;
            let schema = reader.schema();
            arrow_rows(&schema, reader, sink)
        }
        (Format::ArrowStream, Data::Stream(input)) => {
            let reader =
                arrow_ipc::reader::StreamReader::try_new(input, None).map_err(CleanError::read)?;
            let schema = reader.schema();
            arrow_rows(&schema, reader, sink)
        }
        (Format::Xlsx, Data::File(file)) => super::xlsx::rows(file, options, sink),
        (Format::Dbn, Data::Stream(reader)) => super::dbn_rows::rows(reader, sink),
        _ => Err(CleanError::new(
            "unknown_type",
            "This file type is not supported.",
        )),
    }
}

// ---------------------------------------------------------------- CSV

/// Remembers whether the input ended with a newline, to tell a cut-off last row.
struct Ending<R> {
    inner: R,
    last: std::rc::Rc<std::cell::Cell<u8>>,
}
impl<R: Read> Read for Ending<R> {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        let count = self.inner.read(out)?;
        if count > 0 {
            self.last.set(out[count - 1]);
        }
        Ok(count)
    }
}

/// Stops a run-away line or quoted field before it is buffered.
struct LineLimit<R> {
    inner: R,
    run: usize,
    limit: usize,
    /// Bytes handed out since the last complete record. A quoted value may
    /// span many short lines, so lines alone do not bound a record.
    pending: std::rc::Rc<std::cell::Cell<usize>>,
}
impl<R: Read> Read for LineLimit<R> {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        let size = out.len().min(64 << 10);
        let count = self.inner.read(&mut out[..size])?;
        for (i, part) in out[..count].split(|b| *b == b'\n').enumerate() {
            self.run = if i == 0 {
                self.run + part.len()
            } else {
                part.len()
            };
            if self.run > self.limit {
                return Err(io::Error::other(
                    "a line is longer than the line length limit",
                ));
            }
        }
        self.pending.set(self.pending.get() + count);
        if self.pending.get() > self.limit.saturating_add(128 << 10) {
            return Err(io::Error::other(
                "a row is longer than the line length limit",
            ));
        }
        Ok(count)
    }
}

pub fn detect_delimiter(sample: &str) -> u8 {
    let lines: Vec<&str> = sample
        .lines()
        .filter(|l| !l.trim().is_empty())
        .take(50)
        .collect();
    let mut best = (b',', 0usize);
    for candidate in *b",;\t|" {
        let count = |line: &str| {
            let mut quoted = false;
            line.bytes()
                .filter(|b| {
                    if *b == b'"' {
                        quoted = !quoted;
                    }
                    !quoted && *b == candidate
                })
                .count()
        };
        let Some(first) = lines.first().map(|l| count(l)) else {
            continue;
        };
        if first == 0 {
            continue;
        }
        // Consistent counts across lines matter more than a high count.
        let same = lines.iter().filter(|l| count(l) == first).count();
        let score = same * 1000 + first;
        if score > best.1 {
            best = (candidate, score);
        }
    }
    best.0
}

fn data_like(cell: &str) -> bool {
    let cell = cell.trim();
    !cell.is_empty()
        && cell
            .chars()
            .next()
            .is_some_and(|c| c.is_ascii_digit() || c == '-' || c == '+')
        && cell
            .chars()
            .all(|c| c.is_ascii_digit() || " .,:/-+TZeE_".contains(c))
}

fn peek(reader: &mut dyn Read) -> Result<Vec<u8>> {
    let mut head = Vec::new();
    reader
        .take(64 << 10)
        .read_to_end(&mut head)
        .map_err(CleanError::read)?;
    Ok(head)
}

fn csv_rows(
    reader: &mut dyn Read,
    options: &ReadOptions,
    sink: &mut dyn Sink,
) -> Result<(Flow, Shape)> {
    let mut head = peek(reader)?;
    if head.starts_with(&[0xef, 0xbb, 0xbf]) {
        head.drain(..3);
    }
    let text = String::from_utf8_lossy(&head).into_owned();
    let delimiter = options.delimiter.unwrap_or_else(|| detect_delimiter(&text));
    let has_header = options.header.unwrap_or_else(|| {
        let mut probe = csv::ReaderBuilder::new()
            .delimiter(delimiter)
            .has_headers(false)
            .flexible(true)
            .from_reader(head.as_slice());
        probe
            .records()
            .next()
            .and_then(|r| r.ok())
            .is_some_and(|row| !row.iter().any(data_like))
    });
    let shape = Shape {
        delimiter: Some(delimiter),
        header: Some(has_header),
        json: None,
    };
    let last = std::rc::Rc::new(std::cell::Cell::new(b'\n'));
    let pending = std::rc::Rc::new(std::cell::Cell::new(0));
    let chain = LineLimit {
        pending: std::rc::Rc::clone(&pending),
        inner: Ending {
            inner: io::Cursor::new(head).chain(reader),
            last: std::rc::Rc::clone(&last),
        },
        run: 0,
        limit: options.record_bytes,
    };
    let mut csv = csv::ReaderBuilder::new()
        .delimiter(delimiter)
        .has_headers(false)
        .flexible(true)
        .from_reader(chain);
    let mut record = csv::ByteRecord::new();
    let mut header: Option<Header> = None;
    loop {
        let line = csv.position().line();
        if !csv
            .read_byte_record(&mut record)
            .map_err(CleanError::read)?
        {
            break;
        }
        pending.set(0);
        let Some(columns) = &header else {
            let names: Vec<String> = if has_header {
                record
                    .iter()
                    .map(|c| String::from_utf8_lossy(c).trim().to_owned())
                    .collect()
            } else {
                (1..=record.len()).map(|i| format!("column_{i}")).collect()
            };
            let kinds = vec![ColumnKind::Text; names.len()];
            let columns = Header::new(names, kinds);
            sink.header(&columns)?;
            header = Some(columns);
            if has_header {
                continue;
            }
            let flow = csv_record(header.as_ref().expect("set"), &record, line, sink, &last)?;
            if flow == Flow::Stop {
                return Ok((Flow::Stop, shape));
            }
            continue;
        };
        if csv_record(columns, &record, line, sink, &last)? == Flow::Stop {
            return Ok((Flow::Stop, shape));
        }
    }
    Ok((Flow::Continue, shape))
}

fn csv_record(
    header: &Header,
    record: &csv::ByteRecord,
    line: u64,
    sink: &mut dyn Sink,
    last: &std::cell::Cell<u8>,
) -> Result<Flow> {
    let mut cells = Vec::with_capacity(record.len());
    let mut bad = None;
    if record.len() != header.names.len() {
        bad = Some(format!(
            "Expected {} columns but found {}",
            header.names.len(),
            record.len()
        ));
    }
    for cell in record {
        match std::str::from_utf8(cell) {
            Ok(text) => cells.push(Value::String(text.trim().to_owned())),
            Err(_) => {
                bad = Some("The text is not UTF-8".into());
                break;
            }
        }
    }
    let text = || {
        record
            .iter()
            .map(|c| String::from_utf8_lossy(c).into_owned())
            .collect::<Vec<_>>()
            .join(",")
    };
    if let Some(message) = bad {
        // A short final row without a newline is an interrupted download.
        if record.len() < header.names.len() && last.get() != b'\n' {
            return Err(
                CleanError::new("damaged", "The file is cut off in its last line.")
                    .at(line)
                    .with_value(text()),
            );
        }
        sink.bad_row(line, text(), message)?;
        return Ok(Flow::Continue);
    }
    sink.record(
        header,
        Record {
            line,
            body: Body::Row(cells),
        },
    )
}

// ---------------------------------------------------------------- JSON

struct JsonScanner<R> {
    reader: R,
    line: u64,
    limit: usize,
}

fn cut_off() -> CleanError {
    CleanError::new("damaged", "The JSON file is cut off.")
}

impl<R: BufRead> JsonScanner<R> {
    fn peek(&mut self) -> Result<Option<u8>> {
        Ok(self
            .reader
            .fill_buf()
            .map_err(CleanError::read)?
            .first()
            .copied())
    }
    fn next(&mut self) -> Result<Option<u8>> {
        let byte = self.peek()?;
        if let Some(byte) = byte {
            self.reader.consume(1);
            if byte == b'\n' {
                self.line += 1;
            }
        }
        Ok(byte)
    }
    fn space(&mut self) -> Result<Option<u8>> {
        while let Some(byte) = self.peek()? {
            if !byte.is_ascii_whitespace() {
                return Ok(Some(byte));
            }
            self.next()?;
        }
        Ok(None)
    }
    fn expect(&mut self, wanted: u8) -> Result<()> {
        match (self.space()?, wanted) {
            (Some(byte), wanted) if byte == wanted => {
                self.next()?;
                Ok(())
            }
            (None, _) => Err(cut_off()),
            _ => Err(CleanError::new("bad_json", "This is not valid JSON.").at(self.line)),
        }
    }
    /// The raw bytes of one complete value.
    fn value(&mut self) -> Result<Vec<u8>> {
        let first = self.space()?.ok_or_else(cut_off)?;
        let mut out = Vec::new();
        let (mut depth, mut quoted, mut escaped) = (0usize, false, false);
        let scalar = !matches!(first, b'{' | b'[' | b'"');
        loop {
            let Some(byte) = self.peek()? else {
                if scalar {
                    break;
                }
                return Err(cut_off());
            };
            if scalar && (byte.is_ascii_whitespace() || matches!(byte, b',' | b']' | b'}')) {
                break;
            }
            self.next()?;
            out.push(byte);
            if out.len() > self.limit {
                return Err(CleanError::new(
                    "limit",
                    "One JSON record is larger than the record limit.",
                )
                .at(self.line));
            }
            if quoted {
                if escaped {
                    escaped = false;
                } else if byte == b'\\' {
                    escaped = true;
                } else if byte == b'"' {
                    quoted = false;
                    if depth == 0 {
                        break;
                    }
                }
                continue;
            }
            match byte {
                b'"' => quoted = true,
                b'{' | b'[' => depth += 1,
                b'}' | b']' => {
                    depth = depth.checked_sub(1).ok_or_else(|| {
                        CleanError::new("bad_json", "This is not valid JSON.").at(self.line)
                    })?;
                    if depth == 0 {
                        break;
                    }
                }
                _ => {}
            }
        }
        Ok(out)
    }
    fn parse(&mut self) -> Result<Value> {
        let line = self.line;
        let bytes = self.value()?;
        serde_json::from_slice(&bytes).map_err(|e| {
            CleanError::new("bad_json", format!("This is not valid JSON: {e}"))
                .at(line)
                .with_value(String::from_utf8_lossy(&bytes[..bytes.len().min(200)]))
        })
    }
}

struct JsonFeed<'s> {
    header: Header,
    options: ReadOptions,
    sink: &'s mut dyn Sink,
}
impl JsonFeed<'_> {
    fn keep(&self, message: &Value) -> bool {
        match (&self.options.message_field, &self.options.message_value) {
            (Some(field), Some(wanted)) => path(message, field).is_some_and(|found| match found {
                Value::String(text) => text == wanted,
                other => &other.to_string() == wanted,
            }),
            _ => true,
        }
    }
    fn item(&mut self, line: u64, item: Value, message: Value) -> Result<Flow> {
        self.sink.record(
            &self.header,
            Record {
                line,
                body: Body::Json { item, message },
            },
        )
    }
    fn message(&mut self, line: u64, message: Value) -> Result<Flow> {
        self.sink.message(&message);
        if !self.keep(&message) {
            return Ok(Flow::Continue);
        }
        let records = self.options.records_path.clone().unwrap_or_default();
        if records.is_empty() {
            return self.item(line, message, Value::Null);
        }
        match path(&message, &records) {
            Some(Value::Array(items)) => {
                for item in items.clone() {
                    if self.item(line, item, message.clone())? == Flow::Stop {
                        return Ok(Flow::Stop);
                    }
                }
                Ok(Flow::Continue)
            }
            Some(item @ Value::Object(_)) => self.item(line, item.clone(), message.clone()),
            // Heartbeats and acknowledgements have no records.
            _ => Ok(Flow::Continue),
        }
    }
    /// Stream the array at `keys` without loading the surrounding document.
    fn stream<R: BufRead>(
        &mut self,
        scanner: &mut JsonScanner<R>,
        keys: &[&str],
        parents: &mut Map<String, Value>,
    ) -> Result<Flow> {
        match scanner.space()? {
            Some(b'[') if keys.is_empty() => {
                scanner.next()?;
                loop {
                    match scanner.space()? {
                        None => return Err(cut_off()),
                        Some(b']') => {
                            scanner.next()?;
                            return Ok(Flow::Continue);
                        }
                        Some(b',') => {
                            scanner.next()?;
                        }
                        _ => {
                            let line = scanner.line;
                            let item = scanner.parse()?;
                            let flow = if parents.is_empty() && self.options.records_path.is_none()
                            {
                                self.message(line, item)?
                            } else {
                                let message = Value::Object(parents.clone());
                                self.item(line, item, message)?
                            };
                            if flow == Flow::Stop {
                                return Ok(Flow::Stop);
                            }
                        }
                    }
                }
            }
            Some(b'{') if !keys.is_empty() => {
                scanner.next()?;
                loop {
                    match scanner.space()? {
                        None => return Err(cut_off()),
                        Some(b'}') => {
                            scanner.next()?;
                            self.sink.message(&Value::Object(parents.clone()));
                            return Ok(Flow::Continue);
                        }
                        Some(b',') => {
                            scanner.next()?;
                        }
                        _ => {
                            let key: String =
                                serde_json::from_slice(&scanner.value()?).map_err(|_| {
                                    CleanError::new("bad_json", "This is not valid JSON.")
                                        .at(scanner.line)
                                })?;
                            scanner.expect(b':')?;
                            if key == keys[0] && matches!(scanner.space()?, Some(b'[' | b'{')) {
                                if self.stream(scanner, &keys[1..], parents)? == Flow::Stop {
                                    return Ok(Flow::Stop);
                                }
                            } else {
                                let value = scanner.parse()?;
                                parents.insert(key, value);
                            }
                        }
                    }
                }
            }
            None => Err(cut_off()),
            _ => {
                scanner.parse()?;
                Ok(Flow::Continue)
            }
        }
    }
}

fn json_rows(
    reader: &mut dyn Read,
    options: &ReadOptions,
    sink: &mut dyn Sink,
) -> Result<(Flow, Shape)> {
    let mut head = peek(reader)?;
    if head.starts_with(&[0xef, 0xbb, 0xbf]) {
        head.drain(..3);
    }
    let first_line = head
        .split(|b| *b == b'\n')
        .find(|l| !l.trim_ascii().is_empty());
    let lines = first_line.is_some_and(|line| {
        line.trim_ascii().starts_with(b"{")
            && serde_json::from_slice::<Value>(line.trim_ascii()).is_ok()
    });
    let list = head
        .iter()
        .find(|b| !b.is_ascii_whitespace())
        .is_some_and(|b| *b == b'[');
    let mut input = BufReader::new(io::Cursor::new(head).chain(reader));
    let header = Header::default();
    sink.header(&header)?;
    let mut feed = JsonFeed {
        header,
        options: options.clone(),
        sink,
    };
    let shape = |kind| Shape {
        delimiter: None,
        header: None,
        json: Some(kind),
    };
    if lines {
        let mut buffer = Vec::new();
        let mut line = 0u64;
        loop {
            buffer.clear();
            let count = (&mut input)
                .take(options.record_bytes as u64 + 1)
                .read_until(b'\n', &mut buffer)
                .map_err(CleanError::read)?;
            if count == 0 {
                break;
            }
            line += 1;
            let complete = buffer.last() == Some(&b'\n');
            if buffer.len() > options.record_bytes {
                // One very large document: a single page of results.
                return Err(CleanError::new(
                    "limit",
                    "A JSON line is longer than the line length limit.",
                )
                .at(line));
            }
            let text = buffer.trim_ascii();
            if text.is_empty() {
                continue;
            }
            match serde_json::from_slice::<Value>(text) {
                Ok(message) => {
                    if feed.message(line, message)? == Flow::Stop {
                        return Ok((Flow::Stop, shape("lines")));
                    }
                }
                Err(_) if !complete => {
                    return Err(CleanError::new(
                        "damaged",
                        "The file is cut off in its last line.",
                    )
                    .at(line));
                }
                Err(error) => feed.sink.bad_row(
                    line,
                    String::from_utf8_lossy(&text[..text.len().min(200)]).into_owned(),
                    format!("This is not valid JSON: {error}"),
                )?,
            }
        }
        return Ok((Flow::Continue, shape("lines")));
    }
    let mut scanner = JsonScanner {
        reader: input,
        line: 1,
        limit: options.record_bytes,
    };
    let records = options.records_path.clone().unwrap_or_default();
    let keys: Vec<&str> = records.split('.').filter(|k| !k.is_empty()).collect();
    let kind = if list { "list" } else { "documents" };
    while let Some(first) = scanner.space()? {
        let flow = if keys.is_empty() && first == b'[' {
            feed.stream(&mut scanner, &[], &mut Map::new())?
        } else if !keys.is_empty() && first == b'{' {
            feed.stream(&mut scanner, &keys, &mut Map::new())?
        } else {
            let line = scanner.line;
            let value = scanner.parse()?;
            feed.message(line, value)?
        };
        if flow == Flow::Stop {
            return Ok((Flow::Stop, shape(kind)));
        }
    }
    Ok((Flow::Continue, shape(kind)))
}

// ---------------------------------------------------------------- Arrow and Parquet

fn parquet_rows(file: &std::path::Path, sink: &mut dyn Sink) -> Result<(Flow, Shape)> {
    let file = File::open(file).map_err(CleanError::io)?;
    let builder = parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder::try_new(file)
        .map_err(CleanError::read)?;
    let schema = builder.schema().clone();
    let reader = builder
        .with_batch_size(4096)
        .build()
        .map_err(CleanError::read)?;
    arrow_rows(&schema, reader, sink)
}

fn arrow_rows<E: std::fmt::Display>(
    schema: &arrow_schema::Schema,
    batches: impl Iterator<Item = std::result::Result<arrow_array::RecordBatch, E>>,
    sink: &mut dyn Sink,
) -> Result<(Flow, Shape)> {
    use arrow_schema::DataType;
    let names = schema.fields().iter().map(|f| f.name().clone()).collect();
    let kinds = schema
        .fields()
        .iter()
        .map(|f| match f.data_type() {
            DataType::Timestamp(_, Some(_)) => ColumnKind::TimestampUtc,
            DataType::Timestamp(_, None) => ColumnKind::TimestampLocal,
            DataType::Float16 | DataType::Float32 | DataType::Float64 => ColumnKind::Float,
            DataType::Struct(_) | DataType::List(_) | DataType::LargeList(_) => ColumnKind::Nested,
            _ => ColumnKind::Text,
        })
        .collect();
    let header = Header::new(names, kinds);
    sink.header(&header)?;
    let mut line = 0u64;
    for batch in batches {
        let batch = batch.map_err(CleanError::read)?;
        for row in 0..batch.num_rows() {
            line += 1;
            let mut cells = Vec::with_capacity(batch.num_columns());
            for column in batch.columns() {
                cells.push(arrow_value(column.as_ref(), row)?);
            }
            let flow = sink.record(
                &header,
                Record {
                    line,
                    body: Body::Row(cells),
                },
            )?;
            if flow == Flow::Stop {
                return Ok((Flow::Stop, Shape::default()));
            }
        }
    }
    Ok((Flow::Continue, Shape::default()))
}

fn number(text: String) -> Value {
    text.parse::<Number>()
        .map(Value::Number)
        .unwrap_or(Value::String(text))
}

fn arrow_value(array: &dyn arrow_array::Array, row: usize) -> Result<Value> {
    use arrow_array::{cast::AsArray, types::*};
    use arrow_schema::{DataType, TimeUnit};
    if array.is_null(row) {
        return Ok(Value::Null);
    }
    let unsupported = |kind: &DataType| {
        CleanError::new(
            "unknown_type",
            format!("Column type {kind} is not supported."),
        )
    };
    macro_rules! int {
        ($t:ty) => {
            Value::from(array.as_primitive::<$t>().value(row))
        };
    }
    Ok(match array.data_type() {
        DataType::Null => Value::Null,
        DataType::Boolean => Value::Bool(array.as_boolean().value(row)),
        DataType::Int8 => int!(Int8Type),
        DataType::Int16 => int!(Int16Type),
        DataType::Int32 => int!(Int32Type),
        DataType::Int64 => int!(Int64Type),
        DataType::UInt8 => int!(UInt8Type),
        DataType::UInt16 => int!(UInt16Type),
        DataType::UInt32 => int!(UInt32Type),
        DataType::UInt64 => int!(UInt64Type),
        // Shortest text that reads back to the same stored value.
        DataType::Float32 => number(array.as_primitive::<Float32Type>().value(row).to_string()),
        DataType::Float64 => number(array.as_primitive::<Float64Type>().value(row).to_string()),
        DataType::Decimal128(..) => {
            number(array.as_primitive::<Decimal128Type>().value_as_string(row))
        }
        DataType::Decimal256(..) => {
            number(array.as_primitive::<Decimal256Type>().value_as_string(row))
        }
        DataType::Utf8 => Value::String(array.as_string::<i32>().value(row).to_owned()),
        DataType::LargeUtf8 => Value::String(array.as_string::<i64>().value(row).to_owned()),
        DataType::Utf8View => Value::String(array.as_string_view().value(row).to_owned()),
        DataType::Timestamp(unit, _) => {
            let (value, scale) = match unit {
                TimeUnit::Second => (
                    array.as_primitive::<TimestampSecondType>().value(row),
                    1_000_000_000,
                ),
                TimeUnit::Millisecond => (
                    array.as_primitive::<TimestampMillisecondType>().value(row),
                    1_000_000,
                ),
                TimeUnit::Microsecond => (
                    array.as_primitive::<TimestampMicrosecondType>().value(row),
                    1_000,
                ),
                TimeUnit::Nanosecond => (
                    array.as_primitive::<TimestampNanosecondType>().value(row),
                    1,
                ),
            };
            Value::from(
                value
                    .checked_mul(scale)
                    .ok_or_else(|| CleanError::new("bad_time", "A timestamp is out of range."))?,
            )
        }
        DataType::Date32 => {
            let days = array.as_primitive::<Date32Type>().value(row);
            let date = chrono::DateTime::from_timestamp(i64::from(days) * 86_400, 0)
                .ok_or_else(|| CleanError::new("bad_time", "A date is out of range."))?;
            Value::String(date.format("%Y-%m-%d").to_string())
        }
        DataType::Time64(unit) => {
            let (value, scale) = match unit {
                TimeUnit::Microsecond => (
                    array.as_primitive::<Time64MicrosecondType>().value(row),
                    1_000,
                ),
                _ => (array.as_primitive::<Time64NanosecondType>().value(row), 1),
            };
            let nanos = value * scale;
            let seconds = nanos / 1_000_000_000;
            Value::String(format!(
                "{:02}:{:02}:{:02}.{:09}",
                seconds / 3600,
                seconds / 60 % 60,
                seconds % 60,
                nanos % 1_000_000_000
            ))
        }
        DataType::Dictionary(..) => {
            let dictionary = array.as_any_dictionary();
            let keys = dictionary.normalized_keys();
            arrow_value(dictionary.values().as_ref(), keys[row])?
        }
        DataType::List(_) => list_value(array.as_list::<i32>().value(row).as_ref())?,
        DataType::LargeList(_) => list_value(array.as_list::<i64>().value(row).as_ref())?,
        DataType::FixedSizeList(..) => list_value(array.as_fixed_size_list().value(row).as_ref())?,
        DataType::Struct(fields) => {
            let values = array.as_struct();
            let mut map = Map::new();
            for (field, column) in fields.iter().zip(values.columns()) {
                map.insert(field.name().clone(), arrow_value(column.as_ref(), row)?);
            }
            Value::Object(map)
        }
        other => return Err(unsupported(other)),
    })
}

fn list_value(array: &dyn arrow_array::Array) -> Result<Value> {
    (0..array.len())
        .map(|i| arrow_value(array, i))
        .collect::<Result<Vec<_>>>()
        .map(Value::Array)
}
