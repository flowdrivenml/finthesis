//! Stream the first worksheet of a workbook. Rows are never collected.
use super::{
    error::{CleanError, Result},
    records::{Body, ColumnKind, Header, ReadOptions, Record, Shape, Sink},
    source::Flow,
};
use quick_xml::{Reader, XmlVersion, events::Event};
use serde_json::Value;
use std::{
    fs::File,
    io::{BufRead, BufReader, Read},
    path::Path,
};
use zip::ZipArchive;

const SHARED_TEXT_LIMIT: usize = 256 << 20;

fn bad(error: impl std::fmt::Display) -> CleanError {
    CleanError::new("damaged", format!("The workbook is damaged: {error}"))
}

/// Text inside `element` tags, grouped by `group` tags.
fn shared_strings(input: impl BufRead) -> Result<Vec<String>> {
    let mut reader = Reader::from_reader(input);
    let mut buffer = Vec::new();
    let mut strings = Vec::new();
    let mut current = String::new();
    let mut inside = false;
    let mut total = 0;
    loop {
        match reader.read_event_into(&mut buffer).map_err(bad)? {
            Event::Start(e) if e.name().as_ref() == "si" => current.clear(),
            Event::Start(e) if e.name().as_ref() == "t" => inside = true,
            Event::Text(e) if inside => current.push_str(&e.xml_content(XmlVersion::Implicit1_0)),
            Event::GeneralRef(e) if inside => push_reference(&mut current, &e)?,
            Event::End(e) if e.name().as_ref() == "t" => inside = false,
            Event::End(e) if e.name().as_ref() == "si" => {
                total += current.len();
                if total > SHARED_TEXT_LIMIT {
                    return Err(CleanError::new(
                        "limit",
                        "The workbook has too much shared text.",
                    ));
                }
                strings.push(std::mem::take(&mut current));
            }
            Event::Eof => return Ok(strings),
            _ => {}
        }
        buffer.clear();
    }
}

fn push_reference(text: &mut String, reference: &quick_xml::events::BytesRef<'_>) -> Result<()> {
    if let Some(character) = reference.resolve_char_ref().map_err(bad)? {
        text.push(character);
        return Ok(());
    }
    text.push(match &**reference {
        "amp" => '&',
        "lt" => '<',
        "gt" => '>',
        "quot" => '"',
        "apos" => '\'',
        other => return Err(bad(format!("unknown entity {other}"))),
    });
    Ok(())
}

fn column_of(reference: &str) -> usize {
    reference
        .bytes()
        .take_while(u8::is_ascii_alphabetic)
        .fold(0usize, |n, b| {
            n * 26 + usize::from(b.to_ascii_uppercase() - b'A' + 1)
        })
        .saturating_sub(1)
}

/// Spreadsheets store numbers as binary floating point and may print all 17
/// digits; print the shortest text for the same stored value instead.
fn stored_number(text: String) -> String {
    let digits = text.bytes().filter(u8::is_ascii_digit).count();
    if (text.contains(['.', 'E', 'e']))
        && digits > 15
        && let Ok(value) = text.parse::<f64>()
    {
        return value.to_string();
    }
    text
}

pub fn rows(path: &Path, options: &ReadOptions, sink: &mut dyn Sink) -> Result<(Flow, Shape)> {
    let mut book =
        ZipArchive::new(BufReader::new(File::open(path).map_err(CleanError::io)?)).map_err(bad)?;
    let strings = match book.by_name("xl/sharedStrings.xml") {
        Ok(member) => shared_strings(BufReader::new(member.take(1 << 30)))?,
        Err(_) => Vec::new(),
    };
    let mut sheets: Vec<String> = book
        .file_names()
        .map(|n| n.map(|n| n.into_owned()))
        .collect::<std::result::Result<Vec<_>, _>>()
        .map_err(bad)?
        .into_iter()
        .filter(|n| n.starts_with("xl/worksheets/") && n.ends_with(".xml"))
        .collect();
    sheets.sort_by_key(|n| (n.len(), n.clone()));
    let sheet = sheets.first().ok_or_else(|| bad("there is no worksheet"))?;
    let member = book.by_name(sheet).map_err(bad)?;
    let mut reader = Reader::from_reader(BufReader::new(member));
    let mut buffer = Vec::new();
    let mut header: Option<Header> = None;
    let mut cells: Vec<Value> = Vec::new();
    let (mut kind, mut column, mut text) = (String::new(), 0usize, String::new());
    let (mut inside, mut line, mut width) = (false, 0u64, 0usize);
    let has_header = |first: &[Value]| {
        options.header.unwrap_or_else(|| {
            first
                .iter()
                .all(|v| v.as_str().is_some_and(|s| s.parse::<f64>().is_err()))
        })
    };
    let mut shape = Shape::default();
    let mut ended = false;
    loop {
        match reader.read_event_into(&mut buffer).map_err(bad)? {
            Event::Start(e) if e.name().as_ref() == "row" => {
                line += 1;
                cells.clear();
                column = 0;
                for attribute in e.attributes() {
                    let attribute = attribute.map_err(bad)?;
                    if attribute.key.as_ref() == "r" {
                        line = attribute.value.parse().unwrap_or(line);
                    }
                }
            }
            Event::Start(e) if e.name().as_ref() == "c" => {
                kind.clear();
                text.clear();
                for attribute in e.attributes() {
                    let attribute = attribute.map_err(bad)?;
                    match attribute.key.as_ref() {
                        "r" => column = column_of(&attribute.value),
                        "t" => kind = attribute.value.to_string(),
                        _ => {}
                    }
                }
                if column >= 16_384 {
                    return Err(bad("too many columns"));
                }
            }
            Event::Start(e) if matches!(e.name().as_ref(), "v" | "t") => inside = true,
            Event::Text(e) if inside => {
                text.push_str(&e.xml_content(XmlVersion::Implicit1_0));
                if text.len() > options.record_bytes {
                    return Err(CleanError::new("limit", "A cell is too long."));
                }
            }
            Event::GeneralRef(e) if inside => push_reference(&mut text, &e)?,
            Event::End(e) if matches!(e.name().as_ref(), "v" | "t") => inside = false,
            Event::End(e) if e.name().as_ref() == "c" => {
                let value = match kind.as_str() {
                    "s" => text
                        .parse::<usize>()
                        .ok()
                        .and_then(|i| strings.get(i))
                        .cloned()
                        .ok_or_else(|| bad("a shared text reference is missing"))?,
                    "" | "n" => stored_number(std::mem::take(&mut text)),
                    _ => std::mem::take(&mut text),
                };
                cells.resize(cells.len().max(column + 1), Value::Null);
                cells[column] = Value::String(value.trim().to_owned());
                column += 1;
            }
            Event::End(e) if e.name().as_ref() == "row" => {
                if cells.iter().all(|c| c.as_str().is_none_or(str::is_empty)) {
                    continue;
                }
                if header.is_none() {
                    width = cells.len();
                    let first_is_header = has_header(&cells);
                    shape.header = Some(first_is_header);
                    let names: Vec<String> = if first_is_header {
                        cells
                            .iter()
                            .map(|c| c.as_str().unwrap_or_default().to_owned())
                            .collect()
                    } else {
                        (1..=width).map(|i| format!("column_{i}")).collect()
                    };
                    let columns = Header::new(names, vec![ColumnKind::Text; width]);
                    sink.header(&columns)?;
                    header = Some(columns);
                    if first_is_header {
                        continue;
                    }
                }
                cells.resize(width.max(cells.len()), Value::Null);
                let columns = header.as_ref().expect("set above");
                let flow = sink.record(
                    columns,
                    Record {
                        line,
                        body: Body::Row(std::mem::take(&mut cells)),
                    },
                )?;
                if flow == Flow::Stop {
                    return Ok((Flow::Stop, shape));
                }
            }
            Event::End(e) if e.name().as_ref() == "sheetData" => ended = true,
            Event::Eof => break,
            _ => {}
        }
        buffer.clear();
    }
    if !ended && header.is_some() {
        return Err(CleanError::new("damaged", "The worksheet is cut off."));
    }
    Ok((Flow::Continue, shape))
}
